"""Tamamlanmış analizlerin abone listesi ve abone detayı (B5).

Yazdığı tek şey inceleme kaydıdır.

Filtre, sıralama ve sayfalama SQL'de ve bütün kümede çalışır. Veritabanı `C` harf kurallarıyla
kurulu olduğundan Türkçe büyük/küçük harf ve alfabe sırası `tr-x-icu` ile açıkça istenir.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.repositories.base import RepositoryError, ResultPage, ResultQuery

logger = logging.getLogger(__name__)

_MAX_OFFSET = 2**63 - 1  # PostgreSQL OFFSET sınırı
_TURKISH = 'COLLATE "tr-x-icu"'

_FROM = """
FROM analysis_results r
JOIN subscribers s ON s.id = r.subscriber_record_id
LEFT JOIN intervention_recommendations rec
       ON rec.analysis_run_id = r.analysis_run_id AND rec.subscriber_record_id = r.subscriber_record_id
LEFT JOIN intervention_decisions d ON d.recommendation_id = rec.id AND NOT d.is_revoked
"""

_LIST_COLUMNS = """
       r.analysis_run_id, r.id AS analysis_result_id, s.subscriber_id, s.full_name, s.snapshot_date,
       s.subscription_plan, s.last_login_at, r.review_status, d.decision,
       r.churn_status, r.churn_probability, r.risk_level, r.risk_signals, r.primary_risk_signal,
       r.support_analysis_status, r.support_message_category, r.cancellation_intent
"""

# Teklif çıkmayan kaydın gerekçesi `no_intervention` adayında da durur. Aynı abonenin eski tarihli
# kaydına öneri satırı yazılamadığı için gerekçesi yalnız oradadır.
_SELECT_DETAIL = f"""
SELECT {_LIST_COLUMNS},
       s.latest_support_message, s.payments_due_last_90d, s.late_payments_last_90d,
       s.logins_last_30d, s.logins_prev_30d, s.usage_minutes_last_30d,
       r.loyalty_status, r.usage_continuity_score, r.usage_continuity_level, r.usage_trend,
       r.subscription_tenure_days, r.subscription_tenure_level,
       r.payment_regularity_status, r.payment_regularity_score, r.combined_loyalty_score,
       rec.id AS recommendation_id, rec.is_current, rec.resource_status,
       chosen.offer_code, chosen.offer_type,
       COALESCE(rec.selection_rationale, none.non_selection_reason) AS rationale
{_FROM}
LEFT JOIN intervention_candidates chosen
       ON chosen.id = rec.selected_candidate_id AND NOT chosen.is_no_intervention
LEFT JOIN intervention_candidates none
       ON none.analysis_run_id = r.analysis_run_id
      AND none.subscriber_record_id = r.subscriber_record_id AND none.is_no_intervention
WHERE r.id = %s::numeric
"""

_LOGIN_DAYS = "s.snapshot_date - (s.last_login_at AT TIME ZONE 'UTC')::date"

# Filtre adı → koşul. Değerler her zaman parametre olarak gider.
_CONDITIONS = {
    "risk_level": "r.risk_level = %(risk_level)s",
    "review_status": "r.review_status = %(review_status)s",
    "category": "r.support_message_category = %(category)s",
    "decision": "COALESCE(d.decision, 'undecided') = %(decision)s",
    "cancellation_intent": (
        "r.cancellation_intent = CASE WHEN %(cancellation_intent)s THEN 'Evet' ELSE 'Hayır' END"
    ),
    "last_login_days": f"{_LOGIN_DAYS} BETWEEN 0 AND %(last_login_days)s",
    # strpos: `%` ve `_` joker sayılmaz.
    "search": (
        f"(strpos(lower(s.full_name {_TURKISH}), lower(%(search)s::text {_TURKISH})) > 0"
        f" OR strpos(lower(r.primary_risk_signal {_TURKISH}), lower(%(search)s::text {_TURKISH})) > 0)"
    ),
}

_ORDER = {
    "risk_desc": "r.churn_probability DESC NULLS LAST",
    "risk_asc": "r.churn_probability ASC NULLS LAST",
    "name_asc": f"s.full_name {_TURKISH}",
    "last_login_desc": "s.last_login_at DESC NULLS LAST",
}


# İlk inceleme kalır: aynı anda gelen ikinci istek satır kilidini bekler, sonra dolu değeri görür.
_REVIEW = """
UPDATE analysis_results
SET reviewed_at = COALESCE(reviewed_at, clock_timestamp()),
    reviewed_by_user_id = COALESCE(reviewed_by_user_id, %s)
WHERE id = %s::numeric
RETURNING review_status, reviewed_at, reviewed_by_user_id
"""


class PostgresResultStore:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    @contextmanager
    def _cursor(self, action: str) -> Iterator[psycopg.Cursor[dict[str, Any]]]:
        try:
            with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
                yield cursor
        except psycopg.Error as exc:
            logger.exception("Veritabanı hatası: %s", action)
            raise RepositoryError(f"Veritabanı hatası: {action}.") from exc

    def list_results(self, analysis_id: str, query: ResultQuery) -> ResultPage:
        filters = {name: getattr(query, name) for name in _CONDITIONS}
        where = " AND ".join(
            ["r.analysis_run_id = %(analysis_id)s::numeric"]
            + [condition for name, condition in _CONDITIONS.items() if filters[name] is not None]
        )
        params = {
            **filters,
            "analysis_id": analysis_id,
            "limit": query.page_size,
            "offset": min((query.page - 1) * query.page_size, _MAX_OFFSET),
        }
        with self._cursor("abone listesi okunamadı") as cursor:
            total = cursor.execute(f"SELECT count(*) AS n {_FROM} WHERE {where}", params).fetchone()["n"]
            rows = cursor.execute(
                f"SELECT {_LIST_COLUMNS} {_FROM} WHERE {where}"
                f" ORDER BY {_ORDER[query.sort]}, r.id LIMIT %(limit)s OFFSET %(offset)s",
                params,
            ).fetchall()
        return ResultPage(rows=rows, total=total)

    def get_result(self, result_id: str) -> dict[str, Any] | None:
        with self._cursor("abone detayı okunamadı") as cursor:
            return cursor.execute(_SELECT_DETAIL, (result_id,)).fetchone()

    def mark_reviewed(self, result_id: str, user_id: int) -> dict[str, Any] | None:
        with self._cursor("inceleme kaydedilemedi") as cursor:
            return cursor.execute(_REVIEW, (user_id, result_id)).fetchone()
