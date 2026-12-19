"""Adım 13: gerçek analizörün seçilmesi, yüklenmesi ve yüklenemediğinde olanlar (B3, B4).

Bu dosya modeli ve Laya'yı gerektirmez. Gerçek modelle çalışan testler `tests/ml/` klasöründedir.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.config import read_settings
from app.dependencies import get_analyzer
from app.main import app
from app.services import real_analyzer
from app.services.analyzer import FakeAnalyzer
from app.services.real_analyzer import RealAnalyzer, UnavailableAnalyzer, load_real_analyzer
from tests.test_csv_import_service import build_csv, valid_line
from tests.test_imports_api import upload


class StubSubscriberAnalyzer:
    """`ml.analyzer.SubscriberAnalyzer` ile aynı alan adlarını taşır."""

    def __init__(self, *, use_laya: bool = True, selection_method: str = "") -> None:
        self.churn_predictor = SimpleNamespace(model_name="xgboost", version="1.2.0")
        self.laya_classifier = SimpleNamespace(model_id="ekip/laya", revision="abc123")
        self.use_laya = use_laya
        self.selection_method = selection_method

    def analyze_batch(self, records: list[dict[str, str]]) -> dict[str, Any]:
        return FakeAnalyzer().analyze_batch(records)


def _raise(error: Exception) -> Any:
    def factory(**_: Any) -> Any:
        raise error

    return factory


# --- Ayar ---------------------------------------------------------------------


def test_real_analyzer_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANALYZER", raising=False)
    assert read_settings().analyzer == "real"


@pytest.mark.parametrize(("value", "expected"), [("fake", "fake"), (" REAL ", "real"), ("", "real")])
def test_analyzer_is_read_from_environment(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: str
) -> None:
    monkeypatch.setenv("ANALYZER", value)
    assert read_settings().analyzer == expected


def test_unknown_analyzer_value_stops_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANALYZER", "gercek")
    with pytest.raises(ValueError, match="ANALYZER"):
        read_settings()


@pytest.mark.parametrize(("value", "expected"), [("fake", FakeAnalyzer), ("real", RealAnalyzer)])
def test_setting_selects_the_analyzer(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: type
) -> None:
    monkeypatch.setattr(dependencies, "get_settings", lambda: SimpleNamespace(analyzer=value))
    monkeypatch.setattr(real_analyzer, "_subscriber_analyzer", StubSubscriberAnalyzer)
    dependencies._analyzer.cache_clear()
    try:
        assert isinstance(get_analyzer(), expected)
        assert get_analyzer() is get_analyzer()  # model bir kez yüklenir
    finally:
        dependencies._analyzer.cache_clear()


# --- Yükleme ------------------------------------------------------------------


def test_run_info_comes_from_the_loaded_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(real_analyzer, "_subscriber_analyzer", StubSubscriberAnalyzer)
    info = load_real_analyzer().info
    assert (info.churn_model_name, info.churn_model_version) == ("xgboost", "1.2.0")
    assert info.laya_model_version == "ekip/laya@abc123"
    assert info.selection_algorithm_name == "value_cost_greedy"


def test_laya_version_is_empty_when_laya_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(real_analyzer, "_subscriber_analyzer", StubSubscriberAnalyzer)
    assert load_real_analyzer(use_laya=False).info.laya_model_version is None


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("C:/gizli/yol/churn_model.joblib"),
        ModuleNotFoundError("No module named 'ml.analyzer'"),
        ValueError("bozuk model dosyası"),
    ],
    ids=["model_yok", "paket_yok", "bozuk_dosya"],
)
def test_load_failure_never_falls_back_to_the_fake(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    monkeypatch.setattr(real_analyzer, "_subscriber_analyzer", _raise(error))
    with caplog.at_level(logging.ERROR):
        analyzer = load_real_analyzer()
    assert isinstance(analyzer, UnavailableAnalyzer)
    assert str(error) in caplog.text  # geliştirici nedeni sunucu penceresinde görür


def test_upload_is_kept_and_analysis_fails_clearly_when_model_is_missing(
    client: TestClient, repo: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        real_analyzer, "_subscriber_analyzer", _raise(FileNotFoundError("C:/gizli/yol/model"))
    )
    analyzer = load_real_analyzer()
    app.dependency_overrides[get_analyzer] = lambda: analyzer

    response = upload(client, build_csv(valid_line()))

    assert response.status_code == 200
    assert response.json()["imported_count"] == 1
    body = client.get(f"/api/analyses/{response.json()['analysis_id']}").json()
    assert body["status"] == "failed"
    assert body["error_message"].endswith("Analiz modeli yüklenemediği için analiz yapılamadı.")
    assert "gizli" not in body["error_message"]
    assert repo.count() == 1
