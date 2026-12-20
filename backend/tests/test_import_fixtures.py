"""Senaryo CSV'lerinin POST /api/imports üzerinden uçtan uca testi.

Her dosya için HTTP durum kodu, yanıt gövdesi ve depodaki kayıt sayısı kontrol edilir.
Beklenen sonuçlar tests/fixtures/README.md ile aynıdır.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.repositories.memory import InMemorySubscriberRepository
from tests.helpers import import_summary

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def upload(client: TestClient, name: str):
    data = (FIXTURES / name).read_bytes()
    return client.post("/api/imports", files={"file": (name, data, "text/csv")})


def test_valid_10(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "valid_10.csv")
    assert response.status_code == 200
    assert import_summary(response) == {"imported_count": 10, "rejected_count": 0, "errors": []}
    assert repo.count() == 10


def test_missing_column(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "missing_column.csv")
    assert response.status_code == 422
    assert import_summary(response) == {
        "code": "missing_required_columns",
        "message": "CSV dosyasında zorunlu sütun eksik.",
        "missing_columns": ["subscriber_id"],
    }
    assert repo.count() == 0


def test_mixed_9_valid_1_invalid(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "mixed_9_valid_1_invalid.csv")
    assert response.status_code == 200
    assert import_summary(response) == {
        "imported_count": 9,
        "rejected_count": 1,
        "errors": [{"row": 7, "message": "Geciken ödeme sayısı toplam ödeme sayısını aşamaz."}],
    }
    assert repo.count() == 9


@pytest.mark.parametrize("name", ["header_only.csv", "empty.csv"])
def test_no_data_rows(client: TestClient, repo: InMemorySubscriberRepository, name: str) -> None:
    response = upload(client, name)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "empty_csv"
    assert "missing_columns" not in body
    assert repo.count() == 0


def test_invalid_encoding(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "invalid_encoding.csv")
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_csv"
    assert "UTF-8" in response.json()["message"]
    assert repo.count() == 0


def test_all_invalid(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "all_invalid.csv")
    assert response.status_code == 200
    body = response.json()
    assert body["imported_count"] == 0
    assert body["rejected_count"] == 3
    assert [e["row"] for e in body["errors"]] == [2, 3, 4]
    assert repo.count() == 0


def test_duplicate_rows(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "duplicate_rows.csv")
    assert response.status_code == 200
    body = response.json()
    assert body["imported_count"] == 3
    assert body["rejected_count"] == 1
    assert body["errors"][0]["row"] == 5
    assert "Yinelenen kayıt: DUP-001" in body["errors"][0]["message"]
    assert repo.count() == 3


def test_no_support_message(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "no_support_message.csv")
    assert response.status_code == 200
    assert import_summary(response) == {"imported_count": 5, "rejected_count": 0, "errors": []}
    stored = repo.get("NOMSG-001", date(2026, 12, 7))
    assert stored is not None and stored.latest_support_message is None


def test_duplicate_column(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "duplicate_column.csv")
    assert response.status_code == 422
    assert import_summary(response) == {
        "code": "duplicate_columns",
        "message": "CSV dosyasında aynı sütun başlığı birden fazla kez yer alıyor: subscriber_id. "
        "Her sütun yalnızca bir kez bulunmalıdır.",
        "duplicate_columns": ["subscriber_id"],
    }
    assert repo.count() == 0


def test_edge_values(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    response = upload(client, "edge_values.csv")
    assert response.status_code == 200
    assert import_summary(response) == {
        "imported_count": 2,
        "rejected_count": 4,
        "errors": [
            {"row": 3, "message": "logins_last_30d sıfır veya pozitif tam sayı olmalıdır."},
            {"row": 4, "message": "usage_minutes_last_30d en fazla 2.147.483.647 olabilir."},
            {"row": 5, "message": "payments_due_last_90d en fazla 2.147.483.647 olabilir."},
            {"row": 6, "message": "Satır boş; hiçbir hücrede veri bulunmuyor."},
        ],
    }
    assert repo.count() == 2


def test_all_fixtures_uploaded_in_sequence_do_not_conflict(client: TestClient, repo: InMemorySubscriberRepository) -> None:
    """Ahmet dosyaları aynı sunucuya art arda yüklediğinde ön ekler çakışmamalı."""
    expected_saved = {
        "valid_10.csv": 10,
        "mixed_9_valid_1_invalid.csv": 9,
        "duplicate_rows.csv": 3,
        "no_support_message.csv": 5,
        "edge_values.csv": 2,
    }
    for name, saved in expected_saved.items():
        assert upload(client, name).json()["imported_count"] == saved
    assert repo.count() == sum(expected_saved.values())
