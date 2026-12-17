"""Adım 8: analiz iş akışı (FR-014, FR-016, NFR-014, NFR-015)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import REPO_ROOT
from app.dependencies import get_analyzer
from app.main import app
from app.repositories.analysis_jobs import AnalysisStatus, InMemoryAnalysisJobStore
from app.repositories.memory import InMemorySubscriberRepository
from app.services.analysis_jobs import run_analysis_job
from app.services.analyzer import FakeAnalyzer, record_to_analyzer_input
from app.services.csv_import import SubscriberRecord, parse_and_validate
from ml.schema import validate_subscriber_row
from tests.test_csv_import_service import build_csv, valid_line
from tests.test_imports_api import upload
from tests.test_repository_and_importer import FailingRepository

DEMO_CSV = REPO_ROOT / "data" / "examples" / "demo_subscribers_small.csv"


def demo_records() -> list[SubscriberRecord]:
    return parse_and_validate(DEMO_CSV.read_bytes()).valid_records


def records(*lines: str) -> list[SubscriberRecord]:
    return parse_and_validate(build_csv(*lines)).valid_records


class ExplodingAnalyzer:
    def analyze_batch(self, rows: list[dict[str, str]]) -> dict[str, Any]:
        raise RuntimeError("model dosyası okunamadı")


class PartialAnalyzer:
    """Son abonenin sonucunu düşürür: yarım kalmış çalışmayı taklit eder."""

    def analyze_batch(self, rows: list[dict[str, str]]) -> dict[str, Any]:
        output = FakeAnalyzer().analyze_batch(rows)
        output["subscribers"] = output["subscribers"][:-1]
        return output


class OneChurnFailureAnalyzer:
    def analyze_batch(self, rows: list[dict[str, str]]) -> dict[str, Any]:
        output = FakeAnalyzer().analyze_batch(rows)
        output["subscribers"][0]["churn"] = {"status": "failed", "churn_probability": None}
        return output


# --- Analizöre giden veri ve FakeAnalyzer -------------------------------------


def test_analyzer_input_is_csv_row_shaped_and_passes_shared_validation() -> None:
    for record in demo_records():
        row = record_to_analyzer_input(record)
        assert all(isinstance(v, str) for v in row.values())
        assert validate_subscriber_row(row, row_num=record.source_row) == []


def test_analyzer_input_formats() -> None:
    record = records(valid_line(last_login_at="2026-12-03T18:00:00+03:00"))[0]
    row = record_to_analyzer_input(record)
    assert row["last_login_at"] == "2026-12-03T15:00:00Z"
    assert row["latest_support_message"] == ""
    assert row["logins_last_30d"] == "4"


def test_fake_analyzer_matches_real_analyzer_shape() -> None:
    rows = [record_to_analyzer_input(r) for r in demo_records()]
    output = FakeAnalyzer().analyze_batch(rows)
    assert output["summary"]["analyzer"] == "fake"
    assert output["summary"]["total_subscribers"] == 18
    for item in output["subscribers"]:
        assert set(item) >= {
            "subscriber_id",
            "snapshot_date",
            "churn",
            "loyalty",
            "support_message_analysis",
            "intervention_recommendation",
        }
        assert item["churn"]["status"] == "completed"
        assert 0 <= item["churn"]["churn_probability"] <= 1
        assert item["churn"]["risk_level"] in {"Düşük", "Orta", "Yüksek"}


def test_fake_analyzer_is_deterministic_and_marks_missing_message() -> None:
    rows = [record_to_analyzer_input(r) for r in demo_records()]
    assert FakeAnalyzer().analyze_batch(rows) == FakeAnalyzer().analyze_batch(rows)
    no_message = [
        s for s in FakeAnalyzer().analyze_batch(rows)["subscribers"]
        if s["support_message_analysis"]["status"] == "Destek mesajı yok"
    ]
    assert no_message  # demo verisinde mesajsız aboneler var
    assert all(s["support_message_analysis"]["category"] is None for s in no_message)


# --- İş durumu ve sonuçların bütünlüğü (servis) ------------------------------


def test_new_job_is_pending() -> None:
    store = InMemoryAnalysisJobStore()
    job = store.create(3)
    assert job.status is AnalysisStatus.PENDING
    assert job.started_at is None and job.summary is None


def test_successful_job_completes_with_summary_and_results() -> None:
    store = InMemoryAnalysisJobStore()
    recs = demo_records()
    job = store.create(len(recs))
    run_analysis_job(job.analysis_id, recs, FakeAnalyzer(), store)
    done = store.get(job.analysis_id)
    assert done.status is AnalysisStatus.COMPLETED
    assert done.analyzed_count == 18 and done.failed_count == 0
    assert done.summary["total_subscribers"] == 18
    assert len(done.results) == 18
    assert done.started_at <= done.finished_at
    assert done.message == "Analiz tamamlandı: 18 abone analiz edildi."


def test_job_is_running_while_analyzer_works() -> None:
    store = InMemoryAnalysisJobStore()
    seen: list[AnalysisStatus] = []

    class Spy:
        def analyze_batch(self, rows: list[dict[str, str]]) -> dict[str, Any]:
            seen.append(store.get(job.analysis_id).status)
            return FakeAnalyzer().analyze_batch(rows)

    job = store.create(1)
    run_analysis_job(job.analysis_id, records(valid_line()), Spy(), store)
    assert seen == [AnalysisStatus.RUNNING]


@pytest.mark.parametrize(
    ("analyzer", "reason"),
    [
        (ExplodingAnalyzer(), "beklenmeyen bir hata"),
        (PartialAnalyzer(), "2 aboneden 1 tanesi için sonuç döndü"),
    ],
)
def test_failed_or_partial_analysis_keeps_no_results(analyzer: Any, reason: str) -> None:
    store = InMemoryAnalysisJobStore()
    job = store.create(2)
    run_analysis_job(job.analysis_id, records(valid_line("A1"), valid_line("A2")), analyzer, store)
    failed = store.get(job.analysis_id)
    assert failed.status is AnalysisStatus.FAILED
    assert failed.results == [] and failed.summary is None
    assert failed.analyzed_count == 0
    assert failed.message.startswith("Analiz tamamlanamadı; hiçbir analiz sonucu kaydedilmedi.")
    assert reason in failed.message


def test_malformed_output_fails_job() -> None:
    class Garbage:
        def analyze_batch(self, rows: list[dict[str, str]]) -> Any:
            return ["beklenmeyen"]

    store = InMemoryAnalysisJobStore()
    job = store.create(1)
    run_analysis_job(job.analysis_id, records(valid_line()), Garbage(), store)
    assert store.get(job.analysis_id).status is AnalysisStatus.FAILED


def test_per_subscriber_churn_failure_is_counted_not_hidden() -> None:
    store = InMemoryAnalysisJobStore()
    job = store.create(2)
    run_analysis_job(
        job.analysis_id, records(valid_line("C1"), valid_line("C2")), OneChurnFailureAnalyzer(), store
    )
    done = store.get(job.analysis_id)
    assert done.status is AnalysisStatus.COMPLETED
    assert (done.analyzed_count, done.failed_count) == (1, 1)
    assert "1 abone için risk tahmini yapılamadı" in done.message


# --- HTTP: yükleme analizi başlatır, durum sorgulanır --------------------------


def test_valid_upload_starts_analysis_and_status_is_queryable(
    client: TestClient, jobs: InMemoryAnalysisJobStore
) -> None:
    response = upload(client, build_csv(*(valid_line(f"P{i}") for i in range(10))))
    body = response.json()
    assert body["imported_count"] == 10
    analysis = client.get(f"/api/analyses/{body['analysis_id']}")
    assert analysis.status_code == 200
    status = analysis.json()
    assert status["status"] == "completed"
    assert status["subscriber_count"] == 10
    assert status["analyzed_count"] == 10
    assert status["summary"]["analyzer"] == "fake"
    assert status["finished_at"] is not None


def test_only_newly_saved_records_are_analyzed(
    client: TestClient, jobs: InMemoryAnalysisJobStore
) -> None:
    first = [valid_line(f"N{i}") for i in range(3)]
    upload(client, build_csv(*first))
    second = upload(client, build_csv(*first, valid_line("N9")))  # 3 tekrar + 1 yeni
    body = second.json()
    assert (body["imported_count"], body["rejected_count"]) == (1, 3)
    assert jobs.get(body["analysis_id"]).subscriber_count == 1


def test_mixed_file_analyzes_only_valid_rows(client: TestClient, jobs: InMemoryAnalysisJobStore) -> None:
    lines = [valid_line(f"M{i}") for i in range(10)]
    lines[5] = valid_line("M5", payments_due_last_90d="1", late_payments_last_90d="2")
    body = upload(client, build_csv(*lines)).json()
    assert jobs.get(body["analysis_id"]).subscriber_count == 9


@pytest.mark.parametrize(
    "data",
    [
        build_csv(valid_line(subscription_plan="Altın"), valid_line("X2", snapshot_date="dün")),
        build_csv(valid_line(), header="subscriber_id"),  # 422 eksik sütun
        b"",  # 422 boş dosya
    ],
    ids=["tum_satirlar_hatali", "eksik_sutun", "bos_dosya"],
)
def test_no_saved_record_means_no_analysis(
    client: TestClient, jobs: InMemoryAnalysisJobStore, data: bytes
) -> None:
    response = upload(client, data)
    assert "analysis_id" not in response.json()
    assert jobs.count() == 0


def test_duplicate_reupload_starts_no_analysis(client: TestClient, jobs: InMemoryAnalysisJobStore) -> None:
    data = build_csv(valid_line("D1"))
    upload(client, data)
    again = upload(client, data).json()
    assert again["imported_count"] == 0
    assert "analysis_id" not in again
    assert jobs.count() == 1


def test_storage_error_starts_no_analysis(jobs: InMemoryAnalysisJobStore) -> None:
    from app.dependencies import get_subscriber_repository

    app.dependency_overrides[get_subscriber_repository] = lambda: FailingRepository()
    try:
        response = upload(TestClient(app), build_csv(valid_line()))
    finally:
        app.dependency_overrides.pop(get_subscriber_repository, None)
    assert response.status_code == 503
    assert jobs.count() == 0


def test_failed_analysis_does_not_undo_import(
    client: TestClient, repo: InMemorySubscriberRepository
) -> None:
    app.dependency_overrides[get_analyzer] = lambda: ExplodingAnalyzer()
    response = upload(client, build_csv(valid_line("F1"), valid_line("F2")))
    body = response.json()
    assert response.status_code == 200
    assert body["imported_count"] == 2
    assert repo.count() == 2  # kayıtlar korunur; yalnızca analiz başarısız
    status = client.get(f"/api/analyses/{body['analysis_id']}").json()
    assert status["status"] == "failed"
    assert status["summary"] is None
    assert status["analyzed_count"] == 0
    assert status["message"].startswith("Analiz tamamlanamadı")


def test_pending_job_status_over_http(client: TestClient, jobs: InMemoryAnalysisJobStore) -> None:
    job = jobs.create(5)
    status = client.get(f"/api/analyses/{job.analysis_id}").json()
    assert status["status"] == "pending"
    assert status["started_at"] is None
    assert status["summary"] is None
    assert status["subscriber_count"] == 5


def test_unknown_analysis_returns_404(client: TestClient) -> None:
    response = client.get("/api/analyses/yok")
    assert response.status_code == 404
    assert response.json()["code"] == "analysis_not_found"
