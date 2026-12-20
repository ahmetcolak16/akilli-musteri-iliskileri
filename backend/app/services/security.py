"""Parola özeti: `pbkdf2_sha256$tur$tuz$özet` (Talha'nın `user_accounts` biçimi).

Parola hiçbir yerde düz metin saklanmaz, günlüğe ve yanıtlara yazılmaz (NFR-022).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 600_000


def _digest(password: str, salt: str, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), iterations)


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_hex(16)
    return f"{ALGORITHM}${iterations}${salt}${_digest(password, salt, iterations).hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Bozuk ya da tanınmayan kayıt hiçbir parolayla eşleşmez."""
    try:
        algorithm, iterations, salt, expected = stored.split("$")
        if algorithm != ALGORITHM:
            return False
        return hmac.compare_digest(_digest(password, salt, int(iterations)), bytes.fromhex(expected))
    except (ValueError, OverflowError):
        return False


# Olmayan kullanıcıda da aynı hesap yapılır; yanıt süresi hesabın varlığını ele vermez.
_UNKNOWN_USER_HASH = hash_password(secrets.token_hex(16))


def waste_password_check(password: str) -> None:
    verify_password(password, _UNKNOWN_USER_HASH)
