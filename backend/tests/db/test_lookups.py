"""Kimlikle arama dizini kullanmalıdır; yoksa kayıt sayısı arttıkça her istek yavaşlar."""

from __future__ import annotations

import pytest
from psycopg_pool import ConnectionPool

from app.db import record_id
from app.repositories import postgres_analyses, postgres_decisions, postgres_results


def test_record_id_never_overflows() -> None:
    assert record_id("42") == 42
    assert record_id(str(2**63 - 1)) == 2**63 - 1
    for too_big in (str(2**63), "9" * 20, "1" + "0" * 5000):
        assert record_id(too_big) == 2**63 - 1


@pytest.mark.parametrize(
    ("sql", "table"),
    [
        (postgres_analyses._SELECT_RUN, "analysis_runs"),
        (postgres_results._SELECT_DETAIL, "analysis_results"),
        (postgres_decisions._LOCK_RECOMMENDATION, "intervention_recommendations"),
        (postgres_decisions._COUNT_OUTCOMES, "intervention_recommendations"),
    ],
    ids=["analiz", "detay", "oneri", "takip"],
)
def test_lookup_by_id_uses_an_index(pool: ConnectionPool, sql: str, table: str) -> None:
    with pool.connection() as conn:
        conn.execute("SET LOCAL enable_seqscan = off")  # küçük tabloda da dizin tercih edilsin
        plan = "\n".join(row[0] for row in conn.execute("EXPLAIN " + sql, (record_id("5"),)))
    assert f"Seq Scan on {table}" not in plan, plan
    assert "::numeric" not in plan, plan  # sütun dönüştürülürse dizinin tamamı taranır
