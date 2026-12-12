"""Bellek içi abone deposu (Görev Planı §4 adım 4'teki "test bileşeni").

PostgreSQL kurulmadan dosya okuma, doğrulama ve JSON yanıtının denenmesini sağlar.
Veritabanındaki (subscriber_id, snapshot_date) benzersizlik kısıtını taklit eder.
Sunucu yeniden başlatıldığında kayıtlar silinir.
"""

from __future__ import annotations

import threading
from datetime import date
from typing import Sequence

from app.repositories.base import SaveResult
from app.services.csv_import import SubscriberRecord


class InMemorySubscriberRepository:
    def __init__(self) -> None:
        self._records: dict[tuple[str, date], SubscriberRecord] = {}
        self._lock = threading.Lock()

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
            self._records.update(pending)
            return SaveResult(saved=saved, conflicts=conflicts)

    def get(self, subscriber_id: str, snapshot_date: date) -> SubscriberRecord | None:
        with self._lock:
            return self._records.get((subscriber_id, snapshot_date))

    def count(self) -> int:
        with self._lock:
            return len(self._records)

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
