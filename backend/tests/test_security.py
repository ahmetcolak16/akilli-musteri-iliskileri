"""Adım 15: parola özeti ve oturum kaydı (B6). Veritabanı gerektirmez."""

from __future__ import annotations

import pytest

from app.services.security import hash_password, verify_password
from app.services.sessions import SessionStore

FAST = 1000  # testlerde özet hızlı hesaplanır; doğrulama tur sayısını kayıttan okur


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_hash_has_the_shared_format_and_verifies() -> None:
    stored = hash_password("Çilek-123")
    name, iterations, salt, digest = stored.split("$")
    assert (name, iterations) == ("pbkdf2_sha256", "600000")
    assert len(salt) >= 16 and len(digest) == 64
    assert "ilek" not in stored
    assert verify_password("Çilek-123", stored)
    assert not verify_password("çilek-123", stored)


def test_same_password_gets_a_different_hash_every_time() -> None:
    assert hash_password("aynı", FAST) != hash_password("aynı", FAST)


@pytest.mark.parametrize(
    "stored",
    [
        "", "düz-metin", "md5$1$a$b", "pbkdf2_sha256$x$tuz$aa", "pbkdf2_sha256$0$tuz$aa",
        "pbkdf2_sha256$1000$tuz$zz", "pbkdf2_sha256$1000$tuz$", "pbkdf2_sha256$1000$tuz",
        "pbkdf2_sha256$99999999999999999999$tuz$aa",
    ],
)
def test_broken_stored_hash_never_matches(stored: str) -> None:
    assert not verify_password("", stored)
    assert not verify_password("parola", stored)


def test_unpaired_surrogate_in_password_is_just_a_wrong_password() -> None:
    assert not verify_password("\ud800", hash_password("parola", FAST))


def test_tokens_are_long_random_and_not_kept_in_plain_text() -> None:
    store = SessionStore()
    tokens = {store.create(1, "özet") for _ in range(50)}
    assert len(tokens) == 50 and min(map(len, tokens)) >= 43
    assert not any(token in repr(vars(store)) for token in tokens)


def test_session_expires_after_idle_time_and_use_extends_it() -> None:
    clock = Clock()
    store = SessionStore(clock)
    token = store.create(7, "özet")
    clock.now += 1799
    assert store.renew(token, 1800)
    clock.now += 1799
    assert store.renew(token, 1800)  # kullanım süreyi uzattı
    clock.now += 1800
    assert not store.renew(token, 1800)
    assert store.get(token) is None


def test_shorter_timeout_applies_to_open_sessions() -> None:
    clock = Clock()
    store = SessionStore(clock)
    token = store.create(7, "özet")
    clock.now += 600
    assert not store.renew(token, 300)


def test_removed_and_unknown_sessions_are_invalid() -> None:
    store = SessionStore()
    token = store.create(7, "özet")
    store.remove(token)
    store.remove("yok")
    assert store.get(token) is None and not store.renew(token, 60) and store.get("yok") is None


def test_forgotten_sessions_do_not_pile_up() -> None:
    clock = Clock()
    store = SessionStore(clock)
    for _ in range(10):
        store.create(1, "özet")
    clock.now += 121 * 60  # ayarın izin verdiği en uzun süre 120 dakika
    store.create(1, "özet")
    assert len(store) == 1
