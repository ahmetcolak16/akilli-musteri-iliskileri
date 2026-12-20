"""Abone kayıtları için depolama arayüzü.

Uç noktalar yalnızca bu arayüzü bilir. Bugün bellek içi uygulama kullanılır; Talha'nın
PostgreSQL şeması geldiğinde `PostgresSubscriberRepository` aynı arayüzle eklenecektir.

Sözleşme:
- `save_many` ya hep ya hiç çalışır: depolama hatasında hiçbir kayıt yazılmaz ve
  `RepositoryError` fırlatılır. Hata başarılı yükleme olarak bildirilemez.
- (subscriber_id, snapshot_date) daha önce kayıtlıysa önceki kayıt korunur ve yeni satır
  `conflicts` listesinde döner (Görev Planı §2, yinelenen kayıt kuralı).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol, Sequence

from app.services.csv_import import SubscriberRecord


class RepositoryError(Exception):
    """Kayıtlar depolamaya yazılamadığında fırlatılır."""


@dataclass(frozen=True)
class SaveResult:
    saved: list[SubscriberRecord] = field(default_factory=list)
    conflicts: list[SubscriberRecord] = field(default_factory=list)


class SubscriberRepository(Protocol):
    def save_many(self, records: Sequence[SubscriberRecord]) -> SaveResult: ...

    def get(self, subscriber_id: str, snapshot_date: date) -> SubscriberRecord | None: ...

    def count(self) -> int: ...
