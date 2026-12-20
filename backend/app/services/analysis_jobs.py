"""Analiz işini çalıştırır: kapsamı okur, analizöre verir, sonucu doğrular ve kaydeder.

`POST /api/imports` en az bir kaydı başarıyla yazdığında bu iş arka planda başlar
(FastAPI BackgroundTasks). Yükleme yanıtı analizi beklemez; ön yüz durumu
`GET /api/analyses/{analysis_id}` ile izler (FR-014, FR-016, NFR-014).

Analizör hata verirse, eksik ya da uyumsuz sonuç döndürürse veya sonuçlar kaydedilemezse iş
`failed` olur ve hiçbir sonuç saklanmaz (NFR-015). Bütün kayıtlar işlenip bazılarında tek bir
bileşen (churn, sadakat, Laya) hata verdiyse iş `completed_with_errors` olur.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from app.repositories.base import AnalysisStore, RepositoryError
from app.services.analyzer import (
    CLASSIFIED_STATUS,
    NO_MESSAGE_STATUS,
    Analyzer,
    AnalyzerUnavailable,
    record_to_analyzer_input,
)
from app.services.mapping import InvalidAnalysisOutput

logger = logging.getLogger(__name__)

# Analizler sırayla çalışır: iki analiz aynı abonenin eski önerisini aynı anda değiştiremez.
_analysis_lock = threading.Lock()


def _check_output(output: Any, inputs: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Her kayıt için tam bir sonuç olduğunu doğrular; sonuçları kayıt sırasıyla döndürür."""
    if not isinstance(output, dict) or not isinstance(output.get("subscribers"), list):
        raise InvalidAnalysisOutput("Analiz bileşeni beklenen biçimde sonuç döndürmedi.")
    results = output["subscribers"]
    expected = [(r["subscriber_id"], r["snapshot_date"]) for r in inputs]
    by_key = {
        (str(r.get("subscriber_id")), str(r.get("snapshot_date"))): r
        for r in results
        if isinstance(r, dict)
    }
    if len(results) != len(inputs) or by_key.keys() != set(expected):
        raise InvalidAnalysisOutput(
            f"Analiz sonucu kayıtlarla eşleşmiyor: {len(inputs)} aboneden "
            f"{len(by_key.keys() & set(expected))} tanesi için sonuç döndü."
        )
    return [by_key[key] for key in expected]


def _has_component_error(result: dict[str, Any]) -> bool:
    """Destek mesajının bulunmaması olağan durumdur, hata sayılmaz (FR-012)."""

    def status(component: str) -> Any:
        return (result.get(component) or {}).get("status")

    return (
        status("churn") != "completed"
        or status("loyalty") != "completed"
        or status("support_message_analysis") not in (CLASSIFIED_STATUS, NO_MESSAGE_STATUS)
    )


def _analyze_and_save(analysis_id: str, analyzer: Analyzer, store: AnalysisStore) -> None:
    store.mark_running(analysis_id)
    started = time.perf_counter()
    scope = store.load_scope(analysis_id)
    inputs = [record_to_analyzer_input(s.record) for s in scope]
    output = analyzer.analyze_batch(inputs)
    results = _check_output(output, inputs)
    store.mark_completed(
        analysis_id,
        scope=scope,
        results=results,
        summary=dict(output.get("summary") or {}),
        error_count=sum(map(_has_component_error, results)),
        elapsed_ms=round((time.perf_counter() - started) * 1000),
    )


def run_analysis_job(analysis_id: str, analyzer: Analyzer, store: AnalysisStore) -> None:
    """İstisna fırlatmaz; hata analizin durumuna ve günlüğe yazılır."""
    with _analysis_lock:
        try:
            _analyze_and_save(analysis_id, analyzer, store)
            return
        except InvalidAnalysisOutput as exc:
            logger.error("Analiz %s geçersiz sonuç döndürdü: %s", analysis_id, exc)
            reason = str(exc)
        except AnalyzerUnavailable as exc:
            logger.error("Analiz %s çalıştırılamadı: %s", analysis_id, exc)
            reason = str(exc)
        except RepositoryError:
            logger.exception("Analiz %s veritabanı hatasıyla durdu", analysis_id)
            reason = "Sonuçlar veritabanına kaydedilemedi."
        except Exception:
            logger.exception("Analiz %s çalışırken hata oluştu", analysis_id)
            reason = "Analiz bileşeni beklenmeyen bir hata verdi."
        try:
            store.mark_failed(analysis_id, reason)
        except RepositoryError:
            # Durum yazılamadıysa analiz, sunucu yeniden açıldığında `failed` yapılır.
            logger.exception("Analiz %s başarısız olarak işaretlenemedi", analysis_id)
