"""Analizin PostgreSQL'deki durumu, kapsamı ve sonuçları (B2, B3, B4).

Sonuçlar, adaylar, öneriler ve bitiş durumu tek işlemde yazılır; hata olursa hiçbiri kalmaz.
Bütçe ve destek sayaçlarını (`reserved_*`, `consumed_*`) yalnız Talha'nın tetikleyicileri
değiştirir. Bu modül onları okur, hiç yazmaz.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.db import record_id
from app.repositories.analysis_jobs import (
    AnalysisJob,
    AnalysisStatus,
    Resources,
    component_error_message,
    failure_message,
)
from app.repositories.base import RepositoryError, SavedRecord
from app.services.csv_import import SubscriberRecord
from app.services.mapping import (
    has_offer,
    selected_offer_code,
    to_candidate_rows,
    to_recommendation_row,
    to_result_row,
)

logger = logging.getLogger(__name__)

# Çalışan sunucunun tuttuğu PostgreSQL danışma kilidi; bağlantı kapanınca kendiliğinden bırakılır.
_SERVER_LOCK_ID = 31512
# Yeni analiz eski önerileri kapatırken kararlar bekler. İkisi öneri, analiz ve ayar satırlarını
# farklı sırada kilitler; bu kilit olmazsa PostgreSQL birini düşürür ve analiz `failed` olabilir.
OFFERS_LOCK_ID = 31513

_SELECT_RUN = """
SELECT status, started_at, completed_at, analyzed_subscriber_count, error_message,
       initial_budget_try, initial_support_slots, reserved_budget_try, reserved_support_slots,
       consumed_budget_try, consumed_support_slots,
       (SELECT count(*) FROM analysis_run_subscribers WHERE analysis_run_id = r.id) AS scope_size
FROM analysis_runs r
WHERE id = %s
"""

_SELECT_SCOPE = """
SELECT s.id AS record_id, l.source_row, s.subscriber_id, s.full_name, s.snapshot_date,
       s.last_login_at, s.logins_last_30d, s.logins_prev_30d, s.usage_minutes_last_30d,
       s.subscription_started_at, s.payments_due_last_90d, s.late_payments_last_90d,
       s.latest_support_message, s.subscription_plan
FROM analysis_run_subscribers l
JOIN subscribers s ON s.id = l.subscriber_record_id
WHERE l.analysis_run_id = %s::bigint
ORDER BY l.import_order
"""

_MARK_FAILED = """
UPDATE analysis_runs
SET status = 'failed', completed_at = clock_timestamp(), error_message = %s
WHERE status IN ('pending', 'running')
"""

_COMPLETE_RUN = """
UPDATE analysis_runs
SET status = %s, completed_at = clock_timestamp(), elapsed_ms = %s,
    analyzed_subscriber_count = %s, error_message = %s
WHERE id = %s::bigint AND status = 'running'
"""


def _insert_many(cursor: psycopg.Cursor, table: str, rows: list[dict[str, Any]]) -> None:
    columns = list(rows[0])
    cursor.executemany(
        f"INSERT INTO {table} ({', '.join(columns)})"
        f" VALUES ({', '.join(f'%({column})s' for column in columns)})",
        rows,
    )


def _result_row(ml: dict[str, Any]) -> dict[str, Any]:
    row = to_result_row(ml)
    row["risk_signals"] = Jsonb(row["risk_signals"])
    if row["laya_scores"] is not None:
        row["laya_scores"] = Jsonb(row["laya_scores"])
    return row


def _recommended_records(
    scope: Sequence[SavedRecord], results: Sequence[dict[str, Any]]
) -> list[tuple[SavedRecord, dict[str, Any]]]:
    """Öneri satırı yazılacak kayıtlar: her abone için teklif çıkan, yoksa en güncel kayıt.

    Tablo, bir analizde abone başına tek öneriye izin verir. Teklif çıkmasa da satır yazılır;
    böylece abonenin önceki analizden kalan önerisi güncelliğini yitirir ve kaynağı bırakılır.
    """
    chosen: dict[str, tuple[SavedRecord, dict[str, Any]]] = {}
    for saved, ml in zip(scope, results, strict=True):
        current = chosen.get(saved.record.subscriber_id)
        rank = (has_offer(ml), saved.record.snapshot_date)
        if current is None or rank > (has_offer(current[1]), current[0].record.snapshot_date):
            chosen[saved.record.subscriber_id] = (saved, ml)
    return list(chosen.values())


class PostgresAnalysisStore:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool
        self._server_lock: psycopg.Connection | None = None

    @contextmanager
    def _cursor(self, action: str) -> Iterator[psycopg.Cursor[dict[str, Any]]]:
        """Tek işlem: blok hatasız biterse commit, hata olursa rollback."""
        try:
            with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
                yield cursor
        except psycopg.Error as exc:
            logger.exception("Veritabanı hatası: %s", action)
            raise RepositoryError(f"Veritabanı hatası: {action}.") from exc

    def get(self, analysis_id: str) -> AnalysisJob | None:
        with self._cursor("analiz durumu okunamadı") as cursor:
            row = cursor.execute(_SELECT_RUN, (record_id(analysis_id),)).fetchone()
        if row is None:
            return None
        return AnalysisJob(
            analysis_id=analysis_id,
            status=AnalysisStatus(row["status"]),
            subscriber_count=row["scope_size"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            analyzed_subscriber_count=row["analyzed_subscriber_count"],
            error_message=row["error_message"],
            resources=Resources(
                initial_budget_try=row["initial_budget_try"],
                initial_support_slots=row["initial_support_slots"],
                reserved_budget_try=row["reserved_budget_try"],
                reserved_support_slots=row["reserved_support_slots"],
                consumed_budget_try=row["consumed_budget_try"],
                consumed_support_slots=row["consumed_support_slots"],
            ),
        )

    def get_latest(self) -> AnalysisJob | None:
        with self._cursor("son analiz okunamadı") as cursor:
            row = cursor.execute(
                "SELECT id FROM analysis_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()

        if row is None:
            return None

        return self.get(str(row["id"]))

    def load_scope(self, analysis_id: str) -> list[SavedRecord]:
        """Yalnız bu yüklemede kabul edilen kayıtlar, dosyadaki sırayla."""
        with self._cursor("analiz kapsamı okunamadı") as cursor:
            rows = cursor.execute(_SELECT_SCOPE, (analysis_id,)).fetchall()
        return [SavedRecord(row.pop("record_id"), SubscriberRecord(**row)) for row in rows]

    def mark_running(self, analysis_id: str) -> None:
        with self._cursor("analiz başlatılamadı") as cursor:
            cursor.execute(
                "UPDATE analysis_runs SET status = 'running' WHERE id = %s::bigint AND status = 'pending'",
                (analysis_id,),
            )
            if cursor.rowcount != 1:
                raise RepositoryError(f"Analiz {analysis_id} bekleyen durumda değil.")

    def mark_completed(
        self,
        analysis_id: str,
        *,
        scope: Sequence[SavedRecord],
        results: Sequence[dict[str, Any]],
        summary: dict[str, Any],
        error_count: int,
        elapsed_ms: int,
    ) -> None:
        run_id = int(analysis_id)
        result_rows, candidate_rows = [], []
        for saved, ml in zip(scope, results, strict=True):
            owner = {"analysis_run_id": run_id, "subscriber_record_id": saved.record_id}
            result_rows.append({**owner, **_result_row(ml)})
            candidate_rows.extend({**owner, **row} for row in to_candidate_rows(ml))

        with self._cursor("analiz sonuçları yazılamadı") as cursor:
            _insert_many(cursor, "analysis_results", result_rows)
            _insert_many(cursor, "intervention_candidates", candidate_rows)
            cursor.execute(
                "SELECT id, subscriber_record_id, offer_code FROM intervention_candidates"
                " WHERE analysis_run_id = %s",
                (run_id,),
            )
            candidate_ids = {(r["subscriber_record_id"], r["offer_code"]): r["id"] for r in cursor}
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (OFFERS_LOCK_ID,))
            _insert_many(
                cursor,
                "intervention_recommendations",
                [
                    {
                        "analysis_run_id": run_id,
                        "subscriber_record_id": saved.record_id,
                        "subscriber_id": saved.record.subscriber_id,
                        "selected_candidate_id": candidate_ids[saved.record_id, selected_offer_code(ml)],
                        **to_recommendation_row(ml),
                    }
                    for saved, ml in _recommended_records(scope, results)
                ],
            )
            status = AnalysisStatus.COMPLETED_WITH_ERRORS if error_count else AnalysisStatus.COMPLETED
            cursor.execute(
                _COMPLETE_RUN,
                (
                    status.value,
                    elapsed_ms,
                    len(results),
                    component_error_message(error_count),
                    run_id,
                ),
            )
            if cursor.rowcount != 1:
                raise RepositoryError(f"Analiz {analysis_id} çalışan durumda değil.")

    def mark_failed(self, analysis_id: str, reason: str) -> None:
        """Bitmiş analizi değiştirmez."""
        with self._cursor("analiz başarısız olarak işaretlenemedi") as cursor:
            cursor.execute(
                _MARK_FAILED + " AND id = %s::bigint", (failure_message(reason), analysis_id)
            )

    def _hold_server_lock(self) -> bool:
        if self._server_lock is None:
            try:
                conn = psycopg.connect(self._pool.conninfo, autocommit=True)
                locked = conn.execute("SELECT pg_try_advisory_lock(%s)", (_SERVER_LOCK_ID,)).fetchone()
            except psycopg.Error as exc:
                raise RepositoryError("Veritabanı hatası: sunucu kilidi alınamadı.") from exc
            if not locked[0]:
                conn.close()
                return False
            self._server_lock = conn
        return True

    def close(self) -> None:
        if self._server_lock is not None:
            self._server_lock.close()
            self._server_lock = None

    def fail_interrupted_runs(self) -> int:
        """Başka bir sunucu aynı veritabanında çalışıyorsa onun süren analizlerine dokunmaz."""
        if not self._hold_server_lock():
            logger.warning("Bu veritabanını kullanan başka bir sunucu açık; analizlere dokunulmadı.")
            return 0
        with self._cursor("yarıda kalan analizler kapatılamadı") as cursor:
            cursor.execute(_MARK_FAILED, (failure_message("Analiz bitmeden sunucu kapandı."),))
            return cursor.rowcount
