"""Yerel veritabanındaki bir hesabın parolasını belirler.

Talha'nın demo hesaplarının (`admin`, `yetkili`) bilinen bir parolası yoktur; giriş yapabilmek
için her bilgisayarda bir kez çalıştırılır. `backend` klasöründe:

    .venv\\Scripts\\python scripts\\set_password.py yetkili

Parola ekranda görünmez, komut geçmişine ve Git'e girmez. Hesabın açık oturumları kapanır.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.db import create_pool, describe
from app.repositories.base import RepositoryError
from app.repositories.postgres_users import PostgresUserStore
from app.services.security import hash_password

MIN_LENGTH = 8


def main(argv: list[str], database_url: str | None, ask: Callable[[str], str] = getpass) -> int:
    if len(argv) != 1:
        print("Kullanım: python scripts/set_password.py <kullanıcı adı>")
        return 2
    if not database_url:
        print("DATABASE_URL tanımlı değil (backend/.env).")
        return 1
    username = argv[0]
    with create_pool(database_url) as pool:
        users = PostgresUserStore(pool)
        try:
            if users.find(username) is None:
                print(f"Kullanıcı bulunamadı: {username} ({describe(database_url)})")
                return 1
            password = ask(f"{username} için yeni parola: ")
            if len(password) < MIN_LENGTH:
                print(f"Parola en az {MIN_LENGTH} karakter olmalıdır. Değişiklik yapılmadı.")
                return 1
            if ask("Parola (tekrar): ") != password:
                print("Parolalar aynı değil. Değişiklik yapılmadı.")
                return 1
            users.set_password(username, hash_password(password))
        except RepositoryError as exc:
            print(exc)
            return 1
    print(f"{username} hesabının parolası değişti ({describe(database_url)}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], get_settings().database_url))
