"""Onay/ret kararını tek işlemde kaydeder, onaylananların takibini listeler (B7).

Karar ve onayda açılan takip birlikte yazılır ya da hiçbiri yazılmaz. Bütçe ve destek hakkını
Talha'nın tetikleyicileri taşır (onayda `consumed`, rette `released`); bu modül yalnız sonucu okur.
Aynı kurallar veritabanında da vardır; buradaki denetim kullanıcıya doğru hata kodunu verir.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.db import page_offset, record_id
from app.repositories.base import DecisionRefused, RepositoryError
from app.repositories.postgres_analyses import OFFERS_LOCK_ID
from app.services.demo_outcomes import PENDING, find_demo_outcome

logger = logging.getLogger(__name__)

# Satır kilidi: aynı öneriye gelen ikinci istek bekler ve birincinin yazdığı değerleri okur.
_LOCK_RECOMMENDATION = """
SELECT rec.id, rec.is_current, rec.has_active_decision, c.is_no_intervention,
       s.subscriber_id, s.snapshot_date, s.full_name, s.subscription_plan, c.offer_type
FROM intervention_recommendations rec
JOIN intervention_candidates c ON c.id = rec.selected_candidate_id
JOIN subscribers s ON s.id = rec.subscriber_record_id
WHERE rec.id = %s
FOR UPDATE OF rec
"""

_INSERT_DECISION = """
INSERT INTO intervention_decisions (recommendation_id, decided_by_user_id, decision)
VALUES (%s, %s, %s)
RETURNING id, decided_at
"""

# Takip süresi kararlaşmadı; `followup_ends_at` boş kalır.
_INSERT_OUTCOME = """
INSERT INTO intervention_outcomes (
    recommendation_id, approval_decision_id, followup_started_at, outcome_status,
    resolved_at, resubscribed_in_followup, followup_window_logins, notes
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
RETURNING outcome_status
"""

# Only untouched, active demo follow-ups can be populated on startup.
_UNPOPULATED_OUTCOMES = """
SELECT o.id, s.subscriber_id, s.snapshot_date, s.full_name, s.subscription_plan, v.offer_type
FROM intervention_outcomes o
JOIN v_active_intervention_outcomes v ON v.outcome_id = o.id
JOIN subscribers s ON s.id = v.subscriber_record_id
WHERE o.outcome_status = 'Sonuç bekliyor'
  AND o.is_simulated_scenario AND o.is_active_for_statistics
  AND o.notes IS NULL AND o.followup_ends_at IS NULL AND o.resolved_at IS NULL
  AND o.resubscribed_in_followup IS NULL AND o.followup_window_logins IS NULL
FOR UPDATE OF o
"""

_APPLY_DEMO_OUTCOME = """
UPDATE intervention_outcomes
SET outcome_status = %s,
    resolved_at = CASE WHEN %s = 'Sonuç bekliyor' THEN NULL
                       ELSE GREATEST(CURRENT_TIMESTAMP, followup_started_at) END,
    resubscribed_in_followup = %s, followup_window_logins = %s, notes = %s
WHERE id = %s
"""

# Talha'nın görünümü yalnız onaylanmış gerçek teklifleri içerir.
_COUNT_OUTCOMES = """
SELECT count(*) FILTER (WHERE outcome_status = 'Geri döndü') AS "Geri döndü",
       count(*) FILTER (WHERE outcome_status = 'Dönmedi') AS "Dönmedi",
       count(*) FILTER (WHERE outcome_status = 'Sonuç bekliyor') AS "Sonuç bekliyor"
FROM v_active_intervention_outcomes
WHERE analysis_run_id = %s
"""

_SELECT_OUTCOMES = """
SELECT o.outcome_id::text, o.subscriber_id, o.recommendation_id::text, o.offer_type AS offer_title,
       o.outcome_status, o.is_simulated_scenario, o.followup_started_at, o.followup_ends_at,
       o.resolved_at, o.resubscribed_in_followup, o.followup_window_logins,
       s.full_name, s.subscription_plan, s.last_login_at, s.snapshot_date
FROM v_active_intervention_outcomes o
JOIN subscribers s ON s.id = o.subscriber_record_id
WHERE o.analysis_run_id = %(analysis_id)s
  AND (%(status)s::text IS NULL OR o.outcome_status = %(status)s::text)
ORDER BY o.outcome_id DESC
LIMIT %(limit)s OFFSET %(offset)s
"""


class PostgresDecisionStore:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    @contextmanager
    def _cursor(self, action: str) -> Iterator[psycopg.Cursor[dict[str, Any]]]:
        """Tek işlem: blok hatasız biterse commit, hata olursa rollback."""
        try:
            with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
                yield cursor
        except psycopg.Error as exc:
            logger.exception("Veritabanı hatası: %s", action)
            raise RepositoryError(f"Veritabanı hatası: {action}.") from exc

    def apply_demo_outcomes(self) -> int:
        """Populate only previously untouched demo follow-ups, without changing decisions."""
        updated = 0
        with self._cursor("demo takip sonuçları kaydedilemedi") as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock_shared(%s)", (OFFERS_LOCK_ID,))
            for row in cursor.execute(_UNPOPULATED_OUTCOMES).fetchall():
                scenario = find_demo_outcome(row)
                if scenario is None:
                    continue
                cursor.execute(_APPLY_DEMO_OUTCOME, (
                    scenario.status, scenario.status, scenario.resubscribed,
                    scenario.logins, scenario.note, row["id"],
                ))
                updated += cursor.rowcount
        return updated

    def list_outcomes(
        self, analysis_id: str, status: str | None, page: int, page_size: int
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        with self._cursor("takip listesi okunamadı") as cursor:
            run_id = record_id(analysis_id)
            counts = cursor.execute(_COUNT_OUTCOMES, (run_id,)).fetchone()
            rows = cursor.execute(
                _SELECT_OUTCOMES,
                {
                    "analysis_id": run_id,
                    "status": status,
                    "limit": page_size,
                    "offset": page_offset(page, page_size),
                },
            ).fetchall()
        return rows, counts

    def decide(self, recommendation_id: str, user_id: int, decision: str) -> dict[str, Any]:
        with self._cursor("karar kaydedilemedi") as cursor:
            return self._decide(cursor, recommendation_id, user_id, decision)

    def _decide(
        self, cursor: psycopg.Cursor[dict[str, Any]], recommendation_id: str, user_id: int, decision: str
    ) -> dict[str, Any]:
        # Paylaşılan kilit: kararlar birbirini değil, yalnız önerileri yazan analizi bekler.
        cursor.execute("SELECT pg_advisory_xact_lock_shared(%s)", (OFFERS_LOCK_ID,))
        offer = cursor.execute(_LOCK_RECOMMENDATION, (record_id(recommendation_id),)).fetchone()
        if offer is None:
            raise DecisionRefused("recommendation_not_found")
        if offer["is_no_intervention"]:
            raise DecisionRefused("no_actionable_offer")
        if offer["has_active_decision"]:
            raise DecisionRefused("decision_already_recorded")
        if not offer["is_current"]:
            raise DecisionRefused("recommendation_superseded")

        saved = cursor.execute(_INSERT_DECISION, (offer["id"], user_id, decision)).fetchone()
        outcome_status = None
        if decision == "approved":
            scenario = find_demo_outcome(offer)
            status = scenario.status if scenario else PENDING
            outcome_status = cursor.execute(
                _INSERT_OUTCOME, (
                    offer["id"], saved["id"], saved["decided_at"], status,
                    saved["decided_at"] if status != PENDING else None,
                    scenario.resubscribed if scenario else None,
                    scenario.logins if scenario else None,
                    scenario.note if scenario else None,
                )
            ).fetchone()["outcome_status"]
        resource_status = cursor.execute(
            "SELECT resource_status FROM intervention_recommendations WHERE id = %s", (offer["id"],)
        ).fetchone()["resource_status"]
        return {
            "decision_id": str(saved["id"]),
            "recommendation_id": str(offer["id"]),
            "decision": decision,
            "decided_at": saved["decided_at"],
            "resource_status": resource_status,
            "outcome_status": outcome_status,
        }
