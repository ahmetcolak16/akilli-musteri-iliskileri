"""Analiz işlerinin durum kaydı (bellek içi).

En az bir kayıt yazan her yükleme bir analiz işi açar. İşin durumu
`GET /api/analyses/{analysis_id}` ile sorgulanır. PostgreSQL karşılığı Talha'nın
`analysis_runs` tablosudur; alan adları ve durumlar onunla aynıdır.

Durum geçişleri: pending → running → completed | completed_with_errors | failed.
Sonuçlar yalnızca iş tamamlandığında tek seferde yazılır; `failed` işte hiçbir sonuç
tutulmaz. Böylece yarım kalan analiz tamamlanmış gibi sunulamaz (NFR-015).
"""

from __future__ import annotations

import itertools
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.services.csv_import import SubscriberRecord

DEFAULT_BUDGET_TRY = Decimal("2500.00")
DEFAULT_SUPPORT_SLOTS = 15


@dataclass(frozen=True)
class SavedRecord:
    record_id: int
    """`subscribers.id`; aynı abonenin her tarihi ayrı kayıttır."""
    record: SubscriberRecord


def component_error_message(error_count: int) -> str | None:
    """`error_count`: en az bir analiz bileşeni başarısız olan abone kaydı sayısı."""
    if not error_count:
        return None
    return f"{error_count} abonenin analizinde bazı bileşenler sonuç üretemedi."


def failure_message(reason: str) -> str:
    return f"Analiz tamamlanamadı; hiçbir analiz sonucu kaydedilmedi. Neden: {reason}"


class AnalysisStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"


@dataclass(frozen=True)
class Resources:
    """Analizin bütçe ve destek kapasitesi. Kalan = başlangıç - ayrılan - tüketilen."""

    initial_budget_try: Decimal = DEFAULT_BUDGET_TRY
    initial_support_slots: int = DEFAULT_SUPPORT_SLOTS
    reserved_budget_try: Decimal = Decimal("0.00")
    reserved_support_slots: int = 0
    consumed_budget_try: Decimal = Decimal("0.00")
    consumed_support_slots: int = 0

    @property
    def remaining_budget_try(self) -> Decimal:
        return self.initial_budget_try - self.reserved_budget_try - self.consumed_budget_try

    @property
    def remaining_support_slots(self) -> int:
        return self.initial_support_slots - self.reserved_support_slots - self.consumed_support_slots


@dataclass(frozen=True)
class AnalysisJob:
    analysis_id: str
    status: AnalysisStatus
    subscriber_count: int
    """Analize gönderilen kayıt sayısı (yanıtta yer almaz)."""
    started_at: datetime
    """İşin oluşturulma anı; `analysis_runs.started_at` varsayılanıyla aynı."""
    completed_at: datetime | None = None
    analyzed_subscriber_count: int = 0
    error_message: str | None = None
    resources: Resources = Resources()
    summary: dict[str, Any] | None = None
    results: list[dict[str, Any]] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InMemoryAnalysisJobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, AnalysisJob] = {}
        self._scopes: dict[str, list[SavedRecord]] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def create(self, scope: Sequence[SavedRecord]) -> AnalysisJob:
        with self._lock:
            job = AnalysisJob(
                analysis_id=str(next(self._ids)),
                status=AnalysisStatus.PENDING,
                subscriber_count=len(scope),
                started_at=_now(),
            )
            self._jobs[job.analysis_id] = job
            self._scopes[job.analysis_id] = list(scope)
            return job

    def load_scope(self, analysis_id: str) -> list[SavedRecord]:
        with self._lock:
            return list(self._scopes[analysis_id])

    def get(self, analysis_id: str) -> AnalysisJob | None:
        with self._lock:
            return self._jobs.get(analysis_id)

    def get_latest(self) -> AnalysisJob | None:
        with self._lock:
            if not self._jobs:
                return None

            latest_id = max(self._jobs, key=int)
            return self._jobs[latest_id]

    def _update(self, analysis_id: str, **changes: Any) -> AnalysisJob:
        with self._lock:
            job = replace(self._jobs[analysis_id], **changes)
            self._jobs[analysis_id] = job
            return job

    def mark_running(self, analysis_id: str) -> AnalysisJob:
        return self._update(analysis_id, status=AnalysisStatus.RUNNING)

    def mark_completed(
        self,
        analysis_id: str,
        *,
        scope: Sequence[SavedRecord],
        results: Sequence[dict[str, Any]],
        summary: dict[str, Any],
        error_count: int,
        elapsed_ms: int,
    ) -> AnalysisJob:
        return self._update(
            analysis_id,
            status=(
                AnalysisStatus.COMPLETED_WITH_ERRORS if error_count else AnalysisStatus.COMPLETED
            ),
            completed_at=_now(),
            summary=summary,
            results=list(results),
            analyzed_subscriber_count=len(results),
            error_message=component_error_message(error_count),
        )

    def mark_failed(self, analysis_id: str, reason: str) -> AnalysisJob:
        return self._update(
            analysis_id,
            status=AnalysisStatus.FAILED,
            completed_at=_now(),
            summary=None,
            results=[],
            analyzed_subscriber_count=0,
            error_message=failure_message(reason),
        )

    def fail_interrupted_runs(self) -> int:
        return 0  # bellekteki analizler sunucuyla birlikte silinir

    def close(self) -> None:
        pass

    def count(self) -> int:
        with self._lock:
            return len(self._jobs)
