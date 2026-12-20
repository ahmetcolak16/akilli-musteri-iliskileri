"""Adım 19: baştan sona iş akışı ve sözleşmedeki her hata kodunun gerçekten üretilmesi (B8)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.repositories.base import RepositoryError
from app.repositories.postgres_imports import PostgresSubscriberRepository
from tests.contract_schema import CONTRACT_DIR, assert_contract
from tests.db.test_decisions import GUIDE, VIP, offer
from tests.db.test_postgres_analyses import LOW_RISK, Rows, pending_run, prefixed, rows  # noqa: F401
from tests.db.test_postgres_results import MIXED_CSV, analyze
from tests.db.test_session_and_review import (  # noqa: F401
    ADMIN,
    PASSWORD,
    NewClient,
    NewUser,
    clock,
    new_client,
    new_user,
)
from tests.test_csv_import_service import build_csv, valid_line

ERRORS = {
    (entry["http"], entry["example"]["code"])
    for entry in json.loads((CONTRACT_DIR / "hatalar.json").read_text(encoding="utf-8"))
}


def call(client: TestClient, method: str, path: str, *ids: str, **kwargs: Any) -> httpx.Response:
    """`path` sözleşmedeki adrestir; süslü parantezlere sırayla `ids` yazılır. Yanıt şemayla sınanır."""
    url = path
    for value in ids:
        start, _, rest = url.partition("{")
        url = start + value + rest.partition("}")[2]
    response = client.request(method, url, **kwargs)
    assert_contract(response, method, path)
    return response


def csv_file(data: bytes, name: str = "a.csv") -> dict[str, Any]:
    return {"files": {"file": (name, data, "text/csv")}}


def test_whole_workflow_from_login_to_followup(new_client: NewClient, new_user: NewUser, uid: str) -> None:  # noqa: F811
    """Giriş → karma CSV → analiz → liste → detay → inceleme → onay → takip → çıkış."""
    client = new_client()
    credentials = {"username": new_user(), "password": PASSWORD}
    user = call(client, "post", "/api/session", json=credentials).json()
    assert call(client, "get", "/api/session").json() == user

    uploaded = call(client, "post", "/api/imports", **csv_file(prefixed(MIXED_CSV, uid))).json()
    assert (uploaded["imported_count"], [e["row"] for e in uploaded["errors"]]) == (9, [7])
    run = uploaded["analysis_id"]
    analysis = call(client, "get", "/api/analyses/{analysis_id}", run).json()
    assert (analysis["status"], analysis["analyzed_subscriber_count"]) == ("completed", 9)

    listing = "/api/analyses/{analysis_id}/subscribers"
    people = call(client, "get", listing, run).json()
    assert people["total"] == 9
    details = [
        call(client, "get", "/api/results/{analysis_result_id}", item["analysis_result_id"]).json()
        for item in people["items"]
    ]
    chosen = next(d for d in details if d["intervention_recommendation"]["has_recommendation"])
    assert (chosen["review_status"], chosen["decision"]) == ("unreviewed", None)

    result_id = chosen["analysis_result_id"]
    reviewed = call(client, "put", "/api/results/{analysis_result_id}/review", result_id).json()
    assert reviewed["reviewed_by_user_id"] == user["user_id"]
    recommendation_id = chosen["intervention_recommendation"]["recommendation_id"]
    decided = call(
        client, "post", "/api/recommendations/{recommendation_id}/decision", recommendation_id,
        json={"decision": "approved"},
    )
    assert decided.status_code == 201

    [followup] = call(client, "get", "/api/analyses/{analysis_id}/outcomes", run).json()["items"]
    assert (followup["subscriber_id"], followup["recommendation_id"]) == (
        chosen["subscriber_id"], recommendation_id,
    )
    filters = {"review_status": "reviewed", "decision": "approved"}
    [listed] = call(client, "get", listing, run, params=filters).json()["items"]
    assert listed["analysis_result_id"] == result_id

    call(client, "delete", "/api/session")
    assert call(client, "get", "/api/session").status_code == 401


def test_every_error_code_in_the_contract_really_occurs(
    new_client: NewClient,  # noqa: F811
    new_user: NewUser,  # noqa: F811
    pg_repo: PostgresSubscriberRepository,
    rows: Rows,  # noqa: F811
    uid: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    officer, admin = new_client(), new_client()
    seen: set[tuple[int, str]] = set()

    def error(client: TestClient, method: str, path: str, *ids: str, **kwargs: Any) -> None:
        response = call(client, method, path, *ids, **kwargs)
        seen.add((response.status_code, response.json()["code"]))

    # Oturum
    session = "/api/session"
    names = {"officer": new_user("yetkili"), "admin": new_user("yonetici", role=ADMIN)}
    error(officer, "get", session)
    error(officer, "post", session, json={"username": names["officer"], "password": "yanlış"})
    passive = {"username": new_user("pasif", status="inactive"), "password": PASSWORD}
    error(officer, "post", session, json=passive)
    for client, role in ((officer, "officer"), (admin, "admin")):
        assert call(client, "post", session, json={"username": names[role], "password": PASSWORD}).is_success

    # Yükleme
    good = build_csv(valid_line(f"{uid}csv"))
    header, line, *_ = good.decode("utf-8-sig").splitlines()
    for data in (
        b"",
        b"\xff\xfe\x00bozuk",
        "\n".join([header.removeprefix("subscriber_id,"), line.partition(",")[2]]).encode(),
        "\n".join([header + ",subscriber_id", line + ",x"]).encode(),
        "\n".join([header + ",", line + ","]).encode(),
        "\n".join([header + ",churned_next_30d", line + ",1"]).encode(),
        b"x" * 10_000_001,
    ):
        error(officer, "post", "/api/imports", **csv_file(data))
    error(officer, "post", "/api/imports")
    error(officer, "post", "/api/imports", files={"file": (None, "metin")})

    # Olmayan kayıtlar ve uygun olmayan durumlar
    missing, decision = "999999999", "/api/recommendations/{recommendation_id}/decision"
    approve = {"json": {"decision": "approved"}}
    error(officer, "get", "/api/analyses/{analysis_id}", missing)
    error(officer, "get", "/api/results/{analysis_result_id}", missing)
    error(officer, "post", decision, missing, **approve)
    waiting = pending_run(pg_repo, uid, valid_line(f"{uid}bekleyen"))
    error(officer, "get", "/api/analyses/{analysis_id}/subscribers", waiting)

    _, _, old = offer(officer, uid, VIP)
    _, _, current = offer(officer, uid, GUIDE, day="2026-12-08")
    error(officer, "post", decision, old, **approve)
    assert call(officer, "post", decision, current, **approve).status_code == 201
    error(officer, "post", decision, current, **approve)
    low = analyze(officer, f"{uid}dusuk", LOW_RISK)
    [hidden] = rows("SELECT id FROM intervention_recommendations WHERE analysis_run_id = %s::bigint", low)
    error(officer, "post", decision, str(hidden["id"]), **approve)

    # Yönetici
    status, inactive = "/api/users/{user_id}/status", {"json": {"status": "inactive"}}
    error(officer, "get", "/api/users")
    error(admin, "patch", status, missing, **inactive)
    [protected] = rows("SELECT id FROM user_accounts WHERE username = 'admin'")
    error(admin, "patch", status, str(protected["id"]), **inactive)

    # Kayıt hataları
    def fail(exception: Exception) -> Any:
        def broken(*_: Any) -> None:
            raise exception

        return broken

    monkeypatch.setattr(pg_repo, "save_import", fail(RepositoryError("deneme")))
    error(officer, "post", "/api/imports", **csv_file(good))
    monkeypatch.setattr(pg_repo, "save_import", fail(ValueError("deneme")))
    error(officer, "post", "/api/imports", **csv_file(good))
    monkeypatch.setattr(pg_repo.decisions, "decide", fail(RepositoryError("deneme")))
    error(officer, "post", decision, current, **approve)

    assert len(ERRORS) == 25
    assert seen == ERRORS

def test_latest_analysis_shared_across_roles(new_client: NewClient, new_user: NewUser, uid: str) -> None:
    admin, officer = new_client(), new_client()
    path = "/api/analyses/latest"
    assert call(officer, "get", path).status_code == 401

    for client, username in (
        (admin, new_user("yonetici", role=ADMIN)),
        (officer, new_user("yetkili")),
    ):
        assert call(client, "post", "/api/session", json={
            "username": username, "password": PASSWORD,
        }).is_success

    data = prefixed(MIXED_CSV, uid)
    run = call(admin, "post", "/api/imports", **csv_file(data)).json()["analysis_id"]
    assert run
    for client in (admin, officer):
        response = call(client, "get", path)
        assert response.status_code == 200
        assert response.json() == {"analysis_id": run}

    duplicate = call(officer, "post", "/api/imports", **csv_file(data)).json()
    assert duplicate["analysis_id"] is None
    assert call(officer, "get", path).json() == {"analysis_id": run}
