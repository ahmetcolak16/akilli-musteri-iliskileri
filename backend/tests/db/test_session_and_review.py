"""Adım 15: giriş, oturum, yetki ve inceleme kaydı (B5, B6)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from app.dependencies import get_session_store, get_subscriber_repository
from app.main import app
from app.repositories.postgres_imports import PostgresSubscriberRepository
from app.services.security import hash_password
from app.services.sessions import SessionStore
from scripts import set_password
from tests.contract_schema import assert_contract
from tests.db.test_postgres_analyses import HIGH_RISK, LOW_RISK, Rows, prefixed, rows  # noqa: F401
from tests.db.test_postgres_results import MIXED_CSV
from tests.test_csv_import_service import build_csv, valid_line
from tests.test_imports_api import upload
from tests.test_security import FAST, Clock

PASSWORD = "Deneme-Çilek-1"
OFFICER, ADMIN = "Müşteri İlişkileri Yetkilisi", "Sistem Yöneticisi"
NewClient = Callable[[], TestClient]
NewUser = Callable[..., str]


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def new_client(pg_repo: PostgresSubscriberRepository, clock: Clock) -> Iterator[NewClient]:
    """Her çağrı ayrı bir tarayıcı gibidir; çerezleri karışmaz."""
    sessions = SessionStore(clock)
    app.dependency_overrides[get_subscriber_repository] = lambda: pg_repo
    app.dependency_overrides[get_session_store] = lambda: sessions
    # `Secure` çerez yalnız https adresine geri gönderilir.
    yield lambda: TestClient(app, base_url="https://testserver")
    app.dependency_overrides.clear()


@pytest.fixture
def new_user(pool: ConnectionPool, uid: str) -> NewUser:
    def create(name: str = "kisi", *, role: str = OFFICER, status: str = "active") -> str:
        username = f"{uid}{name}"
        with pool.connection() as conn:
            conn.execute(
                "INSERT INTO user_accounts (username, display_name, role, password_hash, status)"
                " VALUES (%s, %s, %s, %s, %s)",
                (username, f"Deneme {name}", role, hash_password(PASSWORD, FAST), status),
            )
        return username

    return create


def login(client: TestClient, username: str, password: str = PASSWORD) -> httpx.Response:
    response = client.post("/api/session", json={"username": username, "password": password})
    assert_contract(response, "post", "/api/session")
    return response


def whoami(client: TestClient) -> httpx.Response:
    response = client.get("/api/session")
    assert_contract(response, "get", "/api/session")
    return response


def review(client: TestClient, result_id: str) -> httpx.Response:
    response = client.put(f"/api/results/{result_id}/review")
    assert_contract(response, "put", "/api/results/{analysis_result_id}/review")
    return response


def code(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


# --- Giriş ve çıkış -----------------------------------------------------------


def test_login_returns_the_user_and_a_protected_cookie(new_client: NewClient, new_user: NewUser) -> None:
    client, username = new_client(), new_user()
    response = login(client, username)
    assert response.status_code == 200
    body = response.json()
    assert (body["username"], body["role"], body["status"], body["is_protected"]) == (
        username, OFFICER, "active", False,
    )
    assert "pbkdf2" not in response.text
    cookie = response.headers["set-cookie"]
    name, _, rest = cookie.partition("=")
    attributes = {part.strip().lower() for part in rest.split(";")[1:]}
    assert name == "session" and {"httponly", "secure", "samesite=lax", "path=/"} <= attributes
    assert whoami(client).json() == body


def test_wrong_password_and_unknown_user_look_the_same(new_client: NewClient, new_user: NewUser) -> None:
    client, username = new_client(), new_user()
    wrong = login(client, username, "yanlış")
    unknown = login(client, username + "-yok", "yanlış")
    assert code(wrong) == (401, "invalid_credentials")
    assert wrong.json() == unknown.json()
    assert "set-cookie" not in wrong.headers


def test_username_with_nul_is_an_unknown_user(new_client: NewClient) -> None:
    assert code(login(new_client(), "a\x00b")) == (401, "invalid_credentials")


def test_inactive_account_is_told_only_with_the_right_password(
    new_client: NewClient, new_user: NewUser
) -> None:
    client, username = new_client(), new_user(status="inactive")
    assert code(login(client, username)) == (403, "account_inactive")
    assert code(login(client, username, "yanlış")) == (401, "invalid_credentials")
    assert code(whoami(client)) == (401, "session_invalid")


@pytest.mark.parametrize(
    "body",
    [{}, {"username": "a"}, {"username": "", "password": "x"}, {"username": "a", "password": ""},
     {"username": "a", "password": "b", "role": ADMIN}, {"username": 1, "password": "b"}, []],
)
def test_malformed_login_is_422(new_client: NewClient, body: Any) -> None:
    response = new_client().post("/api/session", json=body)
    assert_contract(response, "post", "/api/session")
    assert code(response) == (422, "validation_error")


def test_logout_ends_the_session_even_if_the_cookie_is_kept(
    new_client: NewClient, new_user: NewUser
) -> None:
    client = new_client()
    login(client, new_user())
    old_cookie = client.cookies["session"]
    response = client.delete("/api/session")
    assert_contract(response, "delete", "/api/session")
    assert response.status_code == 200
    assert "session" not in client.cookies
    client.cookies.set("session", old_cookie)
    assert code(whoami(client)) == (401, "session_invalid")
    again = client.delete("/api/session")
    assert_contract(again, "delete", "/api/session")
    assert code(again) == (401, "session_invalid")


def test_new_login_replaces_the_previous_session(new_client: NewClient, new_user: NewUser) -> None:
    client = new_client()
    login(client, new_user("bir"))
    first = client.cookies["session"]
    login(client, new_user("iki"))
    assert client.cookies["session"] != first
    stolen = new_client()
    stolen.cookies.set("session", first)
    assert whoami(stolen).status_code == 401


# --- Oturumun bitmesi ---------------------------------------------------------


def test_idle_session_expires_and_activity_extends_it(
    new_client: NewClient, new_user: NewUser, clock: Clock, scalar: Any
) -> None:
    limit = scalar("SELECT session_timeout_minutes FROM system_settings") * 60
    client = new_client()
    login(client, new_user())
    for _ in range(3):
        clock.now += limit - 1
        assert whoami(client).status_code == 200
    clock.now += limit
    assert code(whoami(client)) == (401, "session_invalid")


@pytest.mark.parametrize(
    "change",
    ["status = 'inactive'", f"password_hash = '{hash_password('yeni', FAST)}'"],
    ids=["pasif", "parola_degisti"],
)
def test_account_changes_close_open_sessions_for_good(
    new_client: NewClient, new_user: NewUser, pool: ConnectionPool, change: str
) -> None:
    client, username = new_client(), new_user()
    login(client, username)
    with pool.connection() as conn:
        old = conn.execute(
            "SELECT status, password_hash FROM user_accounts WHERE username = %s", (username,)
        ).fetchone()
        conn.execute(f"UPDATE user_accounts SET {change} WHERE username = %s", (username,))
    assert code(whoami(client)) == (401, "session_invalid")
    with pool.connection() as conn:  # eski haline dönse de kapanan oturum açılmaz
        conn.execute(
            "UPDATE user_accounts SET status = %s, password_hash = %s WHERE username = %s", (*old, username)
        )
    assert whoami(client).status_code == 401


def test_role_is_read_from_the_database_on_every_request(
    new_client: NewClient, new_user: NewUser, pool: ConnectionPool
) -> None:
    client, username = new_client(), new_user()
    login(client, username)
    with pool.connection() as conn:
        conn.execute("UPDATE user_accounts SET role = %s WHERE username = %s", (ADMIN, username))
    assert whoami(client).json()["role"] == ADMIN


# --- Koruma -------------------------------------------------------------------


def test_everything_except_health_and_login_needs_a_session(new_client: NewClient) -> None:
    client = new_client()
    checked = []
    for path, operations in client.get("/openapi.json").json()["paths"].items():
        for method in operations:
            if (method, path) in {("get", "/api/health"), ("post", "/api/session")}:
                continue
            url = path.replace("{", "").replace("}", "")  # kimlik bozuk olsa da önce oturum sorulur
            for cookie in (None, "uydurma"):
                client.cookies.clear()
                if cookie:
                    client.cookies.set("session", cookie)
                response = client.request(method, url)
                assert_contract(response, method, path)
                assert code(response) == (401, "session_invalid"), (method, path)
            checked.append((method, path))
    assert len(checked) >= 13


def test_run_remembers_who_started_it_and_ignores_client_claims(
    new_client: NewClient, new_user: NewUser, rows: Rows, uid: str  # noqa: F811
) -> None:
    client = new_client()
    user_id = login(client, new_user()).json()["user_id"]
    response = client.post(
        "/api/imports?initiated_by_user_id=1",
        files={"file": ("a.csv", build_csv(valid_line(f"{uid}1")), "text/csv")},
        data={"user_id": "1", "initiated_by_user_id": "1"},
        headers={"X-User-Id": "1"},
    )
    run = rows("SELECT * FROM analysis_runs WHERE id = %s::bigint", response.json()["analysis_id"])[0]
    assert str(run["initiated_by_user_id"]) == user_id


def test_logs_have_no_password_or_cookie(
    new_client: NewClient, new_user: NewUser, caplog: pytest.LogCaptureFixture
) -> None:
    client, username = new_client(), new_user()
    with caplog.at_level(logging.DEBUG):
        login(client, username, "yanlış-parola-42")
        login(client, username)
        whoami(client)
    assert "yanlış-parola-42" not in caplog.text and PASSWORD not in caplog.text
    assert client.cookies["session"] not in caplog.text


# --- İnceleme -----------------------------------------------------------------


def first_result(client: TestClient, analysis_id: str) -> str:
    return client.get(f"/api/analyses/{analysis_id}/subscribers").json()["items"][0]["analysis_result_id"]


def test_first_review_is_kept_when_another_user_repeats_it(
    new_client: NewClient, new_user: NewUser, uid: str
) -> None:
    one, two = new_client(), new_client()
    first_id = login(one, new_user("bir")).json()["user_id"]
    login(two, new_user("iki", role=ADMIN))
    analysis_id = upload(one, build_csv(valid_line(f"{uid}1", **LOW_RISK))).json()["analysis_id"]
    result_id = first_result(one, analysis_id)  # teklifi olmayan sonuç da incelenir

    original = review(one, result_id)
    assert original.status_code == 200
    assert original.json()["reviewed_by_user_id"] == first_id
    assert review(one, result_id).json() == review(two, result_id).json() == original.json()
    assert two.get(f"/api/results/{result_id}").json()["review_status"] == "reviewed"


def test_simultaneous_reviews_agree_on_one_reviewer(
    new_client: NewClient, new_user: NewUser, uid: str
) -> None:
    clients = [new_client() for _ in range(4)]
    for i, client in enumerate(clients):
        login(client, new_user(str(i)))
    result_id = first_result(
        clients[0], upload(clients[0], build_csv(valid_line(f"{uid}1"))).json()["analysis_id"]
    )
    with ThreadPoolExecutor(4) as workers:
        answers = list(workers.map(lambda c: review(c, result_id).json(), clients))
    assert all(answer == answers[0] for answer in answers)


def test_new_analysis_of_the_same_subscriber_starts_unreviewed(
    new_client: NewClient, new_user: NewUser, uid: str
) -> None:
    client = new_client()
    login(client, new_user())
    results = []
    for day in ("2026-12-07", "2026-12-08"):
        line = valid_line(f"{uid}1", snapshot_date=day, **HIGH_RISK)
        results.append(first_result(client, upload(client, build_csv(line)).json()["analysis_id"]))
        if day == "2026-12-07":
            review(client, results[0])
    status = [client.get(f"/api/results/{r}").json()["review_status"] for r in results]
    assert status == ["reviewed", "unreviewed"]


def test_review_of_unknown_or_malformed_result(new_client: NewClient, new_user: NewUser) -> None:
    client = new_client()
    login(client, new_user())
    for missing in ("999999999", "9" * 40):
        assert code(review(client, missing)) == (404, "result_not_found")
    assert code(review(client, "abc")) == (422, "validation_error")


def test_shared_goal_from_login_to_review(new_client: NewClient, new_user: NewUser, uid: str) -> None:
    """İlk ortak hedef: giriş → karma CSV → 9 sonuç → detay → inceleme."""
    client = new_client()
    login(client, new_user())
    body = upload(client, prefixed(MIXED_CSV, uid)).json()
    assert (body["imported_count"], [e["row"] for e in body["errors"]]) == (9, [7])
    url = f"/api/analyses/{body['analysis_id']}/subscribers"
    assert client.get(url).json()["total"] == 9
    result_id = first_result(client, body["analysis_id"])
    assert client.get(f"/api/results/{result_id}").json()["review_status"] == "unreviewed"
    assert review(client, result_id).status_code == 200
    assert client.get(url, params={"review_status": "reviewed"}).json()["total"] == 1


# --- Parola belirleme betiği --------------------------------------------------


def test_set_password_script(
    new_client: NewClient, new_user: NewUser, db_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    client, username = new_client(), new_user()
    answers = iter(["Yeni-Parola-9", "Yeni-Parola-9"])
    assert set_password.main([username], db_url, lambda _: next(answers)) == 0
    assert "Yeni-Parola-9" not in "".join(capsys.readouterr())
    assert login(client, username).status_code == 401
    assert login(client, username, "Yeni-Parola-9").status_code == 200


@pytest.mark.parametrize(
    "answers", [["kısa", "kısa"], ["Uzun-Parola-1", "Uzun-Parola-2"]], ids=["kisa", "farkli"]
)
def test_set_password_refuses_bad_input(
    new_client: NewClient, new_user: NewUser, db_url: str, answers: list[str]
) -> None:
    username, replies = new_user(), iter(answers)
    assert set_password.main([username], db_url, lambda _: next(replies)) == 1
    assert login(new_client(), username).status_code == 200  # eski parola geçerli


def test_set_password_for_unknown_user(db_url: str, uid: str) -> None:
    assert set_password.main([f"{uid}yok"], db_url, lambda _: "Uzun-Parola-1") == 1
