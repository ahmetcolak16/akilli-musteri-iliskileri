"""Analiz işlerinin durum kaydı (bellek içi).

Her başarılı yükleme bir analiz işi açar. İşin durumu `GET /api/analyses/{analysis_id}`
ile sorgulanır. Talha'nın şeması gelince (Faz C) aynı arayüzle PostgreSQL'e taşınır.

Durum geçişleri: pending → running → completed | failed.
Sonuçlar yalnızca iş `completed` olduğunda tek seferde yazılır; `failed` işte hiçbir
sonuç tutulmaz. Böylece yarım kalan analiz tamamlanmış gibi sunulamaz (NFR-015).
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class AnalysisStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class AnalysisJob:
    analysis_id: str
    status: AnalysisStatus
    subscriber_count: int
    message: str
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    analyzed_count: int = 0
    failed_count: int = 0
    summary: dict[str, Any] | None = None
    results: list[dict[str, Any]] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InMemoryAnalysisJobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, AnalysisJob] = {}
        self._lock = threading.Lock()

    def create(self, subscriber_count: int) -> AnalysisJob:
        job = AnalysisJob(
            analysis_id=uuid.uuid4().hex,
            status=AnalysisStatus.PENDING,
            subscriber_count=subscriber_count,
            message="Analiz sırada; kısa süre içinde başlayacak.",
            created_at=_now(),
        )
        with self._lock:
            self._jobs[job.analysis_id] = job
        return job

    def get(self, analysis_id: str) -> AnalysisJob | None:
        with self._lock:
            return self._jobs.get(analysis_id)

    def _update(self, analysis_id: str, **changes: Any) -> AnalysisJob:
        with self._lock:
            job = replace(self._jobs[analysis_id], **changes)
            self._jobs[analysis_id] = job
            return job

    def mark_running(self, analysis_id: str) -> AnalysisJob:
        job = self.get(analysis_id)
        count = job.subscriber_count if job else 0
        return self._update(
            analysis_id,
            status=AnalysisStatus.RUNNING,
            started_at=_now(),
            message=f"Analiz devam ediyor: {count} abone işleniyor.",
        )

    def mark_completed(
        self,
        analysis_id: str,
        *,
        summary: dict[str, Any],
        results: list[dict[str, Any]],
        analyzed_count: int,
        failed_count: int,
    ) -> AnalysisJob:
        message = f"Analiz tamamlandı: {analyzed_count} abone analiz edildi."
        if failed_count:
            message += f" {failed_count} abone için risk tahmini yapılamadı."
        return self._update(
            analysis_id,
            status=AnalysisStatus.COMPLETED,
            finished_at=_now(),
            summary=summary,
            results=list(results),
            analyzed_count=analyzed_count,
            failed_count=failed_count,
            message=message,
        )

    def mark_failed(self, analysis_id: str, reason: str) -> AnalysisJob:
        return self._update(
            analysis_id,
            status=AnalysisStatus.FAILED,
            finished_at=_now(),
            summary=None,
            results=[],
            analyzed_count=0,
            failed_count=0,
            message=f"Analiz tamamlanamadı; hiçbir analiz sonucu kaydedilmedi. Neden: {reason}",
        )

    def count(self) -> int:
        with self._lock:
            return len(self._jobs)

    def clear(self) -> None:
        with self._lock:
            self._jobs.clear()
