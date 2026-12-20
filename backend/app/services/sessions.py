"""Açık oturumlar, sunucu belleğinde (B6).

Talha'nın şemasında oturum tablosu yok; sunucu yeniden başlayınca herkes tekrar giriş yapar.
Çerezin kendisi değil SHA-256 özeti tutulur. Hesabın durumu burada saklanmaz, her istekte
veritabanından okunur.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

# `system_settings` en çok 120 dakikaya izin verir; daha uzun süre boş duran oturum atılır.
_LONGEST_TIMEOUT_SECONDS = 120 * 60


@dataclass(frozen=True)
class Session:
    user_id: int
    password_hash: str = field(repr=False)
    """Girişteki parola özeti; parola değişirse eski oturumlar geçersiz olur."""
    last_seen: float


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SessionStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._sessions)

    def create(self, user_id: int, password_hash: str) -> str:
        """Yeni oturum açar; tarayıcıya gidecek rastgele çerez değerini döndürür."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            self._sessions = {
                key: session
                for key, session in self._sessions.items()
                if now - session.last_seen < _LONGEST_TIMEOUT_SECONDS
            }
            self._sessions[_key(token)] = Session(user_id, password_hash, now)
        return token

    def get(self, token: str) -> Session | None:
        with self._lock:
            return self._sessions.get(_key(token))

    def renew(self, token: str, timeout_seconds: float) -> bool:
        """Süresi dolmadıysa uzatır; dolduysa oturumu siler ve False döndürür."""
        key = _key(token)
        with self._lock:
            session = self._sessions.get(key)
            now = self._clock()
            if session is None or now - session.last_seen >= timeout_seconds:
                self._sessions.pop(key, None)
                return False
            self._sessions[key] = Session(session.user_id, session.password_hash, now)
            return True

    def remove(self, token: str) -> None:
        with self._lock:
            self._sessions.pop(_key(token), None)
