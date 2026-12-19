"""Eğitilmiş churn modeliyle çalışan testlerin ortak fixture'ları.

Model dosyası Git'te yoktur. Dosya ya da ML paketleri eksikse bu testler atlanır; nasıl
hazırlanacağı `backend/README.md` içindedir. Laya modeli bilgisayarda yoksa Laya isteyen
testler de atlanır, test sırasında indirme yapılmaz.
"""

from __future__ import annotations

import pytest

from app import REPO_ROOT
from app.services.real_analyzer import RealAnalyzer, load_real_analyzer


@pytest.fixture(scope="session")
def model_ready() -> None:
    pytest.importorskip("joblib", reason="ML paketleri kurulu değil.")
    pytest.importorskip("ml.analyzer", reason="ml/analyzer.py bu dalda yok.")
    if not (REPO_ROOT / "ml" / "artifacts" / "churn_model.joblib").is_file():
        pytest.skip("Churn modeli eğitilmemiş: python -m ml.train_churn")


@pytest.fixture(scope="session")
def without_laya(model_ready: None) -> RealAnalyzer:
    analyzer = load_real_analyzer(use_laya=False)
    assert isinstance(analyzer, RealAnalyzer)
    return analyzer


@pytest.fixture(scope="session")
def with_laya(model_ready: None) -> RealAnalyzer:
    hub = pytest.importorskip("huggingface_hub", reason="ML paketleri kurulu değil.")
    from ml.laya_classifier import LAYA_MODEL_ID, LAYA_REVISION

    try:
        hub.snapshot_download(LAYA_MODEL_ID, revision=LAYA_REVISION, local_files_only=True)
    except Exception:
        pytest.skip("Laya modeli bu bilgisayara indirilmemiş.")
    analyzer = load_real_analyzer()
    assert isinstance(analyzer, RealAnalyzer)
    return analyzer
