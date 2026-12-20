"""Uygulama ayarları.

Ayarlar ortam değişkenlerinden okunur. `backend/.env` dosyası varsa önce o yüklenir;
ortamda zaten tanımlı bir değişkenin değeri .env ile ezilmez. Gerçek .env dosyası
Git'e girmez (NFR-022); örnek değerler `backend/.env.example` dosyasındadır.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = BACKEND_DIR / ".env"

# 5173: Vite geliştirme sunucusu (npm run dev), 4173: Vite önizleme (npm run preview).
DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
)


def load_env_file(path: Path = DEFAULT_ENV_FILE) -> None:
    """Basit `ANAHTAR=değer` satırlarını ortam değişkenlerine yükler."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _split_csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    app_host: str
    app_port: int
    cors_origins: tuple[str, ...]
    database_url: str | None
    analyzer: str = "real"
    """`real`: Alp Eren'in modeli, `fake`: model gerektirmeyen örnek sonuçlar."""


def _read_analyzer() -> str:
    value = os.environ.get("ANALYZER", "").strip().lower() or "real"
    if value not in ("real", "fake"):
        raise ValueError(f"ANALYZER yalnız 'real' ya da 'fake' olabilir (verilen: {value!r}).")
    return value


def read_settings() -> Settings:
    """Ortam değişkenlerinden ayarları okur (önbelleksiz, testlerde doğrudan kullanılır)."""
    raw_origins = os.environ.get("CORS_ORIGINS", "")
    return Settings(
        app_host=os.environ.get("APP_HOST", "127.0.0.1"),
        app_port=int(os.environ.get("APP_PORT", "8000")),
        cors_origins=_split_csv(raw_origins) if raw_origins.strip() else DEFAULT_CORS_ORIGINS,
        database_url=os.environ.get("DATABASE_URL") or None,
        analyzer=_read_analyzer(),
    )


@lru_cache
def get_settings() -> Settings:
    load_env_file()
    return read_settings()
