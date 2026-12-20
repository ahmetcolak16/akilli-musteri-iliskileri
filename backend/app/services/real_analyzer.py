"""Alp Eren'in `ml.analyzer.SubscriberAnalyzer` sınıfını arka uca bağlar (B3, B4).

Model sunucu açılırken bir kez yüklenir. Yüklenemezse sahte analizöre geçilmez: sunucu yine
açılır, yüklenen kayıtlar korunur ve yeni analizler anlaşılır bir mesajla `failed` olur.
Laya modeli ilk destek mesajında yüklenir; çalışmazsa yalnız mesaj sınıflandırması başarısız
olur, churn ve sadakat sonuçları saklanır.
"""

from __future__ import annotations

import logging
from typing import Any

from app.services.analyzer import Analyzer, AnalyzerInfo, AnalyzerUnavailable

logger = logging.getLogger("uvicorn.error")  # sunucu penceresinde görünür

SELECTION_METHOD = "value_cost_greedy"
# `ml` paketi seçim algoritmasına sürüm vermiyor; yöntem değişirse bu değer artırılır.
SELECTION_VERSION = "1"


def _subscriber_analyzer(**options: Any) -> Any:
    # ML paketleri ağırdır; yalnız gerçek analizör seçildiğinde yüklenir.
    from ml.analyzer import SubscriberAnalyzer

    return SubscriberAnalyzer(**options)


class RealAnalyzer:
    def __init__(self, model: Any) -> None:
        self._model = model
        churn, laya = model.churn_predictor, model.laya_classifier
        self.info = AnalyzerInfo(
            churn_model_name=str(churn.model_name),
            churn_model_version=str(churn.version),
            laya_model_version=f"{laya.model_id}@{laya.revision}" if model.use_laya else None,
            selection_algorithm_name=model.selection_method,
            selection_algorithm_version=SELECTION_VERSION,
        )

    def analyze_batch(self, records: list[dict[str, str]]) -> dict[str, Any]:
        return self._model.analyze_batch(records)


class UnavailableAnalyzer:
    """Model yüklenemediğinde kullanılır; hiçbir sonuç üretmez."""

    info = AnalyzerInfo(
        churn_model_name="unavailable",
        churn_model_version="0",
        laya_model_version=None,
        selection_algorithm_name=SELECTION_METHOD,
        selection_algorithm_version=SELECTION_VERSION,
    )

    def analyze_batch(self, records: list[dict[str, str]]) -> dict[str, Any]:
        raise AnalyzerUnavailable("Analiz modeli yüklenemediği için analiz yapılamadı.")


def load_real_analyzer(*, use_laya: bool = True) -> Analyzer:
    """İstisna fırlatmaz; hatanın nedeni yalnız sunucu günlüğüne yazılır."""
    try:
        analyzer = RealAnalyzer(
            _subscriber_analyzer(use_laya=use_laya, selection_method=SELECTION_METHOD)
        )
    except Exception as exc:
        logger.error(
            "Analiz modeli yüklenemedi, yeni analizler başarısız olacak: %s "
            "(kurulum: backend/README.md, 'Gerçek analiz modeli')",
            exc,
        )
        return UnavailableAnalyzer()
    logger.info(
        "Analiz modeli yüklendi: %s %s",
        analyzer.info.churn_model_name,
        analyzer.info.churn_model_version,
    )
    return analyzer
