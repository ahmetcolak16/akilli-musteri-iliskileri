"""API testlerinin ortak fixture'ları: her test boş bir depo ve boş bir analiz kaydıyla başlar."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_analysis_job_store, get_subscriber_repository
from app.main import app
from app.repositories.analysis_jobs import InMemoryAnalysisJobStore
from app.repositories.memory import InMemorySubscriberRepository


@pytest.fixture
def repo() -> Iterator[InMemorySubscriberRepository]:
    repository = InMemorySubscriberRepository()
    app.dependency_overrides[get_subscriber_repository] = lambda: repository
    yield repository
    app.dependency_overrides.clear()


@pytest.fixture
def jobs() -> Iterator[InMemoryAnalysisJobStore]:
    store = InMemoryAnalysisJobStore()
    app.dependency_overrides[get_analysis_job_store] = lambda: store
    yield store
    app.dependency_overrides.clear()


@pytest.fixture
def client(repo: InMemorySubscriberRepository, jobs: InMemoryAnalysisJobStore) -> TestClient:
    # TestClient arka plan görevlerini yanıtı döndürmeden önce çalıştırır;
    # bu yüzden testte POST'tan hemen sonra analiz sonucu sorgulanabilir.
    return TestClient(app)
