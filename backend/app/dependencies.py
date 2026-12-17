"""FastAPI bağımlılıkları.

Uç noktalar depoyu, analiz iş kaydını ve analizörü `Depends(...)` ile alır. Testlerde
`app.dependency_overrides` ile değiştirilir. Faz C'de depolar PostgreSQL'e, Faz D'de
`FakeAnalyzer` Alp Eren'in `SubscriberAnalyzer` sınıfına geçer.
"""

from __future__ import annotations

from functools import lru_cache

from app.repositories.analysis_jobs import InMemoryAnalysisJobStore
from app.repositories.base import SubscriberRepository
from app.repositories.memory import InMemorySubscriberRepository
from app.services.analyzer import Analyzer, FakeAnalyzer


@lru_cache
def _memory_repository() -> InMemorySubscriberRepository:
    return InMemorySubscriberRepository()


@lru_cache
def _analysis_job_store() -> InMemoryAnalysisJobStore:
    return InMemoryAnalysisJobStore()


@lru_cache
def _analyzer() -> Analyzer:
    # Model uygulama ömrü boyunca bir kez oluşturulur (Adım 17'de gerçek model buraya gelir).
    return FakeAnalyzer()


def get_subscriber_repository() -> SubscriberRepository:
    return _memory_repository()


def get_analysis_job_store() -> InMemoryAnalysisJobStore:
    return _analysis_job_store()


def get_analyzer() -> Analyzer:
    return _analyzer()
