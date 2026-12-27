"""Adım 17: onay/ret kararı, kaynak hareketi ve takip kaydı (B7)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.repositories import postgres_decisions
from tests.contract_schema import assert_contract
from tests.db.test_postgres_analyses import HIGH_RISK, LOW_RISK, Rows, rows, run_and_get  # noqa: F401
from tests.db.test_postgres_results import analyze, get_detail, get_list
from tests.db.test_session_and_review import (  # noqa: F401
    ADMIN,
    NewClient,
    NewUser,
    clock,
    code,
    login,
    new_client,
    new_user,
)
from tests.test_csv_import_service import build_csv, valid_line

PATH = "/api/recommendations/{recommendation_id}/decision"
VIP = HIGH_RISK  # 89,85 TL ve 1 destek hakkı ayrılır
GUIDE = {**HIGH_RISK, "subscription_plan": "Basic"}  # kaynak gerektirmeyen kullanım rehberi


def send(client: TestClient, recommendation_id: str, body: Any) -> httpx.Response:
    response = client.post(f"/api/recommendations/{recommendation_id}/decision", json=body)
    assert_contract(response, "post", PATH)
    return response


def decide(client: TestClient, recommendation_id: str, decision: str = "approved") -> httpx.Response:
    return send(client, recommendation_id, {"decision": decision})


def offer(client: TestClient, uid: str, values: dict[str, str], day: str = "2026-12-07") -> tuple[str, str, str]:
    """Tek abonelik analiz çalıştırır; (analiz, sonuç, öneri) kimliklerini döndürür."""
    analysis_id = analyze(client, uid, {**values, "snapshot_date": day})
    result_id = get_list(client, analysis_id)["items"][0]["analysis_result_id"]
    recommendation = get_detail(client, result_id)["intervention_recommendation"]
    return analysis_id, result_id, recommendation.get("recommendation_id")


def resources(client: TestClient, analysis_id: str) -> dict[str, tuple[float, int]]:
    found = client.get(f"/api/analyses/{analysis_id}").json()["resources"]
    return {
        kind: (found[f"{kind}_budget_try"], found[f"{kind}_support_slots"])
        for kind in ("reserved", "consumed", "remaining")
    }


def stored(rows: Rows, recommendation_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # noqa: F811
    """(kararlar, takipler)"""
    return tuple(
        rows(f"SELECT * FROM {table} WHERE recommendation_id = %s::bigint", recommendation_id)
        for table in ("intervention_decisions", "intervention_outcomes")
    )


RESERVED = {"reserved": (89.85, 1), "consumed": (0, 0), "remaining": (2410.15, 14)}
CONSUMED = {"reserved": (0, 0), "consumed": (89.85, 1), "remaining": (2410.15, 14)}
UNTOUCHED = {"reserved": (0, 0), "consumed": (0, 0), "remaining": (2500, 15)}


# --- Onay ve ret --------------------------------------------------------------


def test_approving_consumes_resources_and_opens_a_followup(
    pg_client: TestClient, rows: Rows, uid: str, scalar: Any  # noqa: F811
) -> None:
    analysis_id, result_id, recommendation_id = offer(pg_client, uid, VIP)
    assert resources(pg_client, analysis_id) == RESERVED

    response = decide(pg_client, recommendation_id)
    assert response.status_code == 201
    body = response.json()
    assert (body["recommendation_id"], body["decision"], body["resource_status"], body["outcome_status"]) == (
        recommendation_id, "approved", "consumed", "Sonuç bekliyor",
    )
    assert resources(pg_client, analysis_id) == CONSUMED

    [decision], [outcome] = stored(rows, recommendation_id)
    assert str(decision["id"]) == body["decision_id"]
    assert decision["decided_by_user_id"] == scalar("SELECT id FROM user_accounts WHERE username = 'yetkili'")
    assert outcome["approval_decision_id"] == decision["id"]
    assert outcome["followup_started_at"] == decision["decided_at"]
    # Süre kararlaşmadı; API bitiş tarihi uydurmaz.
    assert (outcome["followup_ends_at"], outcome["resolved_at"]) == (None, None)
    assert outcome["is_simulated_scenario"] is True

    detail = get_detail(pg_client, result_id)
    assert detail["decision"] == "approved"
    assert detail["intervention_recommendation"]["resource_status"] == "consumed"


def test_rejecting_releases_resources_without_followup_or_new_offer(
    pg_client: TestClient, rows: Rows, uid: str  # noqa: F811
) -> None:
    analysis_id, result_id, recommendation_id = offer(pg_client, uid, VIP)
    body = decide(pg_client, recommendation_id, "rejected").json()
    assert (body["decision"], body["resource_status"], body["outcome_status"]) == ("rejected", "released", None)
    assert resources(pg_client, analysis_id) == UNTOUCHED
    decisions, outcomes = stored(rows, recommendation_id)
    assert (len(decisions), outcomes) == (1, [])
    offers = rows(
        "SELECT id FROM intervention_recommendations WHERE analysis_run_id = %s::bigint", analysis_id
    )
    assert [str(row["id"]) for row in offers] == [recommendation_id]
    assert get_detail(pg_client, result_id)["decision"] == "rejected"


@pytest.mark.parametrize(("decision", "outcome"), [("approved", "Sonuç bekliyor"), ("rejected", None)])
def test_free_guide_can_be_decided_without_touching_resources(
    pg_client: TestClient, rows: Rows, uid: str, decision: str, outcome: str | None  # noqa: F811
) -> None:
    analysis_id, _, recommendation_id = offer(pg_client, uid, GUIDE)
    body = decide(pg_client, recommendation_id, decision).json()
    assert (body["resource_status"], body["outcome_status"]) == ("none", outcome)
    assert resources(pg_client, analysis_id) == UNTOUCHED
    assert len(stored(rows, recommendation_id)[1]) == (1 if outcome else 0)


# --- Reddedilen istekler ------------------------------------------------------


@pytest.mark.parametrize("first", ["approved", "rejected"])
@pytest.mark.parametrize("second", ["approved", "rejected"])
def test_recorded_decision_is_final(
    pg_client: TestClient, rows: Rows, uid: str, first: str, second: str  # noqa: F811
) -> None:
    analysis_id, _, recommendation_id = offer(pg_client, uid, VIP)
    decide(pg_client, recommendation_id, first)
    before = stored(rows, recommendation_id), resources(pg_client, analysis_id)
    assert code(decide(pg_client, recommendation_id, second)) == (409, "decision_already_recorded")
    assert (stored(rows, recommendation_id), resources(pg_client, analysis_id)) == before


def test_superseded_offer_cannot_be_decided(pg_client: TestClient, rows: Rows, uid: str) -> None:  # noqa: F811
    _, _, old = offer(pg_client, uid, VIP)
    _, _, new = offer(pg_client, uid, VIP, day="2026-12-08")
    assert code(decide(pg_client, old)) == (409, "recommendation_superseded")
    assert stored(rows, old) == ([], [])
    assert decide(pg_client, new).status_code == 201


def test_decided_offer_stays_decided_after_a_new_analysis(
    pg_client: TestClient, rows: Rows, uid: str  # noqa: F811
) -> None:
    analysis_id, _, old = offer(pg_client, uid, VIP)
    decide(pg_client, old)
    offer(pg_client, uid, VIP, day="2026-12-08")
    assert code(decide(pg_client, old, "rejected")) == (409, "decision_already_recorded")
    assert resources(pg_client, analysis_id) == CONSUMED  # harcanan kaynak geri gelmez


def test_no_intervention_record_cannot_be_decided(
    pg_client: TestClient, rows: Rows, uid: str  # noqa: F811
) -> None:
    analysis_id, _, hidden = offer(pg_client, uid, LOW_RISK)
    assert hidden is None  # API bu kimliği göstermez, yine de tahmin edilebilir
    [row] = rows("SELECT id FROM intervention_recommendations WHERE analysis_run_id = %s::bigint", analysis_id)
    assert code(decide(pg_client, str(row["id"]))) == (409, "no_actionable_offer")
    assert stored(rows, str(row["id"])) == ([], [])


def test_unknown_and_malformed_recommendation(pg_client: TestClient) -> None:
    for missing in ("999999999", "9" * 40):
        assert code(decide(pg_client, missing)) == (404, "recommendation_not_found")
    for malformed in ("abc", "0", "-1"):
        assert code(decide(pg_client, malformed)) == (422, "validation_error")


@pytest.mark.parametrize(
    "body",
    [{}, {"decision": "Onaylandı"}, {"decision": None}, {"decision": True}, [],
     {"decision": "approved", "decided_by_user_id": "1"}],
)
def test_bad_body_is_422_and_writes_nothing(
    pg_client: TestClient, rows: Rows, uid: str, body: Any  # noqa: F811
) -> None:
    _, _, recommendation_id = offer(pg_client, uid, GUIDE)
    assert code(send(pg_client, recommendation_id, body)) == (422, "validation_error")
    assert stored(rows, recommendation_id) == ([], [])


def test_system_admin_cannot_decide(
    new_client: NewClient, new_user: NewUser, rows: Rows, uid: str  # noqa: F811
) -> None:
    client = new_client()
    login(client, new_user(role=ADMIN))
    _, _, recommendation_id = offer(client, uid, VIP)
    assert code(decide(client, recommendation_id)) == (403, "forbidden")
    assert stored(rows, recommendation_id) == ([], [])


# --- Hata ve eşzamanlılık -----------------------------------------------------


def test_failed_followup_undoes_the_whole_decision(
    pg_client: TestClient, rows: Rows, uid: str, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    analysis_id, _, recommendation_id = offer(pg_client, uid, VIP)
    with monkeypatch.context() as broken:
        broken.setattr(postgres_decisions, "_INSERT_OUTCOME", "INSERT INTO intervention_outcomes DEFAULT VALUES")
        assert code(decide(pg_client, recommendation_id)) == (503, "decision_storage_error")
    assert stored(rows, recommendation_id) == ([], [])
    assert resources(pg_client, analysis_id) == RESERVED
    assert decide(pg_client, recommendation_id).status_code == 201


@pytest.mark.parametrize("values", [VIP, GUIDE], ids=["vip", "rehber"])
@pytest.mark.parametrize("second", ["approved", "rejected"])
def test_simultaneous_decisions_record_only_one(
    pg_client: TestClient, rows: Rows, uid: str, values: dict[str, str], second: str  # noqa: F811
) -> None:
    analysis_id, _, recommendation_id = offer(pg_client, uid, values)
    together = Barrier(2)

    def press(decision: str) -> httpx.Response:
        together.wait()
        return decide(pg_client, recommendation_id, decision)

    with ThreadPoolExecutor(2) as workers:
        answers = list(workers.map(press, ("approved", second)))
    [winner] = [a for a in answers if a.status_code == 201]
    [loser] = [a for a in answers if a.status_code != 201]
    assert code(loser) == (409, "decision_already_recorded")
    [decision], outcomes = stored(rows, recommendation_id)
    assert decision["decision"] == winner.json()["decision"]
    approved = decision["decision"] == "approved"
    assert len(outcomes) == approved
    expected = CONSUMED if approved and values is VIP else UNTOUCHED
    assert resources(pg_client, analysis_id) == expected


def test_deciding_while_a_new_analysis_replaces_the_offers(
    pg_client: TestClient, rows: Rows, uid: str  # noqa: F811
) -> None:
    """İki işlem aynı satırları kilitler; hiçbiri ötekini düşürmemelidir."""
    people = [f"{uid}{i:02d}" for i in range(15)]

    def csv(day: str) -> bytes:
        return build_csv(*(valid_line(person, snapshot_date=day, **VIP) for person in people))

    first = run_and_get(pg_client, csv("2026-12-07"))["analysis_id"]
    offers = rows(
        "SELECT id FROM intervention_recommendations WHERE analysis_run_id = %s::bigint ORDER BY id DESC", first
    )
    with ThreadPoolExecutor(5) as workers:
        analysis = workers.submit(run_and_get, pg_client, csv("2026-12-08"))
        answers = list(workers.map(lambda row: decide(pg_client, str(row["id"])), offers))
    assert analysis.result()["status"] == "completed", analysis.result()
    outcomes = [code(a) if a.status_code != 201 else 201 for a in answers]
    assert set(outcomes) <= {201, (409, "recommendation_superseded")}, outcomes
    approved = outcomes.count(201)
    assert resources(pg_client, first)["consumed"] == (pytest.approx(89.85 * approved), approved)
    assert resources(pg_client, first)["reserved"] == (0, 0)


@pytest.mark.parametrize("status,flag,logins", [
    ("Geri döndü", True, 3), ("Dönmedi", False, 0), ("Sonuç bekliyor", None, None),
])
def test_approved_predefined_demo_outcome(pg_client, rows, uid, monkeypatch, status, flag, logins):
    from app.services.demo_outcomes import DemoOutcome

    monkeypatch.setattr(postgres_decisions, "find_demo_outcome",
                        lambda row: DemoOutcome(status, flag, logins, "Demo test"))
    analysis_id, _, recommendation_id = offer(pg_client, uid, VIP)
    response = decide(pg_client, recommendation_id)
    assert response.status_code == 201
    assert response.json()["outcome_status"] == status
    assert resources(pg_client, analysis_id) == CONSUMED
    _, [outcome] = stored(rows, recommendation_id)
    assert outcome["outcome_status"] == status
    assert outcome["resubscribed_in_followup"] == flag
    assert outcome["followup_window_logins"] == logins
    assert (outcome["resolved_at"] is None) == (status == "Sonuç bekliyor")
    assert outcome["followup_ends_at"] is None
    result = pg_client.get(f"/api/analyses/{analysis_id}/outcomes")
    assert result.status_code == 200
    assert result.json()["items"][0]["outcome_status"] == status


def test_existing_demo_followup_backfills_once(pg_client, pg_repo, rows, uid, monkeypatch):
    from app.services.demo_outcomes import DemoOutcome

    analysis_id, _, recommendation_id = offer(pg_client, uid, VIP)
    assert decide(pg_client, recommendation_id).json()["outcome_status"] == "Sonuç bekliyor"
    _, [before] = stored(rows, recommendation_id)
    monkeypatch.setattr(postgres_decisions, "find_demo_outcome", lambda row:
        DemoOutcome("Geri döndü", False, 2, "Demo test") if row["subscriber_id"].startswith(uid) else None)
    assert pg_repo.decisions.apply_demo_outcomes() == 1
    _, [after] = stored(rows, recommendation_id)
    assert after["outcome_status"] == "Geri döndü"
    assert after["followup_started_at"] == before["followup_started_at"]
    assert after["resolved_at"] >= before["followup_started_at"]
    assert resources(pg_client, analysis_id) == CONSUMED
    assert pg_repo.decisions.apply_demo_outcomes() == 0
    assert stored(rows, recommendation_id)[1][0] == after
