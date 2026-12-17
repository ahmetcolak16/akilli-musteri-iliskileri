"""Analiz işini çalıştırır: kayıtları analizöre verir, sonucu doğrular, durumu yazar.

`POST /api/imports` en az bir kaydı başarıyla yazdığında bu iş arka planda başlar
(FastAPI BackgroundTasks). Yükleme yanıtı analizi beklemez; ön yüz durumu
`GET /api/analyses/{analysis_id}` ile izler (FR-014, FR-016, NFR-014).

Analizör hata verirse ya da eksik/uyumsuz sonuç döndürürse iş `failed` olur ve hiçbir
sonuç saklanmaz (NFR-015). Bu fonksiyon istisna fırlatmaz.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from app.repositories.analysis_jobs import InMemoryAnalysisJobStore
from app.services.analyzer import Analyzer, record_to_analyzer_input
from app.services.csv_import import SubscriberRecord

logger = logging.getLogger(__name__)


class InvalidAnalysisOutput(Exception):
    pass


def _check_output(output: Any, inputs: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Analizör çıktısının her kayıt için tam bir sonuç içerdiğini doğrular."""
    if not isinstance(output, dict) or not isinstance(output.get("subscribers"), list):
        raise InvalidAnalysisOutput("Analiz bileşeni beklenen biçimde sonuç döndürmedi.")
    results = output["subscribers"]
    expected = {(r["subscriber_id"], r["snapshot_date"]) for r in inputs}
    returned = {
        (str(r.get("subscriber_id")), str(r.get("snapshot_date")))
        for r in results
        if isinstance(r, dict)
    }
    if len(results) != len(inputs) or returned != expected:
        raise InvalidAnalysisOutput(
            f"Analiz sonucu eksik: {len(inputs)} aboneden {len(returned & expected)} tanesi için sonuç döndü."
        )
    return results


def run_analysis_job(
    analysis_id: str,
    records: Sequence[SubscriberRecord],
    analyzer: Analyzer,
    store: InMemoryAnalysisJobStore,
) -> None:
    try:
        store.mark_running(analysis_id)
        inputs = [record_to_analyzer_input(r) for r in records]
        output = analyzer.analyze_batch(inputs)
        results = _check_output(output, inputs)
        churn_failed = sum(
            1 for r in results if (r.get("churn") or {}).get("status") != "completed"
        )
        store.mark_completed(
            analysis_id,
            summary=dict(output.get("summary") or {}),
            results=results,
            analyzed_count=len(results) - churn_failed,
            failed_count=churn_failed,
        )
    except InvalidAnalysisOutput as exc:
        logger.error("Analiz %s geçersiz sonuç döndürdü: %s", analysis_id, exc)
        store.mark_failed(analysis_id, str(exc))
    except Exception:
        logger.exception("Analiz %s çalışırken hata oluştu", analysis_id)
        store.mark_failed(analysis_id, "Analiz bileşeni beklenmeyen bir hata verdi.")
