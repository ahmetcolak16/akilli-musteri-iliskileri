from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_CORS_ORIGINS, Settings, load_env_file, read_settings
from app.main import create_app

ENV_KEYS = ("APP_HOST", "APP_PORT", "CORS_ORIGINS", "DATABASE_URL")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


def test_defaults_bind_to_localhost_only(clean_env: pytest.MonkeyPatch) -> None:
    settings = read_settings()
    assert settings.app_host == "127.0.0.1"
    assert settings.app_port == 8000
    assert settings.cors_origins == DEFAULT_CORS_ORIGINS
    assert settings.database_url is None


def test_settings_read_from_environment(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("APP_PORT", "9001")
    clean_env.setenv("CORS_ORIGINS", "http://localhost:3000, http://localhost:4000")
    settings = read_settings()
    assert settings.app_port == 9001
    assert settings.cors_origins == ("http://localhost:3000", "http://localhost:4000")


def test_env_file_does_not_override_existing_variables(
    clean_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("# yorum\nAPP_PORT=7000\nAPP_HOST='127.0.0.1'\n", encoding="utf-8")
    clean_env.setenv("APP_PORT", "8500")
    load_env_file(env_file)
    settings = read_settings()
    assert settings.app_port == 8500
    assert settings.app_host == "127.0.0.1"


def _client() -> TestClient:
    settings = Settings(
        app_host="127.0.0.1",
        app_port=8000,
        cors_origins=DEFAULT_CORS_ORIGINS,
        database_url=None,
    )
    return TestClient(create_app(settings))


def test_cors_allows_vite_dev_server() -> None:
    response = _client().options(
        "/api/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
)
def test_cors_allows_vite_dev_and_preview_ports(origin: str) -> None:
    response = _client().options(
        "/api/imports",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def test_cors_rejects_unknown_origin() -> None:
    response = _client().get("/api/health", headers={"Origin": "http://evil.example"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
