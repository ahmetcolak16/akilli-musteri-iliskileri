"""FastAPI bağımlılıkları.

Uç noktalar depoyu ve analizörü `Depends(...)` ile alır; testlerde
`app.dependency_overrides` ile değiştirilir. Analiz durumu her zaman yüklemenin yazıldığı
depodan okunur. `FakeAnalyzer` ileride Alp Eren'in `SubscriberAnalyzer` sınıfına geçer.
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends

from app.config import get_settings
from app.db import get_pool
from app.repositories.base import AnalysisStore, SubscriberRepository
from app.repositories.memory import InMemorySubscriberRepository
from app.repositories.postgres_imports import PostgresSubscriberRepository
from app.services.analyzer import Analyzer, FakeAnalyzer


@lru_cache
def _repository() -> SubscriberRepository:
    database_url = get_settings().database_url
    if database_url:
        return PostgresSubscriberRepository(get_pool(database_url))
    return InMemorySubscriberRepository()


@lru_cache
def _analyzer() -> Analyzer:
    # Model uygulama ömrü boyunca bir kez oluşturulur (gerçek model de buraya gelir).
    return FakeAnalyzer()


def get_subscriber_repository() -> SubscriberRepository:
    return _repository()


def get_analysis_job_store(
    repository: SubscriberRepository = Depends(get_subscriber_repository),
) -> AnalysisStore:
    return repository.analyses


def get_analyzer() -> Analyzer:
    return _analyzer()
