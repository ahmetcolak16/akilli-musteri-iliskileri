"""Kullanıcı hesapları: giriş, her istekteki hesap kontrolü ve parola değiştirme (B6)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.repositories.base import RepositoryError, UserAccount

logger = logging.getLogger(__name__)

_COLUMNS = "id AS user_id, username, display_name, role, status, is_protected, password_hash"


class PostgresUserStore:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    @contextmanager
    def _cursor(self, action: str) -> Iterator[psycopg.Cursor[dict[str, Any]]]:
        try:
            with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
                yield cursor
        except psycopg.Error as exc:
            logger.exception("Veritabanı hatası: %s", action)
            raise RepositoryError(f"Veritabanı hatası: {action}.") from exc

    def find(self, username: str) -> UserAccount | None:
        if "\x00" in username:  # PostgreSQL metni bu karakteri taşıyamaz; böyle bir hesap olamaz
            return None
        with self._cursor("kullanıcı okunamadı") as cursor:
            row = cursor.execute(
                f"SELECT {_COLUMNS} FROM user_accounts WHERE username = %s", (username,)
            ).fetchone()
        return UserAccount(**row) if row else None

    def load_for_session(self, user_id: int) -> tuple[UserAccount, int] | None:
        with self._cursor("oturumdaki kullanıcı okunamadı") as cursor:
            row = cursor.execute(
                f"SELECT {_COLUMNS}, (SELECT session_timeout_minutes FROM system_settings) AS timeout"
                " FROM user_accounts WHERE id = %s",
                (user_id,),
            ).fetchone()
        if row is None:
            return None
        timeout = row.pop("timeout")
        return UserAccount(**row), timeout

    def set_password(self, username: str, password_hash: str) -> bool:
        with self._cursor("parola kaydedilemedi") as cursor:
            cursor.execute(
                "UPDATE user_accounts SET password_hash = %s, updated_at = clock_timestamp()"
                " WHERE username = %s",
                (password_hash, username),
            )
            return cursor.rowcount == 1
