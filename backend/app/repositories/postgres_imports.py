"""Yüklemeyi PostgreSQL'e tek işlemde yazar (B1, B2).

Sıra: `subscribers` → `analysis_runs` (`pending`) → `analysis_run_subscribers`.
Herhangi bir adımda ya da commit sırasında hata olursa hiçbiri kalmaz.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import psycopg
from psycopg_pool import ConnectionPool

from app.repositories.base import ImportSaveResult, NewRun, RepositoryError, SavedRecord
from app.repositories.postgres_analyses import PostgresAnalysisStore
from app.repositories.postgres_decisions import PostgresDecisionStore
from app.repositories.postgres_results import PostgresResultStore
from app.repositories.postgres_users import PostgresUserStore
from app.services.csv_import import SubscriberRecord

logger = logging.getLogger(__name__)

# SubscriberRecord alanı → PostgreSQL türü. Adlar `subscribers` sütunlarıyla aynıdır.
_COLUMNS = {
    "subscriber_id": "text",
    "full_name": "text",
    "snapshot_date": "date",
    "last_login_at": "timestamptz",
    "logins_last_30d": "int",
    "logins_prev_30d": "int",
    "usage_minutes_last_30d": "int",
    "subscription_started_at": "date",
    "payments_due_last_90d": "int",
    "late_payments_last_90d": "int",
    "latest_support_message": "text",
    "subscription_plan": "text",
}

# Önceki kaydı ezmez; yalnız gerçekten eklenen satırlar döner.
_INSERT_SUBSCRIBERS = f"""
INSERT INTO subscribers ({", ".join(_COLUMNS)})
SELECT * FROM unnest({", ".join(f"%s::{sql_type}[]" for sql_type in _COLUMNS.values())})
ON CONFLICT (subscriber_id, snapshot_date) DO NOTHING
RETURNING subscriber_id, snapshot_date, id
"""

_INSERT_RUN = """
INSERT INTO analysis_runs (
    dataset_snapshot_id, status, churn_model_name, churn_model_version, laya_model_version,
    selection_algorithm_name, selection_algorithm_version,
    initial_budget_try, initial_support_slots, initiated_by_user_id
) VALUES (%s, 'pending', %s, %s, %s, %s, %s, %s, %s, %s)
RETURNING id
"""

_INSERT_LINKS = """
INSERT INTO analysis_run_subscribers (analysis_run_id, subscriber_record_id, source_row, import_order)
SELECT %s, * FROM unnest(%s::bigint[], %s::int[], %s::int[])
"""


class PostgresSubscriberRepository:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool
        self.analyses = PostgresAnalysisStore(pool)
        self.results = PostgresResultStore(pool)
        self.users = PostgresUserStore(pool)
        self.decisions = PostgresDecisionStore(pool)

    def save_import(self, records: Sequence[SubscriberRecord], run: NewRun) -> ImportSaveResult:
        try:
            # Blok hatasız biterse commit, hata olursa rollback yapılır.
            with self._pool.connection() as conn:
                return self._save(conn, records, run)
        except psycopg.Error as exc:
            logger.exception("Yükleme veritabanına yazılamadı")
            raise RepositoryError("Yükleme veritabanına yazılamadı.") from exc

    def _save(
        self, conn: psycopg.Connection, records: Sequence[SubscriberRecord], run: NewRun
    ) -> ImportSaveResult:
        # Aynı abonelerin farklı sırada yüklendiği iki dosya birbirini kilitlemesin diye
        # satırlar her zaman anahtar sırasıyla eklenir.
        ordered = sorted(records, key=lambda r: r.key)
        rows = conn.execute(
            _INSERT_SUBSCRIBERS, [[getattr(r, column) for r in ordered] for column in _COLUMNS]
        ).fetchall()
        new_ids = {(subscriber_id, snapshot): row_id for subscriber_id, snapshot, row_id in rows}

        saved: list[SavedRecord] = []
        conflicts: list[SubscriberRecord] = []
        for record in records:
            record_id = new_ids.pop(record.key, None)
            if record_id is None:
                conflicts.append(record)
            else:
                saved.append(SavedRecord(record_id, record))
        if not saved:
            return ImportSaveResult(conflicts=conflicts)

        run_id = conn.execute(
            _INSERT_RUN,
            (
                run.dataset_snapshot_id,
                run.churn_model_name,
                run.churn_model_version,
                run.laya_model_version,
                run.selection_algorithm_name,
                run.selection_algorithm_version,
                run.initial_budget_try,
                run.initial_support_slots,
                run.initiated_by_user_id,
            ),
        ).fetchone()[0]
        conn.execute(
            _INSERT_LINKS,
            (
                run_id,
                [s.record_id for s in saved],
                [s.record.source_row for s in saved],
                list(range(1, len(saved) + 1)),
            ),
        )
        return ImportSaveResult(saved=saved, conflicts=conflicts, analysis_id=str(run_id))
