"""Adım 16: kullanıcı listesi, hesap durumu ve sistem ayarları (B6)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from tests.contract_schema import assert_contract
from tests.db.test_postgres_analyses import Rows, rows  # noqa: F401
from tests.db.test_session_and_review import (  # noqa: F401
    ADMIN,
    OFFICER,
    NewClient,
    NewUser,
    clock,
    code,
    login,
    new_client,
    new_user,
    whoami,
)
from tests.test_security import Clock

STATUS_PATH = "/api/users/{user_id}/status"
SETTINGS = {"session_timeout_minutes": 30, "notifications_enabled": True}
# Bu API'nin değiştirebildiği sütunlar; tablodaki geri kalan her şey aynı kalmalıdır.
EDITABLE = {*SETTINGS, "updated_by_user_id", "updated_at"}


@pytest.fixture(autouse=True)
def original_settings(pool: ConnectionPool) -> Iterator[None]:
    """Ayarlar tek satırdır; her test onu bulduğu gibi bırakır."""
    columns = ", ".join(sorted(EDITABLE))
    with pool.connection() as conn:
        before = conn.execute(f"SELECT {columns} FROM system_settings").fetchone()
        conn.execute("UPDATE system_settings SET session_timeout_minutes = 30, notifications_enabled = true")
    yield
    with pool.connection() as conn:
        conn.execute(f"UPDATE system_settings SET ({columns}) = (%s, %s, %s, %s)", before)


@pytest.fixture
def admin(new_client: NewClient, new_user: NewUser) -> TestClient:  # noqa: F811
    client = new_client()
    login(client, new_user("yonetici", role=ADMIN))
    return client


@pytest.fixture
def user_id(scalar: Callable[..., Any]) -> Callable[[str], str]:
    return lambda name: str(scalar("SELECT id FROM user_accounts WHERE username = %s", name))


def get_users(client: TestClient, **params: Any) -> httpx.Response:
    response = client.get("/api/users", params=params)
    assert_contract(response, "get", "/api/users")
    return response


def set_status(client: TestClient, user: str, body: Any) -> httpx.Response:
    response = client.patch(f"/api/users/{user}/status", json=body)
    assert_contract(response, "patch", STATUS_PATH)
    return response


def get_settings(client: TestClient) -> httpx.Response:
    response = client.get("/api/settings")
    assert_contract(response, "get", "/api/settings")
    return response


def put_settings(client: TestClient, body: Any) -> httpx.Response:
    response = client.put("/api/settings", json=body)
    assert_contract(response, "put", "/api/settings")
    return response


# --- Yetki --------------------------------------------------------------------


def test_officer_is_forbidden_and_changes_nothing(
    new_client: NewClient, new_user: NewUser, user_id: Any, rows: Rows  # noqa: F811
) -> None:
    client, other = new_client(), user_id(new_user("diger"))
    login(client, new_user())
    before = rows("SELECT * FROM system_settings")
    answers = [
        get_users(client),
        set_status(client, other, {"status": "inactive"}),
        get_settings(client),
        put_settings(client, {**SETTINGS, "session_timeout_minutes": 60}),
        # Geçersiz istek de 403 alır: yetkisiz kullanıcı alan kurallarını yoklayamaz.
        get_users(client, page=0),
        set_status(client, "abc", {}),
        put_settings(client, {}),
    ]
    assert {code(answer) for answer in answers} == {(403, "forbidden")}
    assert rows("SELECT * FROM system_settings") == before
    assert rows("SELECT status FROM user_accounts WHERE id = %s::bigint", other) == [{"status": "active"}]


def test_losing_the_admin_role_takes_effect_at_once(
    new_client: NewClient, new_user: NewUser, pool: ConnectionPool  # noqa: F811
) -> None:
    client, username = new_client(), new_user(role=ADMIN)
    login(client, username)
    assert get_settings(client).status_code == 200
    with pool.connection() as conn:
        conn.execute("UPDATE user_accounts SET role = %s WHERE username = %s", (OFFICER, username))
    assert code(get_settings(client)) == (403, "forbidden")


# --- Kullanıcı listesi --------------------------------------------------------


def test_pages_cover_every_account_once_without_password_hashes(
    admin: TestClient, new_user: NewUser, scalar: Any  # noqa: F811
) -> None:
    new_user("pasif", status="inactive")
    total = scalar("SELECT count(*) FROM user_accounts")
    seen: list[dict[str, Any]] = []
    page = 1
    while len(seen) < total:
        response = get_users(admin, page=page, page_size=100)
        body = response.json()
        assert "pbkdf2" not in response.text and "password" not in response.text
        assert (body["page"], body["page_size"], body["total"]) == (page, 100, total)
        assert body["items"], "sayfalar bitti ama bütün hesaplar gelmedi"
        seen += body["items"]
        page += 1
    ids = [int(item["user_id"]) for item in seen]
    assert len(ids) == total and ids == sorted(set(ids))
    protected = next(item for item in seen if item["username"] == "admin")
    assert (protected["role"], protected["status"], protected["is_protected"]) == (ADMIN, "active", True)


def test_default_page_and_pages_past_the_end(admin: TestClient) -> None:
    first = get_users(admin).json()
    assert (first["page"], first["page_size"]) == (1, 20)
    for page in (10**6, 10**30):
        body = get_users(admin, page=page).json()
        assert body["items"] == [] and body["total"] == first["total"]


@pytest.mark.parametrize("params", [{"page": 0}, {"page": "x"}, {"page_size": 0}, {"page_size": 101}])
def test_bad_page_is_422(admin: TestClient, params: dict[str, Any]) -> None:
    assert code(get_users(admin, **params)) == (422, "validation_error")


# --- Hesap durumu -------------------------------------------------------------


def test_deactivated_user_is_logged_out_and_can_return(
    admin: TestClient, new_client: NewClient, new_user: NewUser, user_id: Any  # noqa: F811
) -> None:
    client, username = new_client(), new_user()
    login(client, username)
    target = user_id(username)

    changed = set_status(admin, target, {"status": "inactive"})
    assert changed.status_code == 200
    assert (changed.json()["user_id"], changed.json()["status"]) == (target, "inactive")
    assert "pbkdf2" not in changed.text
    assert code(whoami(client)) == (401, "session_invalid")
    assert code(login(client, username)) == (403, "account_inactive")
    assert set_status(admin, target, {"status": "inactive"}).json() == changed.json()  # tekrar zararsız

    assert set_status(admin, target, {"status": "active"}).json()["status"] == "active"
    assert login(client, username).status_code == 200


def test_only_the_chosen_account_changes(
    admin: TestClient, new_user: NewUser, user_id: Any, rows: Rows  # noqa: F811
) -> None:
    target = user_id(new_user("hedef"))
    others = "SELECT * FROM user_accounts WHERE id <> %s::bigint ORDER BY id"
    fixed = (
        "SELECT username, display_name, role, password_hash, is_protected"
        " FROM user_accounts WHERE id = %s::bigint"
    )
    before = rows(others, target), rows(fixed, target)
    set_status(admin, target, {"status": "inactive"})
    assert (rows(others, target), rows(fixed, target)) == before


@pytest.mark.parametrize("status", ["inactive", "active"])
def test_protected_account_cannot_be_changed(
    admin: TestClient, user_id: Any, rows: Rows, status: str  # noqa: F811
) -> None:
    target = user_id("admin")
    before = rows("SELECT * FROM user_accounts WHERE id = %s::bigint", target)
    assert code(set_status(admin, target, {"status": status})) == (409, "protected_account")
    assert rows("SELECT * FROM user_accounts WHERE id = %s::bigint", target) == before


def test_unknown_and_malformed_account(admin: TestClient) -> None:
    for missing in ("999999999", "9" * 40):
        assert code(set_status(admin, missing, {"status": "active"})) == (404, "user_not_found")
    for malformed in ("abc", "0", "-1", "01"):
        assert code(set_status(admin, malformed, {"status": "active"})) == (422, "validation_error")


@pytest.mark.parametrize(
    "body",
    [{}, {"status": "pasif"}, {"status": None}, {"status": True}, [], {"status": "inactive", "role": ADMIN}],
)
def test_bad_status_is_422_and_account_stays(
    admin: TestClient, new_user: NewUser, user_id: Any, scalar: Any, body: Any  # noqa: F811
) -> None:
    username = new_user()
    assert code(set_status(admin, user_id(username), body)) == (422, "validation_error")
    assert scalar("SELECT status FROM user_accounts WHERE username = %s", username) == "active"


# --- Ayarlar ------------------------------------------------------------------


def test_saved_settings_are_read_back_and_touch_nothing_else(
    admin: TestClient, rows: Rows  # noqa: F811
) -> None:
    before = rows("SELECT * FROM system_settings")[0]
    new = {"session_timeout_minutes": 45, "notifications_enabled": False}
    saved = put_settings(admin, new)
    assert (saved.status_code, saved.json()) == (200, new)
    assert get_settings(admin).json() == new
    after = rows("SELECT * FROM system_settings")[0]
    assert str(after["updated_by_user_id"]) == whoami(admin).json()["user_id"]
    assert after["updated_at"] > before["updated_at"]
    changed = {column for column in before if before[column] != after[column]}
    assert changed <= EDITABLE  # bütçe modu ve kaynak sayaçları aynı


@pytest.mark.parametrize(("minutes", "status"), [(4, 422), (5, 200), (120, 200), (121, 422)])
def test_timeout_limits(admin: TestClient, minutes: int, status: int) -> None:
    response = put_settings(admin, {**SETTINGS, "session_timeout_minutes": minutes})
    assert response.status_code == status
    expected = minutes if status == 200 else 30
    assert get_settings(admin).json()["session_timeout_minutes"] == expected


@pytest.mark.parametrize(
    "body",
    [
        {**SETTINGS, "session_timeout_minutes": "45"},
        {**SETTINGS, "session_timeout_minutes": 45.5},
        {**SETTINGS, "session_timeout_minutes": True},
        {**SETTINGS, "session_timeout_minutes": None},
        {**SETTINGS, "session_timeout_minutes": 10**30},
        {"session_timeout_minutes": 45, "notifications_enabled": "false"},
        {"session_timeout_minutes": 45, "notifications_enabled": 0},
        {"session_timeout_minutes": 45},
        {"notifications_enabled": False},
        {"session_timeout_minutes": 45, "notifications_enabled": False, "budget_mode": "global_pool"},
        {},
        [],
    ],
)
def test_bad_settings_are_422_and_the_old_ones_stay(
    admin: TestClient, rows: Rows, body: Any  # noqa: F811
) -> None:
    before = rows("SELECT * FROM system_settings")
    assert code(put_settings(admin, body)) == (422, "validation_error")
    assert rows("SELECT * FROM system_settings") == before
    assert get_settings(admin).json() == SETTINGS


def test_new_timeout_applies_to_sessions_that_are_already_open(
    admin: TestClient, new_client: NewClient, new_user: NewUser, clock: Clock  # noqa: F811
) -> None:
    client = new_client()
    login(client, new_user())
    put_settings(admin, {**SETTINGS, "session_timeout_minutes": 120})
    clock.now += 119 * 60
    assert whoami(client).status_code == whoami(admin).status_code == 200
    put_settings(admin, {**SETTINGS, "session_timeout_minutes": 5})
    clock.now += 5 * 60
    assert code(whoami(client)) == (401, "session_invalid")
