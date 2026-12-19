"""Adım 10: yanıtların ortak sözleşmeye (1.2 taslağı) uyumu (B2, B8)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_analyzer, get_subscriber_repository
from app.main import app
from app.repositories.analysis_jobs import InMemoryAnalysisJobStore
from app.services.analyzer import FakeAnalyzer
from tests.contract_schema import assert_contract, contract, examples, schema_errors
from tests.test_csv_import_service import build_csv, valid_line
from tests.test_imports_api import upload

ANALYSIS_PATH = "/api/analyses/{analysis_id}"


class OneComponentFails:
    """İlk kayıtta tek bir bileşeni başarısız gösterir."""

    info = FakeAnalyzer.info

    def __init__(self, component: str, value: dict[str, Any]) -> None:
        self.component, self.value = component, value

    def analyze_batch(self, rows: list[dict[str, str]]) -> dict[str, Any]:
        output = FakeAnalyzer().analyze_batch(rows)
        output["subscribers"][0][self.component] = self.value
        return output


def test_contract_examples_are_valid_so_the_checker_itself_works() -> None:
    for name, value in examples().items():
        assert schema_errors({"$ref": f"#/components/schemas/{name}"}, value) == [], name
    broken = {**examples()["Import"], "imported_count": 0}
    assert schema_errors({"$ref": "#/components/schemas/Import"}, broken)


# --- POST /api/imports ---------------------------------------------------------


def test_mixed_upload_returns_numeric_analysis_id(client: TestClient) -> None:
    lines = [valid_line(f"M{i}") for i in range(10)]
    lines[5] = valid_line("M5", payments_due_last_90d="1", late_payments_last_90d="2")
    response = upload(client, build_csv(*lines))
    assert_contract(response, "post", "/api/imports")
    body = response.json()
    assert (body["imported_count"], body["rejected_count"]) == (9, 1)
    assert [e["row"] for e in body["errors"]] == [7]
    assert body["analysis_id"] == "1"


def test_each_upload_gets_a_new_analysis_id(client: TestClient) -> None:
    ids = [upload(client, build_csv(valid_line(f"S{i}"))).json()["analysis_id"] for i in range(3)]
    assert ids == ["1", "2", "3"]


def test_analysis_id_is_null_when_nothing_is_saved(client: TestClient) -> None:
    all_invalid = upload(client, build_csv(valid_line(subscription_plan="Altın")))
    assert_contract(all_invalid, "post", "/api/imports")
    data = build_csv(valid_line("T1"))
    upload(client, data)
    repeated = upload(client, data)
    assert_contract(repeated, "post", "/api/imports")
    for response in (all_invalid, repeated):
        assert response.status_code == 200
        assert response.json()["imported_count"] == 0
        assert response.json()["analysis_id"] is None


def test_text_in_file_field_is_validation_error(client: TestClient) -> None:
    response = client.post("/api/imports", files={"file": (None, "metin")})
    assert_contract(response, "post", "/api/imports")
    assert response.status_code == 422
    assert response.json() == {"code": "validation_error", "message": "Gönderilen alanlar geçersiz."}


def test_broken_multipart_body_is_validation_error(client: TestClient) -> None:
    response = client.post(
        "/api/imports", content=b"bozuk", headers={"Content-Type": "multipart/form-data"}
    )
    assert_contract(response, "post", "/api/imports")
    assert response.json()["code"] == "validation_error"


def test_missing_file_still_returns_file_required(client: TestClient) -> None:
    response = client.post("/api/imports")
    assert_contract(response, "post", "/api/imports")
    assert response.json()["code"] == "file_required"


# --- GET /api/analyses/{analysis_id} ---------------------------------------------


def test_completed_analysis_has_exactly_the_contract_fields(client: TestClient) -> None:
    analysis_id = upload(client, build_csv(valid_line("A1"), valid_line("A2"))).json()["analysis_id"]
    response = client.get(f"/api/analyses/{analysis_id}")
    assert_contract(response, "get", ANALYSIS_PATH)
    body = response.json()
    assert body["status"] == "completed"
    assert body["analyzed_subscriber_count"] == 2
    assert body["error_message"] is None
    assert body["resources"] == {
        "initial_budget_try": 2500,
        "initial_support_slots": 15,
        "reserved_budget_try": 0,
        "reserved_support_slots": 0,
        "consumed_budget_try": 0,
        "consumed_support_slots": 0,
        "remaining_budget_try": 2500,
        "remaining_support_slots": 15,
    }
    started, completed = (datetime.fromisoformat(body[k]) for k in ("started_at", "completed_at"))
    assert started.tzinfo is not None and started <= completed


def test_pending_analysis_matches_contract(client: TestClient, jobs: InMemoryAnalysisJobStore) -> None:
    job = jobs.create([])
    response = client.get(f"/api/analyses/{job.analysis_id}")
    assert_contract(response, "get", ANALYSIS_PATH)
    body = response.json()
    assert (body["status"], body["completed_at"], body["analyzed_subscriber_count"]) == ("pending", None, 0)


@pytest.mark.parametrize(
    ("component", "value"),
    [
        ("churn", {"status": "failed", "error": "x"}),
        ("loyalty", {"status": "failed", "error": "x"}),
        ("support_message_analysis", {"status": "Destek mesajı sınıflandırılamadı", "error": "x"}),
    ],
)
def test_component_error_gives_completed_with_errors(
    client: TestClient, component: str, value: dict[str, Any]
) -> None:
    app.dependency_overrides[get_analyzer] = lambda: OneComponentFails(component, value)
    analysis_id = upload(client, build_csv(valid_line("E1"), valid_line("E2"))).json()["analysis_id"]
    response = client.get(f"/api/analyses/{analysis_id}")
    assert_contract(response, "get", ANALYSIS_PATH)
    body = response.json()
    assert body["status"] == "completed_with_errors"
    assert body["analyzed_subscriber_count"] == 2
    assert body["error_message"] == "1 abonenin analizinde bazı bileşenler sonuç üretemedi."


@pytest.mark.parametrize("bad_id", ["abc", "0", "-1", "1.5", "01", "١"])
def test_malformed_analysis_id_is_validation_error(client: TestClient, bad_id: str) -> None:
    response = client.get(f"/api/analyses/{bad_id}")
    assert_contract(response, "get", ANALYSIS_PATH)
    assert (response.status_code, response.json()["code"]) == (422, "validation_error")


@pytest.mark.parametrize("missing_id", ["999", "99999999999999999999"])
def test_unknown_analysis_id_is_404(client: TestClient, missing_id: str) -> None:
    response = client.get(f"/api/analyses/{missing_id}")
    assert_contract(response, "get", ANALYSIS_PATH)
    assert (response.status_code, response.json()["code"]) == (404, "analysis_not_found")


# --- Beklenmeyen hata -------------------------------------------------------------


def test_unexpected_error_hides_details_and_is_readable_by_the_browser(client: TestClient) -> None:
    class Broken:
        def save_import(self, records: Any, run: Any) -> Any:
            raise ValueError("gizli-ayrinti: postgres://kullanici")

    app.dependency_overrides[get_subscriber_repository] = lambda: Broken()
    client.headers["Origin"] = "http://localhost:5173"
    response = upload(client, build_csv(valid_line()))
    assert_contract(response, "post", "/api/imports")
    assert response.status_code == 500
    assert response.json() == {"code": "internal_error", "message": "İşlem tamamlanamadı."}
    assert "gizli-ayrinti" not in response.text
    # CORS başlığı olmazsa tarayıcı gövdeyi React'e vermez; ekran yalnızca "ağ hatası" görür.
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_health_matches_contract(client: TestClient) -> None:
    assert_contract(client.get("/api/health"), "get", "/api/health")


def test_documented_responses_use_contract_codes(client: TestClient) -> None:
    generated = client.get("/openapi.json").json()["paths"]
    for path, method in (
        ("/api/imports", "post"),
        (ANALYSIS_PATH, "get"),
        ("/api/analyses/{analysis_id}/subscribers", "get"),
        ("/api/results/{analysis_result_id}", "get"),
    ):
        ours = set(generated[path][method]["responses"])
        target = set(contract()["paths"][path][method]["responses"])
        assert ours == target - {"401", "403"}, path  # oturum Adım 15'te eklenir


@pytest.mark.parametrize(
    "path", ["/api/analyses/{analysis_id}/subscribers", "/api/results/{analysis_result_id}"]
)
def test_parameters_match_the_contract(client: TestClient, path: str) -> None:
    def allowed(parameter: dict[str, Any]) -> tuple[Any, ...]:
        schemas = [parameter["schema"], *parameter["schema"].get("anyOf", [])]
        limits = [s.get(k) for k in ("minimum", "maximum", "pattern") for s in schemas if s.get(k) is not None]
        return (*sorted(v for s in schemas for v in s.get("enum", [])), *limits)

    def by_name(document: dict[str, Any]) -> dict[str, tuple[Any, ...]]:
        return {p["name"]: allowed(p) for p in document["paths"][path]["get"]["parameters"]}

    assert by_name(client.get("/openapi.json").json()) == by_name(contract())


@pytest.mark.parametrize("url", ["/api/analyses/1/subscribers", "/api/results/1"])
def test_lists_explain_that_they_need_postgresql(client: TestClient, url: str) -> None:
    response = client.get(url)
    assert (response.status_code, response.json()["code"]) == (500, "internal_error")
    assert "DATABASE_URL" in response.json()["message"]
