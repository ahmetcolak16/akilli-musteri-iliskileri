"""Adım 13: Alp'in gerçek analizörüyle uçtan uca analiz, sonuçlar PostgreSQL'de (B3, B4)."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_analyzer
from app.main import app
from app.repositories.analysis_jobs import DEFAULT_BUDGET_TRY, DEFAULT_SUPPORT_SLOTS
from app.services.real_analyzer import RealAnalyzer
from tests.db.conftest import db_url, pg_client, pg_repo, pool, uid  # noqa: F401
from tests.db.test_postgres_analyses import (  # noqa: F401
    BIG_CSV,
    DEMO_CSV,
    FIXTURES,
    Rows,
    counts,
    prefixed,
    rows,
    run_and_get,
)
from tests.db.test_postgres_results import get_detail, get_list

MIXED_CSV = FIXTURES / "mixed_9_valid_1_invalid.csv"


@pytest.fixture
def client(pg_client: TestClient) -> Iterator[TestClient]:  # noqa: F811
    yield pg_client


def analyze(client: TestClient, analyzer: RealAnalyzer, path: Path, uid: str) -> dict[str, Any]:  # noqa: F811
    app.dependency_overrides[get_analyzer] = lambda: analyzer
    return run_and_get(client, prefixed(path, uid))


def results(rows: Rows, body: dict[str, Any]) -> list[dict[str, Any]]:  # noqa: F811
    return rows("SELECT * FROM analysis_results WHERE analysis_run_id = %s", body["analysis_id"])


@pytest.mark.parametrize(
    ("path", "expected"), [(MIXED_CSV, 9), (DEMO_CSV, 18), (BIG_CSV, 1000)], ids=["karma", "demo", "bin_satir"]
)
def test_real_models_save_every_row_within_limits(
    client: TestClient, with_laya: RealAnalyzer, rows: Rows, uid: str, path: Path, expected: int  # noqa: F811
) -> None:
    started = time.perf_counter()
    body = analyze(client, with_laya, path, uid)
    elapsed = time.perf_counter() - started

    assert body["status"] == "completed", body["error_message"]
    saved = results(rows, body)
    assert len(saved) == expected
    assert {r["churn_status"] for r in saved} == {"completed"}
    assert "Kısmen Gecikmeli" not in {r["payment_regularity_status"] for r in saved}
    assert counts(rows, body["analysis_id"])[2] == expected
    resources = body["resources"]
    assert 0 <= resources["reserved_budget_try"] <= DEFAULT_BUDGET_TRY
    assert 0 <= resources["reserved_support_slots"] <= DEFAULT_SUPPORT_SLOTS
    assert elapsed < 60  # NFR-002


def test_without_laya_churn_and_loyalty_are_still_saved(
    client: TestClient, without_laya: RealAnalyzer, rows: Rows, uid: str  # noqa: F811
) -> None:
    body = analyze(client, without_laya, DEMO_CSV, uid)

    assert body["status"] == "completed_with_errors"
    saved = results(rows, body)
    assert Counter(r["support_analysis_status"] for r in saved) == {
        "Destek mesajı sınıflandırılamadı": 13,
        "Destek mesajı yok": 5,
    }
    assert {(r["churn_status"], r["loyalty_status"]) for r in saved} == {("completed", "completed")}


def test_run_row_names_the_models_that_were_used(
    client: TestClient, with_laya: RealAnalyzer, rows: Rows, uid: str  # noqa: F811
) -> None:
    body = analyze(client, with_laya, MIXED_CSV, uid)
    run = rows("SELECT * FROM analysis_runs WHERE id = %s", body["analysis_id"])[0]
    assert run["churn_model_name"] == with_laya.info.churn_model_name != "fake"
    assert run["laya_model_version"].startswith("convaiinnovations/laya-multilingual@")
    assert run["selection_algorithm_name"] == "value_cost_greedy"


def test_model_and_database_use_the_same_limits(without_laya: RealAnalyzer) -> None:
    from ml.interventions import ScenarioConstraints

    limits = ScenarioConstraints()
    assert limits.max_budget_try == DEFAULT_BUDGET_TRY
    assert limits.max_support_slots == DEFAULT_SUPPORT_SLOTS


def test_usage_summary_is_the_same_sentence_as_the_model(model_ready: None) -> None:
    """Cümlenin sütunu yok; detay yanıtında yeniden kurulur. Alp metni değiştirirse bu test uyarır."""
    from app.services.mapping import _usage_summary
    from ml.loyalty import compute_usage_continuity

    for last, previous, minutes in [(0, 9, 0), (0, 0, 0), (6, 0, 110), (2, 16, 25), (9, 7, 300), (5, 5, 1)]:
        expected = compute_usage_continuity(last, previous, minutes, date(2026, 12, 7), None)["summary"]
        assert _usage_summary(last, previous, minutes) == expected


def test_list_and_detail_with_real_models_match_the_contract(
    client: TestClient, with_laya: RealAnalyzer, uid: str  # noqa: F811
) -> None:
    analysis_id = analyze(client, with_laya, DEMO_CSV, uid)["analysis_id"]
    items = get_list(client, analysis_id)["items"]
    assert len(items) == 18
    for item in items:
        assert get_detail(client, item["analysis_result_id"])["subscriber_id"] == item["subscriber_id"]
