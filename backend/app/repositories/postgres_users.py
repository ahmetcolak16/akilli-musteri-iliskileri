"""Kullanıcı hesapları ve yöneticinin değiştirebildiği sistem ayarları (B6)."""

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
_SETTINGS = "session_timeout_minutes, notifications_enabled"
_MAX_OFFSET = 2**63 - 1  # PostgreSQL OFFSET sınırı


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

    def list_users(self, page: int, page_size: int) -> tuple[list[UserAccount], int]:
        with self._cursor("kullanıcılar okunamadı") as cursor:
            total = cursor.execute("SELECT count(*) AS n FROM user_accounts").fetchone()["n"]
            rows = cursor.execute(
                f"SELECT {_COLUMNS} FROM user_accounts ORDER BY id LIMIT %s OFFSET %s",
                (page_size, min((page - 1) * page_size, _MAX_OFFSET)),
            ).fetchall()
        return [UserAccount(**row) for row in rows], total

    def set_status(self, user_id: str, status: str) -> UserAccount | None:
        with self._cursor("hesap durumu kaydedilemedi") as cursor:
            row = cursor.execute(
                "UPDATE user_accounts SET status = %s, updated_at = clock_timestamp()"
                f" WHERE id = %s::numeric AND NOT is_protected RETURNING {_COLUMNS}",
                (status, user_id),
            ).fetchone()
            if row is None:  # hesap korumalı ya da yok
                row = cursor.execute(
                    f"SELECT {_COLUMNS} FROM user_accounts WHERE id = %s::numeric", (user_id,)
                ).fetchone()
        return UserAccount(**row) if row else None

    def read_settings(self) -> dict[str, Any]:
        with self._cursor("ayarlar okunamadı") as cursor:
            return cursor.execute(f"SELECT {_SETTINGS} FROM system_settings").fetchone()

    def save_settings(
        self, session_timeout_minutes: int, notifications_enabled: bool, user_id: int
    ) -> dict[str, Any]:
        with self._cursor("ayarlar kaydedilemedi") as cursor:
            return cursor.execute(
                "UPDATE system_settings SET session_timeout_minutes = %s, notifications_enabled = %s,"
                f" updated_by_user_id = %s, updated_at = clock_timestamp() RETURNING {_SETTINGS}",
                (session_timeout_minutes, notifications_enabled, user_id),
            ).fetchone()
