"""Adım 12: analizin PostgreSQL'de çalışması ve sonuçların tek işlemde yazılması (B3, B4)."""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app import REPO_ROOT
from app.dependencies import get_analyzer
from app.main import app
from app.repositories.base import NewRun, RepositoryError
from app.repositories.postgres_analyses import PostgresAnalysisStore
from app.repositories.postgres_imports import PostgresSubscriberRepository
from app.services.analysis_jobs import run_analysis_job
from app.services.analyzer import FakeAnalyzer
from app.services.csv_import import parse_and_validate
from tests.contract_schema import assert_contract
from tests.test_csv_import_service import build_csv, valid_line
from tests.test_imports_api import upload
from tests.test_mapping import EXAMPLES

FIXTURES = Path(__file__).parent.parent / "fixtures"
DEMO_CSV = REPO_ROOT / "data" / "examples" / "demo_subscribers_small.csv"
BIG_CSV = REPO_ROOT / "data" / "examples" / "subscribers_1000.csv"
Rows = Callable[..., list[dict[str, Any]]]

# FakeAnalyzer bu satırı "Yüksek" risk sayar ve Premium olduğu için VIP paketini önerir.
HIGH_RISK = dict(
    logins_last_30d="1", logins_prev_30d="14", usage_minutes_last_30d="18",
    payments_due_last_90d="3", late_payments_last_90d="1", subscription_plan="Premium",
)
LOW_RISK = dict(
    logins_last_30d="12", logins_prev_30d="12", usage_minutes_last_30d="400",
    payments_due_last_90d="3", late_payments_last_90d="0",
)


class Altered(FakeAnalyzer):
    """Sahte çıktıyı test için değiştirir."""

    def __init__(self, change: Callable[[dict[str, Any]], None]) -> None:
        self._change = change

    def analyze_batch(self, records: list[dict[str, str]]) -> dict[str, Any]:
        output = super().analyze_batch(records)
        self._change(output)
        return output


@pytest.fixture
def rows(pool: ConnectionPool) -> Rows:
    def run(sql: str, *params: object) -> list[dict[str, Any]]:
        with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(sql, params).fetchall()

    return run


@pytest.fixture
def use_analyzer(pg_client: TestClient) -> Iterator[Callable[[Any], None]]:
    def set_analyzer(analyzer: Any) -> None:
        app.dependency_overrides[get_analyzer] = lambda: analyzer

    yield set_analyzer


def prefixed(path: Path, uid: str) -> bytes:
    header, *lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join([header, *(uid + line for line in lines)]).encode()


def run_and_get(client: TestClient, data: bytes) -> dict[str, Any]:
    body = upload(client, data).json()
    response = client.get(f"/api/analyses/{body['analysis_id']}")
    assert_contract(response, "get", "/api/analyses/{analysis_id}")
    return response.json()


def counts(rows: Rows, analysis_id: str) -> tuple[int, int, int]:
    """(sonuç, aday, öneri) sayıları."""
    return tuple(
        rows(f"SELECT count(*) AS n FROM {table} WHERE analysis_run_id = %s", analysis_id)[0]["n"]
        for table in ("analysis_results", "intervention_candidates", "intervention_recommendations")
    )


def pending_run(repo: PostgresSubscriberRepository, uid: str, *lines: str) -> str:
    records = parse_and_validate(build_csv(*lines)).valid_records
    return repo.save_import(records, NewRun.for_analyzer(uid, FakeAnalyzer.info)).analysis_id


# --- Başarılı analiz -----------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [(FIXTURES / "mixed_9_valid_1_invalid.csv", 9), (DEMO_CSV, 18), (BIG_CSV, 1000)],
    ids=["karma", "demo", "bin_satir"],
)
def test_every_saved_row_gets_one_result(
    pg_client: TestClient, rows: Rows, uid: str, path: Path, expected: int
) -> None:
    body = run_and_get(pg_client, prefixed(path, uid))
    assert (body["status"], body["analyzed_subscriber_count"]) == ("completed", expected), body
    assert body["error_message"] is None and body["completed_at"] >= body["started_at"]
    results, _, recommendations = counts(rows, body["analysis_id"])
    assert (results, recommendations) == (expected, expected)
    resources = body["resources"]
    assert resources["remaining_budget_try"] >= 0 and resources["remaining_support_slots"] >= 0


def test_partial_payment_is_stored(pg_client: TestClient, rows: Rows, uid: str) -> None:
    line = valid_line(f"{uid}1", payments_due_last_90d="3", late_payments_last_90d="1")
    body = run_and_get(pg_client, build_csv(line))
    row = rows("SELECT * FROM analysis_results WHERE analysis_run_id = %s", body["analysis_id"])[0]
    assert row["payment_regularity_status"] == "Kısmen Düzenli"
    assert row["payment_regularity_score"] == Decimal("66.70")
    assert row["review_status"] == "unreviewed"


def test_vip_offer_reserves_resources_once(pg_client: TestClient, rows: Rows, uid: str) -> None:
    body = run_and_get(pg_client, build_csv(valid_line(f"{uid}1", **HIGH_RISK)))
    resources = body["resources"]
    assert (resources["reserved_budget_try"], resources["reserved_support_slots"]) == (89.85, 1)
    assert (resources["remaining_budget_try"], resources["remaining_support_slots"]) == (2410.15, 14)
    rec = rows(
        "SELECT r.*, c.offer_code, c.offer_type FROM intervention_recommendations r"
        " JOIN intervention_candidates c ON c.id = r.selected_candidate_id WHERE r.analysis_run_id = %s",
        body["analysis_id"],
    )[0]
    assert (rec["offer_code"], rec["resource_status"], rec["is_current"]) == (
        "vip_retention_bundle", "reserved", True,
    )
    assert rec["offer_type"] and rec["selection_rationale"]


def test_new_analysis_supersedes_old_offer_even_without_a_new_one(
    pg_client: TestClient, rows: Rows, uid: str
) -> None:
    first = run_and_get(pg_client, build_csv(valid_line(f"{uid}1", **HIGH_RISK)))
    second = run_and_get(
        pg_client, build_csv(valid_line(f"{uid}1", snapshot_date="2026-12-08", **LOW_RISK))
    )
    assert second["resources"]["reserved_support_slots"] == 0
    recs = rows(
        "SELECT r.is_current, r.resource_status, c.offer_code FROM intervention_recommendations r"
        " JOIN intervention_candidates c ON c.id = r.selected_candidate_id"
        " WHERE r.subscriber_id = %s ORDER BY r.analysis_run_id",
        f"{uid}1",
    )
    assert [(r["is_current"], r["resource_status"], r["offer_code"]) for r in recs] == [
        (False, "released", "vip_retention_bundle"),
        (True, "none", "no_intervention"),
    ]
    released = pg_client.get(f"/api/analyses/{first['analysis_id']}").json()["resources"]
    assert released["remaining_budget_try"] == 2500


def test_two_dates_in_one_file_give_two_results_and_one_recommendation(
    pg_client: TestClient, rows: Rows, uid: str
) -> None:
    body = run_and_get(
        pg_client,
        build_csv(
            valid_line(f"{uid}1", snapshot_date="2026-12-08", **HIGH_RISK),
            valid_line(f"{uid}1", snapshot_date="2026-12-07", **HIGH_RISK),
        ),
    )
    assert body["status"] == "completed", body
    results, _, recommendations = counts(rows, body["analysis_id"])
    assert (results, recommendations) == (2, 1)
    older = rows(
        "SELECT c.offer_code, c.non_selection_reason FROM intervention_candidates c"
        " JOIN subscribers s ON s.id = c.subscriber_record_id"
        " WHERE c.analysis_run_id = %s AND s.snapshot_date = '2026-12-07'",
        body["analysis_id"],
    )
    assert [c["offer_code"] for c in older] == ["no_intervention"]
    assert older[0]["non_selection_reason"]  # gerekçe kaybolmaz


def test_alps_real_examples_fit_the_schema(
    pg_client: TestClient, use_analyzer: Any, rows: Rows, uid: str
) -> None:
    by_id = {
        x["subscriber_id"]: x
        for name, x in EXAMPLES.items()
        if not name.startswith("simulated")
    }

    def use_examples(output: dict[str, Any]) -> None:
        for i, item in enumerate(output["subscribers"]):
            example = by_id.get(item["subscriber_id"].removeprefix(uid))
            if example:
                output["subscribers"][i] = {**copy.deepcopy(example), "subscriber_id": item["subscriber_id"]}

    use_analyzer(Altered(use_examples))
    body = run_and_get(pg_client, prefixed(DEMO_CSV, uid))
    assert (body["status"], body["analyzed_subscriber_count"]) == ("completed", 18), body
    stored = rows(
        "SELECT a.churn_probability FROM analysis_results a JOIN subscribers s"
        " ON s.id = a.subscriber_record_id WHERE s.subscriber_id = %s",
        f"{uid}DEMO-003",
    )
    assert stored == [{"churn_probability": Decimal("0.67670")}]


@pytest.mark.parametrize("name", ["simulated_laya_failure", "simulated_invalid_payment_failure"])
def test_alps_failure_examples_complete_with_errors(
    pg_client: TestClient, use_analyzer: Any, rows: Rows, uid: str, name: str
) -> None:
    def use_example(output: dict[str, Any]) -> None:
        for i, item in enumerate(output["subscribers"]):
            if item["subscriber_id"] == f"{uid}DEMO-001":
                example = copy.deepcopy(EXAMPLES[name])
                output["subscribers"][i] = {**example, "subscriber_id": item["subscriber_id"]}

    use_analyzer(Altered(use_example))
    body = run_and_get(pg_client, prefixed(DEMO_CSV, uid))
    assert (body["status"], body["analyzed_subscriber_count"]) == ("completed_with_errors", 18), body
    assert body["error_message"].startswith("1 abonenin")
    row = rows(
        "SELECT a.* FROM analysis_results a JOIN subscribers s ON s.id = a.subscriber_record_id"
        " WHERE s.subscriber_id = %s",
        f"{uid}DEMO-001",
    )[0]
    if name == "simulated_invalid_payment_failure":
        assert (row["churn_status"], row["churn_probability"]) == ("failed", None)
    else:
        assert (row["support_message_category"], row["laya_confidence_score"]) == ("Belirlenemedi", None)


def test_real_zero_probability_is_stored_as_zero(
    pg_client: TestClient, use_analyzer: Any, rows: Rows, uid: str
) -> None:
    def zero(output: dict[str, Any]) -> None:
        output["subscribers"][0]["churn"].update(churn_probability=0.0, risk_level="Düşük")

    use_analyzer(Altered(zero))
    body = run_and_get(pg_client, build_csv(valid_line(f"{uid}1", **LOW_RISK)))
    row = rows("SELECT * FROM analysis_results WHERE analysis_run_id = %s", body["analysis_id"])[0]
    assert (row["churn_probability"], row["risk_level"]) == (0, "Düşük")


# --- Başarısız analiz hiçbir sonuç bırakmaz --------------------------------------


def _drop_last(output: dict[str, Any]) -> None:
    output["subscribers"].pop()


def _repeat_first(output: dict[str, Any]) -> None:
    output["subscribers"][-1] = output["subscribers"][0]


def _add_stranger(output: dict[str, Any]) -> None:
    output["subscribers"].append({**output["subscribers"][0], "subscriber_id": "baskasi"})


def _nan(output: dict[str, Any]) -> None:
    output["subscribers"][-1]["churn"]["churn_probability"] = float("nan")


def _over_budget(output: dict[str, Any]) -> None:
    rec = output["subscribers"][-1]["intervention_recommendation"]
    for alternative in rec["evaluated_alternatives"]:
        alternative["estimated_cost_try"] = 99999.0


@pytest.mark.parametrize("change", [_drop_last, _repeat_first, _add_stranger, _nan, _over_budget])
def test_bad_output_fails_the_run_and_keeps_no_results(
    pg_client: TestClient, use_analyzer: Any, rows: Rows, uid: str, change: Any
) -> None:
    use_analyzer(Altered(change))
    body = run_and_get(
        pg_client, build_csv(*(valid_line(f"{uid}{i}", **HIGH_RISK) for i in range(3)))
    )
    assert (body["status"], body["analyzed_subscriber_count"]) == ("failed", 0)
    assert body["error_message"].startswith("Analiz tamamlanamadı")
    assert "chk_" not in body["error_message"] and "psycopg" not in body["error_message"]
    assert counts(rows, body["analysis_id"]) == (0, 0, 0)
    assert body["resources"]["reserved_support_slots"] == 0
    # Kayıtlar durur, yalnız analiz başarısızdır.
    saved = rows("SELECT count(*) AS n FROM subscribers WHERE starts_with(subscriber_id, %s)", uid)
    assert saved[0]["n"] == 3


def test_failed_new_analysis_keeps_the_old_offer(
    pg_client: TestClient, use_analyzer: Any, rows: Rows, uid: str
) -> None:
    run_and_get(pg_client, build_csv(valid_line(f"{uid}1", **HIGH_RISK)))
    use_analyzer(Altered(_over_budget))
    failed = run_and_get(
        pg_client, build_csv(valid_line(f"{uid}1", snapshot_date="2026-12-08", **HIGH_RISK))
    )
    assert failed["status"] == "failed"
    recs = rows("SELECT is_current, resource_status FROM intervention_recommendations WHERE subscriber_id = %s", f"{uid}1")
    assert recs == [{"is_current": True, "resource_status": "reserved"}]


# --- Durum geçişleri ------------------------------------------------------------


def test_status_moves_from_pending_to_running_to_completed(
    pg_repo: PostgresSubscriberRepository, uid: str
) -> None:
    analysis_id = pending_run(pg_repo, uid, valid_line(f"{uid}1"))
    seen = [pg_repo.analyses.get(analysis_id).status]
    run_analysis_job(
        analysis_id,
        Altered(lambda _: seen.append(pg_repo.analyses.get(analysis_id).status)),
        pg_repo.analyses,
    )
    seen.append(pg_repo.analyses.get(analysis_id).status)
    assert seen == ["pending", "running", "completed"]


@pytest.fixture
def server_store(pool: ConnectionPool) -> Iterator[PostgresAnalysisStore]:
    store = PostgresAnalysisStore(pool)
    yield store
    store.close()


def test_second_server_does_not_touch_the_first_ones_runs(
    pg_repo: PostgresSubscriberRepository,
    server_store: PostgresAnalysisStore,
    pool: ConnectionPool,
    uid: str,
) -> None:
    server_store.fail_interrupted_runs()
    running = pending_run(pg_repo, uid, valid_line(f"{uid}1"))
    server_store.mark_running(running)

    second = PostgresAnalysisStore(pool)
    assert second.fail_interrupted_runs() == 0
    assert server_store.get(running).status == "running"

    server_store.close()  # ilk sunucu kapandı
    assert second.fail_interrupted_runs() >= 1
    assert second.get(running).status == "failed"
    second.close()


def test_interrupted_runs_fail_on_startup(
    pg_repo: PostgresSubscriberRepository, server_store: PostgresAnalysisStore, uid: str
) -> None:
    store = server_store
    waiting = pending_run(pg_repo, f"{uid}a", valid_line(f"{uid}1"))
    running = pending_run(pg_repo, f"{uid}b", valid_line(f"{uid}2"))
    done = pending_run(pg_repo, f"{uid}c", valid_line(f"{uid}3"))
    store.mark_running(running)
    run_analysis_job(done, FakeAnalyzer(), store)

    assert store.fail_interrupted_runs() >= 2
    for analysis_id in (waiting, running):
        job = store.get(analysis_id)
        assert job.status == "failed" and job.completed_at is not None
        assert "sunucu kapandı" in job.error_message
    assert store.get(done).status == "completed"


def test_finished_run_cannot_be_completed_again(
    pg_repo: PostgresSubscriberRepository, rows: Rows, uid: str
) -> None:
    store = pg_repo.analyses
    analysis_id = pending_run(pg_repo, uid, valid_line(f"{uid}1"))
    store.mark_failed(analysis_id, "deneme")
    with pytest.raises(RepositoryError):
        store.mark_running(analysis_id)
    run_analysis_job(analysis_id, FakeAnalyzer(), store)
    assert store.get(analysis_id).status == "failed"
    assert counts(rows, analysis_id) == (0, 0, 0)


def test_scope_contains_only_this_upload(pg_repo: PostgresSubscriberRepository, uid: str) -> None:
    pending_run(pg_repo, f"{uid}a", valid_line(f"{uid}1"))
    records = parse_and_validate(
        build_csv(valid_line(f"{uid}9", last_login_at=""), valid_line(f"{uid}2"))
    ).valid_records
    saved = pg_repo.save_import(records, NewRun.for_analyzer(uid, FakeAnalyzer.info))
    assert pg_repo.analyses.load_scope(saved.analysis_id) == saved.saved
