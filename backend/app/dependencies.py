"""FastAPI bağımlılıkları.

Uç noktalar depoyu `Depends(get_subscriber_repository)` ile alır. Testlerde
`app.dependency_overrides` ile, Faz C'de ise PostgreSQL deposuyla değiştirilir.
"""

from __future__ import annotations

from functools import lru_cache

from app.repositories.base import SubscriberRepository
from app.repositories.memory import InMemorySubscriberRepository


@lru_cache
def _memory_repository() -> InMemorySubscriberRepository:
    return InMemorySubscriberRepository()


def get_subscriber_repository() -> SubscriberRepository:
    return _memory_repository()
