"""API testlerinin ortak fixture'ları: her test boş bir bellek deposuyla başlar."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_subscriber_repository
from app.main import app
from app.repositories.memory import InMemorySubscriberRepository


@pytest.fixture
def repo() -> Iterator[InMemorySubscriberRepository]:
    repository = InMemorySubscriberRepository()
    app.dependency_overrides[get_subscriber_repository] = lambda: repository
    yield repository
    app.dependency_overrides.clear()


@pytest.fixture
def client(repo: InMemorySubscriberRepository) -> TestClient:
    return TestClient(app)
