"""Bellek içi abone deposu (Görev Planı §4 adım 4'teki "test bileşeni").

PostgreSQL olmadan dosya okuma, doğrulama ve JSON yanıtının denenmesini sağlar.
Veritabanındaki (subscriber_id, snapshot_date) benzersizlik kısıtını taklit eder.
Sunucu yeniden başlatıldığında kayıtlar silinir.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date
from typing import Sequence

from app.repositories.analysis_jobs import InMemoryAnalysisJobStore
from app.repositories.base import ImportSaveResult, NewRun, SavedRecord
from app.services.csv_import import SubscriberRecord


@dataclass(frozen=True)
class SaveResult:
    saved: list[SubscriberRecord] = field(default_factory=list)
    conflicts: list[SubscriberRecord] = field(default_factory=list)


class InMemorySubscriberRepository:
    results = None  # abone listesi ve detayı yalnız PostgreSQL ile çalışır
    users = None  # hesaplar yalnız PostgreSQL'dedir
    decisions = None  # kararlar yalnız PostgreSQL'dedir

    def __init__(self) -> None:
        self.analyses = InMemoryAnalysisJobStore()
        self._records: dict[tuple[str, date], SubscriberRecord] = {}
        self._record_ids: dict[tuple[str, date], int] = {}
        self._lock = threading.Lock()

    def save_import(self, records: Sequence[SubscriberRecord], run: NewRun) -> ImportSaveResult:
        # Ortak paketteki entegrasyon betiği `save_many` yöntemini genişletir; yükleme
        # bu yüzden onun üzerinden geçer.
        result = self.save_many(records)
        saved = [SavedRecord(self._record_ids[r.key], r) for r in result.saved]
        return ImportSaveResult(
            saved=saved,
            conflicts=result.conflicts,
            analysis_id=self.analyses.create(saved).analysis_id if saved else None,
        )

    def save_many(self, records: Sequence[SubscriberRecord]) -> SaveResult:
        with self._lock:
            saved: list[SubscriberRecord] = []
            conflicts: list[SubscriberRecord] = []
            pending: dict[tuple[str, date], SubscriberRecord] = {}
            for record in records:
                if record.key in self._records or record.key in pending:
                    conflicts.append(record)
                else:
                    pending[record.key] = record
                    saved.append(record)
            # Tüm kontroller bittikten sonra tek seferde yazılır (ya hep ya hiç).
            for key in pending:
                self._record_ids[key] = len(self._record_ids) + 1
            self._records.update(pending)
            return SaveResult(saved=saved, conflicts=conflicts)

    def get(self, subscriber_id: str, snapshot_date: date) -> SubscriberRecord | None:
        with self._lock:
            return self._records.get((subscriber_id, snapshot_date))

    def count(self) -> int:
        with self._lock:
            return len(self._records)
