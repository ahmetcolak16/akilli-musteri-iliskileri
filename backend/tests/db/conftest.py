"""Gerçek PostgreSQL testlerinin ortak fixture'ları.

Testler `TEST_DATABASE_URL` ile verilen ve adı `_test` ile biten veritabanında çalışır.
Uygulama rolünün analiz tablolarında silme yetkisi yoktur; bu yüzden testler kayıt silmez,
her test kendine özgü abone kimlikleri kullanır ve yalnız kendi kayıtlarını sayar.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool

from app.config import load_env_file
from app.db import create_pool
from app.dependencies import current_user, get_subscriber_repository
from app.main import app
from app.repositories.postgres_imports import PostgresSubscriberRepository


def require_test_database(url: str) -> str:
    name = str(conninfo_to_dict(url).get("dbname") or "")
    if not name.endswith("_test"):
        raise RuntimeError(f"Testler yalnız adı _test ile biten veritabanında çalışır (verilen: {name!r}).")
    return url


@pytest.fixture(scope="session")
def db_url() -> str:
    load_env_file()
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL tanımlı değil; PostgreSQL testleri atlandı.")
    return require_test_database(url)


@pytest.fixture(scope="session")
def pool(db_url: str) -> Iterator[ConnectionPool]:
    with create_pool(db_url) as opened:
        yield opened


@pytest.fixture
def pg_repo(pool: ConnectionPool) -> PostgresSubscriberRepository:
    return PostgresSubscriberRepository(pool)


@pytest.fixture
def pg_client(pg_repo: PostgresSubscriberRepository) -> Iterator[TestClient]:
    app.dependency_overrides[get_subscriber_repository] = lambda: pg_repo
    app.dependency_overrides[current_user] = lambda: pg_repo.users.find("yetkili")
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def uid() -> str:
    """Bu teste özgü abone kimliği ön eki."""
    return f"T{uuid.uuid4().hex[:10]}-"


@pytest.fixture
def scalar(pool: ConnectionPool) -> Callable[..., object]:
    def run(sql: str, *params: object) -> object:
        with pool.connection() as conn:
            return conn.execute(sql, params).fetchone()[0]

    return run
