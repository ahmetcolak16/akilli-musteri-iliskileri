"""Adım 14: abone listesi ve abone detayı (B5)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import ConnectionPool

from app.dependencies import get_analyzer
from app.main import app
from app.repositories.postgres_imports import PostgresSubscriberRepository
from app.services.analyzer import FakeAnalyzer
from tests.contract_schema import assert_contract
from tests.db.test_postgres_analyses import (  # noqa: F401
    DEMO_CSV,
    FIXTURES,
    HIGH_RISK,
    LOW_RISK,
    Altered,
    Rows,
    pending_run,
    prefixed,
    rows,
    run_and_get,
)
from tests.test_csv_import_service import build_csv, valid_line

MIXED_CSV = FIXTURES / "mixed_9_valid_1_invalid.csv"


def get_list(client: TestClient, analysis_id: str, **params: Any) -> dict[str, Any]:
    response = client.get(f"/api/analyses/{analysis_id}/subscribers", params=params)
    assert_contract(response, "get", "/api/analyses/{analysis_id}/subscribers")
    assert response.status_code == 200, response.text
    return response.json()


def get_detail(client: TestClient, result_id: str) -> dict[str, Any]:
    response = client.get(f"/api/results/{result_id}")
    assert_contract(response, "get", "/api/results/{analysis_result_id}")
    assert response.status_code == 200, response.text
    return response.json()


def names(body: dict[str, Any]) -> list[str]:
    return [item["full_name"] for item in body["items"]]


def analyze(client: TestClient, uid: str, *people: dict[str, str]) -> str:
    """Her sözlük bir abone satırıdır; analiz kimliğini döndürür."""
    lines = [valid_line(f"{uid}{i}", **values) for i, values in enumerate(people, start=1)]
    return run_and_get(client, build_csv(*lines))["analysis_id"]


def analyze_altered(
    client: TestClient, uid: str, change: Callable[[dict[str, Any]], None], *people: dict[str, str]
) -> str:
    app.dependency_overrides[get_analyzer] = lambda: Altered(change)
    return analyze(client, uid, *people)


def execute(pool: ConnectionPool, sql: str, *params: object) -> None:
    with pool.connection() as conn:
        conn.execute(sql, params)


def decide(pool: ConnectionPool, recommendation_id: str, decision: str) -> None:
    execute(
        pool,
        "INSERT INTO intervention_decisions (recommendation_id, decided_by_user_id, decision)"
        " SELECT %s::bigint, id, %s FROM user_accounts WHERE username = 'yetkili'",
        recommendation_id,
        decision,
    )


# --- Sayfalama ----------------------------------------------------------------


def test_pages_cover_every_result_once(pg_client: TestClient, uid: str) -> None:
    analysis_id = run_and_get(pg_client, prefixed(MIXED_CSV, uid))["analysis_id"]
    pages = [get_list(pg_client, analysis_id, page=n, page_size=4) for n in (1, 2, 3)]
    assert [len(p["items"]) for p in pages] == [4, 4, 1]
    assert {p["total"] for p in pages} == {9}
    ids = [item["analysis_result_id"] for p in pages for item in p["items"]]
    assert len(set(ids)) == 9
    assert {item["analysis_id"] for p in pages for item in p["items"]} == {analysis_id}


def test_default_page_size_and_order(pg_client: TestClient, uid: str) -> None:
    analysis_id = analyze(pg_client, uid, *[dict(full_name=f"Kişi {i}") for i in range(21)])
    body = get_list(pg_client, analysis_id)
    assert (body["page"], body["page_size"], body["total"], len(body["items"])) == (1, 20, 21, 20)
    assert body == get_list(pg_client, analysis_id, page=1, page_size=20, sort="risk_desc")


@pytest.mark.parametrize("page", [2, 10**30], ids=["sonraki", "cok_buyuk"])
def test_page_after_the_last_is_empty_but_keeps_total(
    pg_client: TestClient, uid: str, page: int
) -> None:
    body = get_list(pg_client, analyze(pg_client, uid, {}), page=page)
    assert (body["items"], body["total"]) == ([], 1)


def test_filter_applies_to_the_whole_set_before_paging(pg_client: TestClient, uid: str) -> None:
    people = [dict(LOW_RISK, full_name=f"Düşük {i}") for i in range(3)]
    people += [dict(HIGH_RISK, full_name=f"Yüksek {i}") for i in range(3)]
    analysis_id = analyze(pg_client, uid, *people)
    body = get_list(
        pg_client, analysis_id, risk_level="Yüksek", page=2, page_size=2, sort="name_asc"
    )
    assert (names(body), body["total"]) == (["Yüksek 2"], 3)


# --- Filtreler ----------------------------------------------------------------


def test_cancellation_intent_false_excludes_unknown(pg_client: TestClient, uid: str) -> None:
    analysis_id = analyze(
        pg_client,
        uid,
        dict(full_name="İptal", latest_support_message="Aboneliğimi iptal edin."),
        dict(full_name="Soru", latest_support_message="Yeni paketler ne zaman gelecek?"),
        dict(full_name="Mesajsız"),
    )
    assert names(get_list(pg_client, analysis_id, cancellation_intent="false")) == ["Soru"]
    assert names(get_list(pg_client, analysis_id, cancellation_intent="true")) == ["İptal"]
    assert names(get_list(pg_client, analysis_id, category="İptal Talebi")) == ["İptal"]


def test_last_login_window_counts_utc_days_and_skips_unknown(
    pg_client: TestClient, uid: str
) -> None:
    logins = {
        "0 gün": "2026-12-07T00:30:00+00:00",
        "1 gün": "2026-12-07T01:30:00+03:00",  # UTC'de 6 Aralık
        "6 gün": "2026-12-01T00:00:00Z",
        "7 gün": "2026-11-30T23:59:59Z",
        "29 gün": "2026-11-08T00:00:00Z",
        "30 gün": "2026-11-07T23:59:59Z",
        "Bilinmiyor": "",
    }
    analysis_id = analyze(
        pg_client,
        uid,
        *[
            dict(full_name=name, last_login_at=value, **({} if value else NEVER_LOGGED_IN))
            for name, value in logins.items()
        ],
    )

    def within(window: str) -> set[str]:
        return set(names(get_list(pg_client, analysis_id, last_login_window=window)))

    assert within("day0") == {"0 gün"}
    assert within("last7") == {"0 gün", "1 gün", "6 gün"}
    assert within("last30") == {"0 gün", "1 gün", "6 gün", "7 gün", "29 gün"}


NEVER_LOGGED_IN = dict(logins_last_30d="0", logins_prev_30d="0", usage_minutes_last_30d="0")


def test_search_uses_turkish_case_rules_on_name_and_main_signal(
    pg_client: TestClient, uid: str
) -> None:
    def set_signals(output: dict[str, Any]) -> None:
        for item, signal in zip(output["subscribers"], ("Fatura gecikti", "ÇOK DÜŞÜK KULLANIM", "%50 düşüş")):
            item["churn"].update(primary_risk_signal=signal, risk_signals=[signal])

    analysis_id = analyze_altered(
        pg_client, uid, set_signals,
        dict(full_name="Işık Şen"), dict(full_name="İlker Çağ"), dict(full_name="Ada_Su"),
    )

    def found(q: str) -> list[str]:
        return names(get_list(pg_client, analysis_id, q=q, sort="name_asc"))

    assert found("IŞIK") == found("ışık") == ["Işık Şen"]
    assert found("ilker") == found("İLKER ÇAĞ") == ["İlker Çağ"]
    assert found("çok düşük") == ["İlker Çağ"]  # ana risk sinyali
    assert found("%") == ["Ada_Su"] and found("_") == ["Ada_Su"]  # joker değil, düz karakter
    assert found("\\") == [] and found("' OR 1=1 --") == []
    assert found("  ışık  ") == ["Işık Şen"]
    assert len(found("   ")) == 3


def test_review_and_decision_filters(
    pg_client: TestClient, pool: ConnectionPool, uid: str
) -> None:
    analysis_id = analyze(
        pg_client,
        uid,
        dict(HIGH_RISK, full_name="Onay"),
        dict(HIGH_RISK, full_name="Ret"),
        dict(HIGH_RISK, full_name="Bekleyen"),
        dict(LOW_RISK, full_name="Teklifsiz"),
    )
    by_name = {i["full_name"]: i["analysis_result_id"] for i in get_list(pg_client, analysis_id)["items"]}
    for name, decision in (("Onay", "approved"), ("Ret", "rejected")):
        offer = get_detail(pg_client, by_name[name])["intervention_recommendation"]
        assert offer["resource_status"] == "reserved"
        decide(pool, offer["recommendation_id"], decision)
    execute(
        pool,
        "UPDATE analysis_results SET reviewed_at = now(), reviewed_by_user_id ="
        " (SELECT id FROM user_accounts WHERE username = 'yetkili') WHERE id = %s::bigint",
        by_name["Teklifsiz"],
    )

    assert names(get_list(pg_client, analysis_id, decision="approved")) == ["Onay"]
    assert names(get_list(pg_client, analysis_id, decision="rejected")) == ["Ret"]
    assert set(names(get_list(pg_client, analysis_id, decision="undecided"))) == {"Bekleyen", "Teklifsiz"}
    assert names(get_list(pg_client, analysis_id, review_status="reviewed")) == ["Teklifsiz"]
    assert get_list(pg_client, analysis_id, review_status="unreviewed")["total"] == 3
    approved, rejected = (get_detail(pg_client, by_name[n]) for n in ("Onay", "Ret"))
    assert (approved["decision"], approved["intervention_recommendation"]["resource_status"]) == ("approved", "consumed")
    assert (rejected["decision"], rejected["intervention_recommendation"]["resource_status"]) == ("rejected", "released")


# --- Sıralama -----------------------------------------------------------------


def test_sorting_puts_missing_values_last_and_is_stable(pg_client: TestClient, uid: str) -> None:
    probabilities = [0.5, 0.0, None, 0.9, 0.5]

    def set_probabilities(output: dict[str, Any]) -> None:
        for item, p in zip(output["subscribers"], probabilities):
            if p is None:
                item["churn"] = {"status": "failed", "error": "KeyError: 'gizli_sutun'"}
                item["intervention_recommendation"] = {
                    "has_recommendation": False, "rationale": "Risk hesaplanamadı.",
                    "selection_method": "legacy_risk_rule",
                }
            else:
                item["churn"]["churn_probability"] = p

    people = [
        dict(full_name="Zeynep", last_login_at="2026-12-05T10:00:00Z"),
        dict(full_name="Çiğdem", last_login_at="2026-12-06T10:00:00Z"),
        dict(full_name="Cem", last_login_at="", **NEVER_LOGGED_IN),
        dict(full_name="İlker", last_login_at="2026-12-07T10:00:00Z"),
        dict(full_name="Işık", last_login_at="2026-12-05T10:00:00Z"),
    ]
    analysis_id = analyze_altered(pg_client, uid, set_probabilities, *people)

    def ordered(sort: str) -> list[str]:
        return names(get_list(pg_client, analysis_id, sort=sort))

    assert ordered("risk_desc") == ["İlker", "Zeynep", "Işık", "Çiğdem", "Cem"]
    assert ordered("risk_asc") == ["Çiğdem", "Zeynep", "Işık", "İlker", "Cem"]
    assert ordered("name_asc") == ["Cem", "Çiğdem", "Işık", "İlker", "Zeynep"]
    assert ordered("last_login_desc") == ["İlker", "Çiğdem", "Zeynep", "Işık", "Cem"]


# --- Hatalar ------------------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    ["page_size=101", "page_size=0", "page=0", "page=x", "risk_level=yuksek", "sort=id",
     "decision=pending", "category=Belirlenemedi", "cancellation_intent=belki",
     "last_login_window=last90", "review_status=", "q=a%00b"],
)
def test_invalid_query_is_422(pg_client: TestClient, query: str) -> None:
    response = pg_client.get(f"/api/analyses/1/subscribers?{query}")
    assert_contract(response, "get", "/api/analyses/{analysis_id}/subscribers")
    assert (response.status_code, response.json()["code"]) == (422, "validation_error")


@pytest.mark.parametrize("status", ["pending", "running", "failed"])
def test_unfinished_analysis_is_409(
    pg_client: TestClient, pg_repo: PostgresSubscriberRepository, uid: str, status: str
) -> None:
    analysis_id = pending_run(pg_repo, uid, valid_line(f"{uid}1"))
    if status != "pending":
        pg_repo.analyses.mark_running(analysis_id)
    if status == "failed":
        pg_repo.analyses.mark_failed(analysis_id, "deneme")
    response = pg_client.get(f"/api/analyses/{analysis_id}/subscribers")
    assert_contract(response, "get", "/api/analyses/{analysis_id}/subscribers")
    assert (response.status_code, response.json()["code"]) == (409, "analysis_not_ready")


@pytest.mark.parametrize("missing", ["999999999", "9" * 40])
def test_unknown_ids_are_404(pg_client: TestClient, missing: str) -> None:
    for path, url, code in (
        ("/api/analyses/{analysis_id}/subscribers", f"/api/analyses/{missing}/subscribers", "analysis_not_found"),
        ("/api/results/{analysis_result_id}", f"/api/results/{missing}", "result_not_found"),
    ):
        response = pg_client.get(url)
        assert_contract(response, "get", path)
        assert (response.status_code, response.json()["code"]) == (404, code)


@pytest.mark.parametrize("bad", ["0", "-1", "abc"])
def test_malformed_result_id_is_422(pg_client: TestClient, bad: str) -> None:
    response = pg_client.get(f"/api/results/{bad}")
    assert (response.status_code, response.json()["code"]) == (422, "validation_error")


# --- Detay --------------------------------------------------------------------


def test_every_demo_result_matches_the_contract(pg_client: TestClient, uid: str) -> None:
    analysis_id = run_and_get(pg_client, prefixed(DEMO_CSV, uid))["analysis_id"]
    items = get_list(pg_client, analysis_id)["items"]
    assert len(items) == 18
    for item in items:
        detail = get_detail(pg_client, item["analysis_result_id"])
        assert {key: detail[key] for key in item} == item  # liste ile detay aynı bilgiyi verir


def test_detail_values(pg_client: TestClient, uid: str) -> None:
    person = dict(HIGH_RISK, full_name="Işık Şen", latest_support_message="Faturam yanlış; iptal edin.")
    analysis_id = analyze(pg_client, uid, person)
    item = get_list(pg_client, analysis_id)["items"][0]
    detail = get_detail(pg_client, item["analysis_result_id"])

    assert detail["subscriber_id"] == f"{uid}1"
    assert detail["last_login_at"] == "2026-12-03T15:00:00Z"
    assert detail["latest_support_message"] == "Faturam yanlış; iptal edin."
    assert detail["support_message_analysis"] == {
        "status": "Sınıflandırıldı", "category": "İptal Talebi", "cancellation_intent": True, "error": None,
    }
    assert (detail["payments_due_last_90d"], detail["late_payments_last_90d"]) == (3, 1)
    assert detail["loyalty"]["usage_continuity"]["summary"] == (
        "Son 30 günde 1 giriş / 18 dk (önceki 30 gün: 14 giriş, değişim: %-92.9)."
    )
    assert detail["loyalty"]["subscription_tenure"] == {"days": 272, "months": 8.9, "level": "Yerleşik"}
    assert detail["loyalty"]["payment_regularity"] == {"status": "Kısmen Düzenli", "score": 66.7}
    offer = detail["intervention_recommendation"]
    assert (offer["offer_code"], offer["is_current"], offer["resource_status"]) == (
        "vip_retention_bundle", True, "reserved",
    )


def test_failed_components_show_short_messages_without_technical_details(
    pg_client: TestClient, uid: str
) -> None:
    def break_all(output: dict[str, Any]) -> None:
        output["subscribers"][0].update(
            churn={"status": "failed", "error": "KeyError: 'gizli_sutun'"},
            loyalty={"status": "failed", "error": "C:/gizli/yol/loyalty.py"},
            support_message_analysis={"status": "Destek mesajı sınıflandırılamadı", "error": "gizli: CUDA"},
            intervention_recommendation={
                "has_recommendation": False, "rationale": "Analiz tamamlanamadığı için öneri üretilmedi.",
                "selection_method": "legacy_risk_rule",
            },
        )

    analysis_id = analyze_altered(
        pg_client, uid, break_all, dict(latest_support_message="Uygulama açılmıyor.")
    )
    item = get_list(pg_client, analysis_id)["items"][0]
    detail = get_detail(pg_client, item["analysis_result_id"])
    assert "gizli" not in str(detail)
    assert detail["churn"]["error"] == "Ayrılma riski hesaplanamadı."
    assert detail["loyalty"]["error"] == "Sadakat göstergeleri hesaplanamadı."
    assert detail["support_message_analysis"] == {
        "status": "Destek mesajı sınıflandırılamadı", "category": "Belirlenemedi",
        "cancellation_intent": None, "error": "Destek mesajı sınıflandırılamadı.",
    }
    assert detail["intervention_recommendation"] == {
        "has_recommendation": False, "rationale": "Analiz tamamlanamadığı için öneri üretilmedi.",
    }


def test_older_record_of_the_same_subscriber_explains_why_it_has_no_offer(
    pg_client: TestClient, uid: str
) -> None:
    lines = [valid_line(f"{uid}1", snapshot_date=day, **HIGH_RISK) for day in ("2026-12-08", "2026-12-07")]
    analysis_id = run_and_get(pg_client, build_csv(*lines))["analysis_id"]
    older = next(i for i in get_list(pg_client, analysis_id)["items"] if i["snapshot_date"] == "2026-12-07")
    assert get_detail(pg_client, older["analysis_result_id"])["intervention_recommendation"] == {
        "has_recommendation": False, "rationale": "Öneri yalnız abonenin en güncel kaydı için üretilir.",
    }


def test_superseded_offer_stays_readable_in_the_old_analysis(pg_client: TestClient, uid: str) -> None:
    first = analyze(pg_client, uid, HIGH_RISK)
    analyze(pg_client, uid, dict(LOW_RISK, snapshot_date="2026-12-08"))
    item = get_list(pg_client, first)["items"][0]
    offer = get_detail(pg_client, item["analysis_result_id"])["intervention_recommendation"]
    assert (offer["has_recommendation"], offer["is_current"], offer["resource_status"]) == (True, False, "released")


def test_reading_never_marks_a_result_as_reviewed(
    pg_client: TestClient, rows: Rows, uid: str  # noqa: F811
) -> None:
    analysis_id = analyze(pg_client, uid, HIGH_RISK)
    result_id = get_list(pg_client, analysis_id)["items"][0]["analysis_result_id"]
    assert [get_detail(pg_client, result_id)["review_status"] for _ in range(2)] == ["unreviewed"] * 2
    assert rows("SELECT 1 FROM analysis_result_reviews WHERE analysis_result_id = %s::bigint", result_id) == []
