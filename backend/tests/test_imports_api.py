"""POST /api/imports uç noktasının HTTP testleri."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app import REPO_ROOT
from app.dependencies import get_subscriber_repository
from app.main import app
from app.repositories.memory import InMemorySubscriberRepository
from ml.schema import MAX_CSV_BYTES, REQUIRED_COLUMNS
from tests.test_csv_import_service import build_csv, valid_line
from tests.test_repository_and_importer import FailingRepository

DEMO_CSV = REPO_ROOT / "data" / "examples" / "demo_subscribers_small.csv"


@pytest.fixture
def repo() -> Iterator[InMemorySubscriberRepository]:
    repository = InMemorySubscriberRepository()
    app.dependency_overrides[get_subscriber_repository] = lambda: repository
    yield repository
    app.dependency_overrides.clear()


@pytest.fixture
def client(repo: InMemorySubscriberRepository) -> TestClient:
    return TestClient(app)


def upload(client: TestClient, data: bytes, filename: str = "aboneler.csv"):
    return client.post("/api/imports", files={"file": (filename, data, "text/csv")})


def test_valid_demo_file_returns_summary(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, DEMO_CSV.read_bytes())
    assert response.status_code == 200
    assert response.json() == {"imported_count": 18, "rejected_count": 0, "errors": []}
    assert repo.count() == 18


def test_missing_required_column_returns_422_with_column_names(
    client: TestClient, repo: InMemorySubscriberRepository
) -> None:
    header = ",".join(REQUIRED_COLUMNS[1:])
    line = ",".join(valid_line().split(",")[1:])
    response = upload(client, build_csv(line, header=header))
    assert response.status_code == 422
    assert response.json() == {
        "code": "missing_required_columns",
        "message": "CSV dosyasında zorunlu sütun eksik.",
        "missing_columns": ["subscriber_id"],
    }
    assert repo.count() == 0


def test_9_valid_1_invalid_returns_row_7(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    lines = [valid_line(f"M{i:03d}") for i in range(1, 11)]
    lines[5] = valid_line("M006", payments_due_last_90d="1", late_payments_last_90d="2")
    response = upload(client, build_csv(*lines))
    assert response.status_code == 200
    assert response.json() == {
        "imported_count": 9,
        "rejected_count": 1,
        "errors": [{"row": 7, "message": "Geciken ödeme sayısı toplam ödeme sayısını aşamaz."}],
    }
    assert repo.count() == 9


def test_file_over_limit_returns_413(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, b"x" * (MAX_CSV_BYTES + 1))
    assert response.status_code == 413
    assert response.json() == {
        "code": "file_too_large",
        "message": "CSV dosyası en fazla 10 MB olabilir.",
    }
    assert repo.count() == 0


def test_missing_file_field_returns_422_in_our_format(client: TestClient) -> None:
    response = client.post("/api/imports")
    assert response.status_code == 422
    assert response.json()["code"] == "file_required"


def test_non_csv_extension_returns_invalid_csv(client: TestClient) -> None:
    response = upload(client, DEMO_CSV.read_bytes(), filename="aboneler.xlsx")
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_csv"


def test_storage_failure_returns_503_and_is_not_success() -> None:
    app.dependency_overrides[get_subscriber_repository] = lambda: FailingRepository()
    try:
        response = upload(TestClient(app), build_csv(valid_line("F1")))
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json()["code"] == "storage_error"
    assert "imported_count" not in response.json()


def test_cors_header_present_on_upload_from_vite(client: TestClient) -> None:
    response = client.post(
        "/api/imports",
        files={"file": ("aboneler.csv", DEMO_CSV.read_bytes(), "text/csv")},
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
