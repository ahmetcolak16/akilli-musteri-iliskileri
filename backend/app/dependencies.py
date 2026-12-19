"""FastAPI bağımlılıkları.

Uç noktalar depoyu ve analizörü `Depends(...)` ile alır; testlerde
`app.dependency_overrides` ile değiştirilir. Analiz durumu her zaman yüklemenin yazıldığı
depodan okunur. Analizörü `ANALYZER` ayarı seçer (`real` ya da `fake`).
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import Depends

from app.api.errors import ApiError
from app.config import get_settings
from app.db import get_pool
from app.repositories.base import AnalysisStore, ResultStore, SubscriberRepository
from app.repositories.memory import InMemorySubscriberRepository
from app.repositories.postgres_imports import PostgresSubscriberRepository
from app.services.analyzer import Analyzer, FakeAnalyzer
from app.services.real_analyzer import load_real_analyzer


@lru_cache
def _repository() -> SubscriberRepository:
    database_url = get_settings().database_url
    if database_url:
        return PostgresSubscriberRepository(get_pool(database_url))
    return InMemorySubscriberRepository()


@lru_cache
def _analyzer() -> Analyzer:
    # Model uygulama ömrü boyunca bir kez yüklenir.
    return FakeAnalyzer() if get_settings().analyzer == "fake" else load_real_analyzer()


def get_subscriber_repository() -> SubscriberRepository:
    return _repository()


def get_analysis_job_store(
    repository: SubscriberRepository = Depends(get_subscriber_repository),
) -> AnalysisStore:
    return repository.analyses


def get_result_store(
    repository: SubscriberRepository = Depends(get_subscriber_repository),
) -> ResultStore:
    if repository.results is None:
        raise ApiError(
            500, "internal_error", "Abone sonuçları için PostgreSQL gerekir (DATABASE_URL tanımlı değil)."
        )
    return repository.results


def get_analyzer() -> Analyzer:
    return _analyzer()
