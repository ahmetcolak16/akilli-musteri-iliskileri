"""Adım 18: onaylanan önerilerin takip listesi ve özeti (B7)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from app.repositories.postgres_imports import PostgresSubscriberRepository
from tests.contract_schema import assert_contract
from tests.db.test_decisions import GUIDE, VIP, decide
from tests.db.test_postgres_analyses import LOW_RISK, pending_run
from tests.db.test_postgres_results import analyze, execute, get_detail, get_list
from tests.db.test_session_and_review import code
from tests.test_csv_import_service import valid_line

WAITING, RETURNED, LEFT = "Sonuç bekliyor", "Geri döndü", "Dönmedi"


def ask(client: TestClient, analysis_id: str, **params: Any) -> httpx.Response:
    response = client.get(f"/api/analyses/{analysis_id}/outcomes", params=params)
    assert_contract(response, "get", "/api/analyses/{analysis_id}/outcomes")
    return response


def outcomes(client: TestClient, analysis_id: str, **params: Any) -> dict[str, Any]:
    response = ask(client, analysis_id, **params)
    assert response.status_code == 200, response.text
    return response.json()


def summary(returned: int = 0, left: int = 0, waiting: int = 0) -> dict[str, int]:
    return {"returned_count": returned, "not_returned_count": left, "pending_count": waiting}


def offers(client: TestClient, analysis_id: str) -> list[str]:
    """Analizdeki gerçek tekliflerin kimlikleri."""
    details = [
        get_detail(client, item["analysis_result_id"])["intervention_recommendation"]
        for item in get_list(client, analysis_id, page_size=100)["items"]
    ]
    return [d["recommendation_id"] for d in details if d["has_recommendation"]]


def approve_all(client: TestClient, uid: str, count: int) -> tuple[str, list[str]]:
    """`count` abonelik analiz açar, hepsini onaylar; (analiz, onay sırasıyla öneriler)."""
    analysis_id = analyze(client, uid, *([GUIDE] * count))
    ids = offers(client, analysis_id)
    for recommendation_id in ids:
        assert decide(client, recommendation_id).status_code == 201
    return analysis_id, ids


def resolve(pool: ConnectionPool, recommendation_id: str, status: str, resubscribed: bool, logins: int) -> None:
    execute(
        pool,
        "UPDATE intervention_outcomes SET outcome_status = %s, resolved_at = clock_timestamp(),"
        " resubscribed_in_followup = %s, followup_window_logins = %s WHERE recommendation_id = %s::bigint",
        status, resubscribed, logins, recommendation_id,
    )


def test_only_approved_offers_are_listed(pg_client: TestClient, uid: str) -> None:
    analysis_id = analyze(pg_client, uid, VIP, VIP, GUIDE, VIP, GUIDE, LOW_RISK)
    *approved, rejected, _undecided = offers(pg_client, analysis_id)
    assert len(approved) == 3
    for recommendation_id in approved:
        decide(pg_client, recommendation_id)
    decide(pg_client, rejected, "rejected")

    body = outcomes(pg_client, analysis_id)
    assert (body["page"], body["page_size"], body["total"]) == (1, 20, 3)
    assert body["summary"] == summary(waiting=3)
    # Son onaylanan en üsttedir.
    assert [item["recommendation_id"] for item in body["items"]] == approved[::-1]


def test_waiting_followup_shows_the_subscriber_and_invents_nothing(pg_client: TestClient, uid: str) -> None:
    analysis_id = analyze(pg_client, uid, VIP)
    [subscriber] = get_list(pg_client, analysis_id)["items"]
    recommendation_id = offers(pg_client, analysis_id)[0]
    decided_at = decide(pg_client, recommendation_id).json()["decided_at"]
    [item] = outcomes(pg_client, analysis_id)["items"]
    detail = get_detail(pg_client, subscriber["analysis_result_id"])
    for field in ("subscriber_id", "full_name", "subscription_plan", "last_login_at", "snapshot_date"):
        assert item[field] == subscriber[field], field
    assert item["offer_title"] == detail["intervention_recommendation"]["offer_title"]
    assert (item["decision"], item["outcome_status"], item["is_simulated_scenario"]) == (
        "approved", WAITING, True,
    )
    assert item["followup_started_at"] == decided_at
    unknown = ("followup_ends_at", "resolved_at", "resubscribed_in_followup", "followup_window_logins")
    assert [item[field] for field in unknown] == [None] * 4


def test_summary_covers_everything_regardless_of_filter_and_page(
    pg_client: TestClient, pool: ConnectionPool, uid: str
) -> None:
    """Paketteki demo dağılımı: 3 geri döndü, 1 dönmedi, 1 bekliyor."""
    analysis_id, ids = approve_all(pg_client, uid, 5)
    for recommendation_id, resubscribed in zip(ids[:3], (False, True, False)):
        resolve(pool, recommendation_id, RETURNED, resubscribed, 2)
    resolve(pool, ids[3], LEFT, False, 0)
    whole = summary(returned=3, left=1, waiting=1)

    for status, expected in ((None, ids), (RETURNED, ids[:3]), (LEFT, ids[3:4]), (WAITING, ids[4:])):
        params = {"outcome_status": status} if status else {}
        body = outcomes(pg_client, analysis_id, **params)
        assert [item["recommendation_id"] for item in body["items"]] == expected[::-1]
        assert (body["total"], body["summary"]) == (len(expected), whole)

    page = outcomes(pg_client, analysis_id, outcome_status=RETURNED, page=2, page_size=2)
    assert [item["recommendation_id"] for item in page["items"]] == ids[:1]
    assert (page["total"], page["summary"]) == (3, whole)

    left = outcomes(pg_client, analysis_id, outcome_status=LEFT)["items"][0]
    assert left["resolved_at"] >= left["followup_started_at"]
    assert (left["resubscribed_in_followup"], left["followup_window_logins"]) == (False, 0)


def test_filter_without_matches_keeps_the_summary(pg_client: TestClient, uid: str) -> None:
    analysis_id, _ = approve_all(pg_client, uid, 2)
    body = outcomes(pg_client, analysis_id, outcome_status=RETURNED)
    assert (body["items"], body["total"], body["summary"]) == ([], 0, summary(waiting=2))


@pytest.mark.parametrize("page", [2, 10**30], ids=["sonraki", "cok_buyuk"])
def test_page_after_the_last_is_empty_but_keeps_total(pg_client: TestClient, uid: str, page: int) -> None:
    analysis_id, _ = approve_all(pg_client, uid, 1)
    body = outcomes(pg_client, analysis_id, page=page)
    assert (body["items"], body["total"], body["summary"]) == ([], 1, summary(waiting=1))


def test_no_approval_gives_an_empty_list_with_zeros(pg_client: TestClient, uid: str) -> None:
    analysis_id = analyze(pg_client, uid, GUIDE)
    decide(pg_client, offers(pg_client, analysis_id)[0], "rejected")
    body = outcomes(pg_client, analysis_id)
    assert (body["items"], body["total"], body["summary"]) == ([], 0, summary())


def test_analyses_do_not_mix_and_old_approvals_stay(pg_client: TestClient, uid: str) -> None:
    first, ids = approve_all(pg_client, uid, 2)
    second = analyze(pg_client, uid, {**GUIDE, "snapshot_date": "2026-12-09"})  # ilk aboneyi yeniden analiz eder
    assert outcomes(pg_client, second)["total"] == 0
    [new] = offers(pg_client, second)
    decide(pg_client, new)
    assert [i["recommendation_id"] for i in outcomes(pg_client, second)["items"]] == [new]
    assert {i["recommendation_id"] for i in outcomes(pg_client, first)["items"]} == set(ids)


def test_unfinished_analysis_has_no_followups_yet(
    pg_client: TestClient, pg_repo: PostgresSubscriberRepository, uid: str
) -> None:
    analysis_id = pending_run(pg_repo, uid, valid_line(f"{uid}1"))
    assert outcomes(pg_client, analysis_id)["summary"] == summary()


def test_unknown_analysis_and_bad_parameters(pg_client: TestClient, uid: str) -> None:
    for missing in ("999999999", "9" * 40):
        assert code(ask(pg_client, missing)) == (404, "analysis_not_found")
    assert code(ask(pg_client, "abc")) == (422, "validation_error")
    analysis_id = analyze(pg_client, uid, GUIDE)
    for params in ({"page": 0}, {"page_size": 101}, {"outcome_status": "pending"}, {"outcome_status": ""}):
        assert code(ask(pg_client, analysis_id, **params)) == (422, "validation_error")
