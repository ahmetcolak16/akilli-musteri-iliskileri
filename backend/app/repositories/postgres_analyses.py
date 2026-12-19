"""Analiz durumunu `analysis_runs` tablosundan okur (B2, B3)."""

from __future__ import annotations

import logging

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.repositories.analysis_jobs import AnalysisJob, AnalysisStatus, Resources
from app.repositories.base import RepositoryError

logger = logging.getLogger(__name__)

# numeric: bigint sınırını aşan kimlik hata vermez, yalnızca bulunamaz.
_SELECT_RUN = """
SELECT status, started_at, completed_at, analyzed_subscriber_count, error_message,
       initial_budget_try, initial_support_slots, reserved_budget_try, reserved_support_slots,
       consumed_budget_try, consumed_support_slots,
       (SELECT count(*) FROM analysis_run_subscribers WHERE analysis_run_id = r.id) AS scope_size
FROM analysis_runs r
WHERE id = %s::numeric
"""


class PostgresAnalysisStore:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def get(self, analysis_id: str) -> AnalysisJob | None:
        try:
            with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
                row = cursor.execute(_SELECT_RUN, (analysis_id,)).fetchone()
        except psycopg.Error as exc:
            logger.exception("Analiz %s okunamadı", analysis_id)
            raise RepositoryError("Analiz durumu okunamadı.") from exc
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
