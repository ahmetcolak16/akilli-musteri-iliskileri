"""PostgreSQL bağlantı havuzu.

Parola `DATABASE_URL` içinde yazmıyorsa libpq onu `pgpass.conf` dosyasından okur.
`PGPASSWORD` ortam değişkeni bilerek yok sayılır: başka bir projeden kalan değer
`pgpass.conf` dosyasının önüne geçip bağlantıyı bozuyordu. Boş `password` değeri
değişkeni devre dışı bırakır ama `pgpass.conf` okumasını engellemez.
"""

from __future__ import annotations

from functools import lru_cache

from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg_pool import ConnectionPool

POOL_TIMEOUT_SECONDS = 5
"""Boş bağlantı için en uzun bekleme; veritabanı kapalıysa istek bu sürenin sonunda 503 alır."""


def create_pool(database_url: str, *, timeout: float = POOL_TIMEOUT_SECONDS) -> ConnectionPool:
    """Havuzu açar. Veritabanı kapalıysa hata vermez; ilk kullanımda `psycopg.Error` oluşur."""
    password = conninfo_to_dict(database_url).get("password") or ""
    conninfo = make_conninfo(
        database_url,
        password=password,
        client_encoding="utf8",
        options="-c timezone=UTC",  # API saatleri her bilgisayarda UTC döner
        connect_timeout=5,
    )
    return ConnectionPool(
        conninfo,
        min_size=1,
        max_size=5,
        timeout=timeout,
        check=ConnectionPool.check_connection,  # sunucu yeniden başladıysa ölü bağlantı elenir
        open=True,
    )


@lru_cache
def get_pool(database_url: str) -> ConnectionPool:
    return create_pool(database_url)


def describe(database_url: str) -> str:
    """Günlük için parolasız bağlantı özeti."""
    info = conninfo_to_dict(database_url)
    return f"{info.get('dbname')} ({info.get('host')}:{info.get('port', 5432)})"
