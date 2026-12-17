"""Çok seçenekli müdahale optimizasyonu, değer/maliyet sıralaması, kısıt uç durumları ve Ar-Ge testleri."""

from __future__ import annotations

import csv
import itertools
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from ml.analyzer import SubscriberAnalyzer
from ml.churn_service import ChurnPredictor
from ml.interventions import (
    NO_INTERVENTION_MESSAGE,
    ScenarioConstraints,
    build_candidate_offers,
    recommend_batch,
)
from ml.laya_classifier import CLASSIFICATION_FAILED_STATUS, LayaSupportClassifier
from ml.loyalty import compute_loyalty_indicators
from ml.optimizer import (
    OptimizationProblem,
    audit_allocation_constraints,
    optimize_interventions,
    solve_cvar_utility,
    solve_nominal_milp,
    solve_robust_bertsimas_sim,
    solve_value_cost_greedy,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class _StubLayaAgent:
    def predict(self, state: dict[str, str], questions: dict[str, Any]) -> dict[str, Any]:
        body = state["body"].lower()
        if "iptal" in body or "kapat" in body:
            cat, intent = "İptal Talebi", 0.92
        elif "fatura" in body or "ödeme" in body or "çekim" in body:
            cat, intent = "Ödeme", 0.10
        elif "hata" in body or "çök" in body or "giriş" in body:
            cat, intent = "Teknik Sorun", 0.10
        else:
            cat, intent = "Diğer", 0.05
        return {
            "answers": {
                "category": {"choice": cat, "probabilities": {cat: 0.95}},
                "cancellation_intent": {"noul": intent},
            }
        }

    def predict_batch(self, states: list[dict[str, str]], questions: dict[str, Any], batch_size: int = 32) -> list[dict[str, Any]]:
        return [self.predict(s, questions) for s in states]


class _FailingLayaAgent:
    def predict(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simüle Laya bağlantı hatası")

    def predict_batch(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simüle Laya toplu hata")


def _make_item(
    sub_id: str = "OPT-1",
    plan: str = "Premium",
    churn_prob: float = 0.80,
    risk_level: str = "Yüksek",
    logins_last: int = 1,
    logins_prev: int = 14,
    late_90d: int = 2,
    due_90d: int = 3,
    msg_cat: str | None = "İptal Talebi",
    cancel_intent: str | None = "Evet",
    laya_status: str = "Sınıflandırıldı",
) -> dict[str, Any]:
    rec = {
        "subscriber_id": sub_id,
        "full_name": f"Abone {sub_id}",
        "snapshot_date": "2026-12-07",
        "last_login_at": "2026-11-25T10:00:00Z",
        "logins_last_30d": logins_last,
        "logins_prev_30d": logins_prev,
        "usage_minutes_last_30d": logins_last * 15,
        "subscription_started_at": "2026-03-01",
        "payments_due_last_90d": due_90d,
        "late_payments_last_90d": late_90d,
        "latest_support_message": "İptal etmek istiyorum" if msg_cat == "İptal Talebi" else "",
        "subscription_plan": plan,
    }
    churn = {
        "status": "completed",
        "churn_probability": churn_prob,
        "risk_level": risk_level,
        "risk_signals": [f"Risk ({risk_level})"],
        "primary_risk_signal": f"Risk ({risk_level})",
        "error": None,
    }
    loy = compute_loyalty_indicators(rec)
    if laya_status == "Sınıflandırıldı":
        laya = {
            "status": "Sınıflandırıldı",
            "category": msg_cat,
            "cancellation_intent": cancel_intent,
            "rationale": "Test sınıflandırma.",
            "laya_scores": None,
            "error": None,
        }
    elif laya_status == CLASSIFICATION_FAILED_STATUS:
        laya = LayaSupportClassifier.failure_result("Simüle hata")
    else:
        laya = LayaSupportClassifier.no_message_result()

    return {"record": rec, "churn": churn, "loyalty": loy, "laya": laya}


def test_budget_exhaustion_switches_to_zero_budget_alternatives() -> None:
    """Bütçe yalnızca 1 indirim için yeterli olduğunda sonraki abonede bütçesiz teklife geçilir."""
    items = [
        _make_item("B-1", plan="Premium", churn_prob=0.88, msg_cat=None, cancel_intent=None, laya_status="Destek mesajı yok", late_90d=2),
        _make_item("B-2", plan="Premium", churn_prob=0.82, msg_cat=None, cancel_intent=None, laya_status="Destek mesajı yok", late_90d=2),
    ]
    # Premium %20 indirim = 119.80 TL; 125 TL bütçe -> ikinciye bütçesiz esnek ödeme planı (0 TL, 1 slot) seçilebilmeli.
    cfg = ScenarioConstraints(max_budget_try=125.0, max_support_slots=2)
    recs, summary = optimize_interventions(items, constraints=cfg, selection_method="value_cost_greedy")

    assert summary["used_budget_try"] <= 125.0
    assert summary["used_support_slots"] <= 2
    assert summary["constraint_violations"] == 0
    assert recs[0]["has_recommendation"] and recs[1]["has_recommendation"]
    # Biri nakit bütçe harcarken diğeri 0 TL (flexible_payment_plan veya guided_reengagement) almalı.
    assert sorted(r["estimated_cost_try"] for r in recs)[0] == 0.0
    assert any(r["offer_code"] == "flexible_payment_plan" for r in recs)


def test_support_slot_exhaustion_switches_to_slot_free_offers() -> None:
    """Destek kapasitesi dolduğunda slot gerektirmeyen (örn. indirim) alternatifler seçilir."""
    items = [
        _make_item(f"S-{i}", plan="Premium", churn_prob=0.86, msg_cat="İptal Talebi", cancel_intent="Evet", late_90d=2)
        for i in range(4)
    ]
    cfg = ScenarioConstraints(max_budget_try=500.0, max_support_slots=1)
    recs, summary = optimize_interventions(items, constraints=cfg, selection_method="value_cost_greedy")

    assert summary["used_support_slots"] == 1
    assert summary["used_budget_try"] <= 500.0
    assert sum(r["support_slots_required"] for r in recs) == 1
    # Destek slotu dolduğu için bütçe kullanılarak slot gerektirmeyen indirim (%20 = 119.80 TL) atanmalı!
    slot_free_discounts = [
        r for r in recs if r["offer_code"] == "retention_discount" and r["support_slots_required"] == 0
    ]
    assert len(slot_free_discounts) >= 3
    assert summary["used_budget_try"] > 350.0


def test_budget_available_but_zero_support_slots() -> None:
    """Bütçe varken destek kapasitesi 0 ise yalnızca 0-slotlu teklifler seçilir, hiç slot kullanılmaz."""
    items = [
        _make_item(f"ZS-{i}", plan="Standard", churn_prob=0.78, msg_cat="Teknik Sorun", cancel_intent="Hayır", late_90d=0)
        for i in range(5)
    ]
    cfg = ScenarioConstraints(max_budget_try=1000.0, max_support_slots=0)
    recs, summary = optimize_interventions(items, constraints=cfg, selection_method="value_cost_greedy")

    assert summary["used_support_slots"] == 0
    assert summary["constraint_violations"] == 0
    assert all(r["support_slots_required"] == 0 for r in recs)
    assert any(r["offer_code"] == "retention_discount" for r in recs)


def test_support_slots_available_but_zero_budget() -> None:
    """Destek kapasitesi varken bütçe 0 TL ise yalnızca 0-TL bütçeli teklifler seçilir."""
    items = [
        _make_item("ZB-1", plan="Premium", churn_prob=0.85, msg_cat="Teknik Sorun", cancel_intent="Hayır", late_90d=0),
        _make_item("ZB-2", plan="Standard", churn_prob=0.84, msg_cat="Ödeme", cancel_intent="Hayır", late_90d=2),
    ]
    cfg = ScenarioConstraints(max_budget_try=0.0, max_support_slots=2)
    recs, summary = optimize_interventions(items, constraints=cfg, selection_method="value_cost_greedy")

    assert summary["used_budget_try"] == 0.0
    assert summary["used_support_slots"] == 2
    assert summary["constraint_violations"] == 0
    assert {recs[0]["offer_code"], recs[1]["offer_code"]} == {"technical_support_call", "flexible_payment_plan"}


def test_no_eligible_offer_returns_no_action() -> None:
    """Düşük riskli ve hiçbir sinyal taşımayan abone için müdahale üretilmez."""
    item = _make_item(
        "NOEL-1",
        plan="Premium",
        churn_prob=0.04,
        risk_level="Düşük",
        logins_last=22,
        logins_prev=18,
        late_90d=0,
        due_90d=3,
        msg_cat=None,
        cancel_intent=None,
        laya_status="Destek mesajı yok",
    )
    recs, summary = optimize_interventions([item], constraints=ScenarioConstraints())
    assert recs[0]["has_recommendation"] is False
    assert recs[0]["offer_code"] is None
    assert recs[0]["message"] == NO_INTERVENTION_MESSAGE
    assert recs[0]["evaluated_alternatives"] == []
    assert summary["no_eligible_offer_count"] == 1


def test_negative_net_benefit_offers_never_selected() -> None:
    """Tüm adayların beklenen net ekonomik faydası negatif veya sıfır ise müdahale seçilmez."""
    # Basic planda Orta risk = %16 civarı churn -> high ops/slot cost ile tüm teklifler negatif EV verecek senaryo
    item = _make_item(
        "NEG-1",
        plan="Basic",
        churn_prob=0.16,
        risk_level="Orta",
        logins_last=12,
        logins_prev=12,
        late_90d=0,
        due_90d=3,
        msg_cat=None,
        cancel_intent=None,
        laya_status="Destek mesajı yok",
    )
    cfg = ScenarioConstraints(
        max_budget_try=2500.0,
        max_support_slots=15,
        guided_reengagement_ops_cost_try=50.0,
        support_slot_opportunity_cost_try=200.0,
    )
    recs, summary = optimize_interventions([item], constraints=cfg, selection_method="value_cost_greedy")
    assert recs[0]["has_recommendation"] is False
    assert recs[0]["offer_code"] is None
    assert all(a["expected_net_benefit_try"] <= 0.0 for a in recs[0]["evaluated_alternatives"])
    assert all("Negatif veya sıfır beklenen net fayda" in a["elimination_reason"] for a in recs[0]["eliminated_alternatives"])
    assert summary["skipped_negative_net_benefit_count"] == 1


def test_single_offer_per_subscriber_and_hard_constraints_all_methods() -> None:
    """Tüm yöntemlerde (bütçe=0, slot=0, karma dar/geniş) kısıt ihlali ve çift teklif oluşmaz."""
    items = [
        _make_item("ALL-1", plan="Premium", churn_prob=0.88, msg_cat="İptal Talebi", cancel_intent="Evet", late_90d=2),
        _make_item("ALL-2", plan="Standard", churn_prob=0.72, msg_cat="Teknik Sorun", cancel_intent="Hayır", late_90d=0),
        _make_item("ALL-3", plan="Basic", churn_prob=0.65, risk_level="Yüksek", msg_cat="Ödeme", cancel_intent="Hayır", late_90d=1),
        _make_item("ALL-4", plan="Premium", churn_prob=0.42, risk_level="Orta", msg_cat=None, cancel_intent=None, laya_status="Destek mesajı yok", late_90d=0),
    ]
    for method in ("value_cost_greedy", "legacy_risk_rule", "risk_priority_multi_offer", "nominal_milp"):
        for max_b, max_s in ((0.0, 0), (0.0, 2), (100.0, 0), (150.0, 1), (1000.0, 5)):
            cfg = ScenarioConstraints(max_budget_try=max_b, max_support_slots=max_s)
            recs, summary = optimize_interventions(items, constraints=cfg, selection_method=method)
            assert len(recs) == len(items)
            assert summary["used_budget_try"] <= max_b + 1e-6
            assert summary["used_support_slots"] <= max_s
            assert summary["constraint_violations"] == 0
            for r in recs:
                sel_count = sum(1 for a in r["evaluated_alternatives"] if a["selected"])
                assert sel_count <= 1


def test_invalid_subscription_plan_rejected_not_priced_199() -> None:
    """Tanınmayan paket sessizce 199 TL sayılmaz; geçersiz paket hatasıyla reddedilir."""
    cfg = ScenarioConstraints()
    # Doğrudan build_candidate_offers ve recommend_batch çağrılarında loyalty tamamlanmış olsa dahi
    # tanınmayan paket reddedilmeli (199 TL varsayımı uygulanmamalıdır).
    valid_loy = compute_loyalty_indicators(_make_item("VP-1", plan="Basic")["record"])
    bad_item = _make_item("BADP-1", plan="Basic", churn_prob=0.85, risk_level="Yüksek")
    bad_item["record"]["subscription_plan"] = "Enterprise"
    bad_item["loyalty"] = valid_loy

    bundle = build_candidate_offers(
        record=bad_item["record"],
        churn_result=bad_item["churn"],
        loyalty_result=bad_item["loyalty"],
        laya_result=bad_item["laya"],
        constraints=cfg,
    )
    assert bundle["status"] == "invalid"
    assert "Enterprise" in bundle["invalid_reason"]
    assert bundle["candidates"] == []

    recs, _ = recommend_batch([bad_item], constraints=cfg, selection_method="value_cost_greedy")
    assert recs[0]["has_recommendation"] is False
    assert recs[0]["offer_code"] is None
    assert "Enterprise" in recs[0]["rationale"]

    analyzer = SubscriberAnalyzer(laya_classifier=LayaSupportClassifier(agent=_StubLayaAgent()), use_laya=True)
    out = analyzer.analyze_subscriber(dict(bad_item["record"]))
    assert out["churn"]["status"] == "failed"
    assert out["loyalty"]["status"] == "failed"
    assert out["intervention_recommendation"]["has_recommendation"] is False


def test_laya_failure_and_missing_risk_or_loyalty_data() -> None:
    """Laya çöktüğünde yapılandırılmış sinyallerle öneri sürerken, risk/sadakat hatası öneriyi durdurur."""
    laya_fail_item = _make_item(
        "LF-1",
        plan="Premium",
        churn_prob=0.82,
        risk_level="Yüksek",
        late_90d=2,
        msg_cat=None,
        cancel_intent=None,
        laya_status=CLASSIFICATION_FAILED_STATUS,
    )
    recs_lf, summary_lf = optimize_interventions([laya_fail_item], constraints=ScenarioConstraints())
    assert recs_lf[0]["has_recommendation"] is True
    assert recs_lf[0]["constraint_applied"] is False
    assert summary_lf["constraint_violations"] == 0

    missing_risk = _make_item("MR-1")
    missing_risk["churn"] = {"status": "failed", "churn_probability": None, "risk_level": None, "risk_signals": []}
    missing_loy = _make_item("ML-1")
    missing_loy["loyalty"] = {"status": "failed", "combined_loyalty_score": None}
    recs_err, _ = optimize_interventions([missing_risk, missing_loy], constraints=ScenarioConstraints())
    assert recs_err[0]["has_recommendation"] is False and recs_err[0]["offer_code"] is None
    assert recs_err[1]["has_recommendation"] is False and recs_err[1]["offer_code"] is None


def test_zero_cost_and_slot_only_offers_no_division_by_zero() -> None:
    """Sıfır maliyetli ve yalnızca destek slotu tüketen teklifler sıfıra bölme hatası olmadan seçilir."""
    problem = OptimizationProblem(
        n_customers=2,
        n_vars=3,
        var_customer=np.array([0, 0, 1], dtype=int),
        var_offer_code=("guided_reengagement", "technical_support_call", "flexible_payment_plan"),
        budget_cost=np.array([0.0, 0.0, 0.0], dtype=float),
        support_slots=np.array([0, 1, 1], dtype=int),
        total_econ_cost=np.array([2.0, 49.0, 49.0], dtype=float),
        nominal_utility=np.array([20.0, 140.0, 95.0], dtype=float),
        customer_vars=((0, 1), (2,)),
    )
    out = solve_value_cost_greedy(problem, max_budget=0.0, max_slots=1)
    audit = audit_allocation_constraints(out.chosen_vars, problem, max_budget=0.0, max_slots=1)
    assert audit["total_violations"] == 0
    # Customer 0'da 140 - 20 = +120 kazanç / 1 slot > Customer 1'deki 95 / 1 slot => c0 slot alır, bütçe 0 kalır.
    assert out.chosen_vars[1] == 1 and out.chosen_vars[2] == 0


def test_value_cost_outperforms_legacy_and_uses_higher_budget_on_1000_subscribers() -> None:
    """1.000 abonelik gerçek demo CSV üzerinde value_cost_greedy hem legacy'den üstündür hem 5.000 TL bütçeyi kullanır."""
    csv_path = PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv"
    with csv_path.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    predictor = ChurnPredictor()
    churns = predictor.predict_batch(rows)
    loyalties = [compute_loyalty_indicators(r) for r in rows]
    layas = LayaSupportClassifier(agent=_StubLayaAgent()).classify_batch([r.get("latest_support_message") for r in rows])
    items = [{"record": r, "churn": c, "loyalty": l, "laya": m} for r, c, l, m in zip(rows, churns, loyalties, layas)]

    _, leg_2500 = recommend_batch(items, ScenarioConstraints(max_budget_try=2500.0, max_support_slots=15), selection_method="legacy_risk_rule")
    _, vc_2500 = recommend_batch(items, ScenarioConstraints(max_budget_try=2500.0, max_support_slots=15), selection_method="value_cost_greedy")
    _, leg_5000 = recommend_batch(items, ScenarioConstraints(max_budget_try=5000.0, max_support_slots=15), selection_method="legacy_risk_rule")
    _, vc_5000 = recommend_batch(items, ScenarioConstraints(max_budget_try=5000.0, max_support_slots=15), selection_method="value_cost_greedy")

    assert vc_2500["used_budget_try"] > leg_2500["used_budget_try"]
    assert vc_2500["total_expected_net_benefit_try"] > leg_2500["total_expected_net_benefit_try"]
    assert vc_5000["used_budget_try"] > vc_2500["used_budget_try"]
    assert leg_5000["used_budget_try"] == pytest.approx(leg_2500["used_budget_try"], abs=1e-2)


def test_expanded_api_json_contract_fields() -> None:
    """API için genişletilen tüm müdahale çıktı alanlarının eksiksiz döndüğünü doğrular."""
    items = [
        _make_item("API-1", plan="Premium", churn_prob=0.86, msg_cat="İptal Talebi", cancel_intent="Evet", late_90d=2),
        _make_item("API-2", plan="Standard", churn_prob=0.78, msg_cat="Teknik Sorun", cancel_intent="Hayır", late_90d=0),
    ]
    recs, summary = optimize_interventions(
        items,
        constraints=ScenarioConstraints(max_budget_try=100.0, max_support_slots=1),
        selection_method="value_cost_greedy",
    )
    required_keys = {
        "has_recommendation",
        "offer_code",
        "offer_title",
        "estimated_cost_try",
        "support_slots_required",
        "support_opportunity_cost_try",
        "total_economic_cost_try",
        "expected_net_benefit_try",
        "subscriber_economic_value_try",
        "based_on_signals",
        "rationale",
        "selection_method",
        "constraint_applied",
        "constraint_impact",
        "evaluated_alternatives",
        "eliminated_alternatives",
        "message",
    }
    for rec in recs:
        assert required_keys.issubset(rec.keys())
        assert rec["selection_method"] == "value_cost_greedy"
        assert len(rec["evaluated_alternatives"]) >= 2
        for elim in rec["eliminated_alternatives"]:
            assert "elimination_reason" in elim and elim["elimination_reason"]

    assert any(r["constraint_applied"] and r["constraint_impact"] for r in recs)
    assert summary["selection_method"] == "value_cost_greedy"
    assert "total_expected_net_benefit_try" in summary


def test_milp_robust_cvar_match_bruteforce_on_small_instance() -> None:
    """Nominal MILP, Robust Bertsimas-Sim ve CVaR çözücülerinin küçük problemde tam optimumu bulduğunu doğrular."""
    # Çok seçenekli küçük problem (3 müşteri × 2 teklif) -> brute-force ile birebir karşılaştır
    problem = OptimizationProblem(
        n_customers=3,
        n_vars=6,
        var_customer=np.array([0, 0, 1, 1, 2, 2], dtype=int),
        var_offer_code=("guided_reengagement", "vip_retention_bundle") * 3,
        budget_cost=np.array([0.0, 90.0, 0.0, 60.0, 0.0, 40.0], dtype=float),
        support_slots=np.array([0, 1, 0, 1, 0, 0], dtype=int),
        total_econ_cost=np.array([2.0, 139.0, 2.0, 109.0, 2.0, 42.0], dtype=float),
        nominal_utility=np.array([15.0, 180.0, 12.0, 130.0, 10.0, 95.0], dtype=float),
        customer_vars=((0, 1), (2, 3), (4, 5)),
    )
    max_b, max_s = 130.0, 1

    # Brute force nominal
    bf_nom = 0.0
    for choices in itertools.product([-1, 0, 1], repeat=3):
        x = np.zeros(6, dtype=int)
        for ci, off in enumerate(choices):
            if off >= 0:
                x[2 * ci + off] = 1
        if problem.budget_cost @ x <= max_b + 1e-9 and problem.support_slots @ x <= max_s:
            bf_nom = max(bf_nom, float(problem.nominal_utility @ x))

    nom_res = solve_nominal_milp(problem, max_budget=max_b, max_slots=max_s, mip_rel_gap=0.0)
    assert nom_res.solver_status == "OPTIMAL"
    assert nom_res.objective_value == pytest.approx(bf_nom, abs=1e-5)

    # Bilinen Bertsimas-Sim Teorem 3 karşı örneği (tam optimum = 24.0)
    b5_prob = OptimizationProblem(
        n_customers=6,
        n_vars=6,
        var_customer=np.arange(6, dtype=int),
        var_offer_code=("retention_discount",) * 6,
        budget_cost=np.array([3.0, 4.0, 8.0, 3.0, 7.0, 2.0], dtype=float),
        support_slots=np.zeros(6, dtype=int),
        total_econ_cost=np.array([3.0, 4.0, 8.0, 3.0, 7.0, 2.0], dtype=float),
        nominal_utility=np.array([6.0, 23.0, 11.0, 8.0, 10.0, 5.0], dtype=float),
        customer_vars=tuple((i,) for i in range(6)),
    )
    d_ce = np.array([11.0, 13.0, 0.0, 8.0, 5.0, 10.0], dtype=float)
    b5_res = solve_robust_bertsimas_sim(b5_prob, b5_prob.nominal_utility, d_ce, max_budget=17.0, max_slots=0, gamma=2.0, mip_rel_gap=0.0)
    assert b5_res.solver_status == "OPTIMAL"
    assert b5_res.objective_value == pytest.approx(24.0, abs=1e-5)

    # CVaR brute force (3 senaryo)
    U_plan = np.array(
        [
            [15.0, 180.0, 12.0, 130.0, 10.0, 95.0],
            [10.0, 90.0, 8.0, 120.0, 9.0, 40.0],
            [12.0, 40.0, 11.0, 105.0, 10.0, 85.0],
        ],
        dtype=float,
    )
    bf_cvar = -1e9
    for choices in itertools.product([-1, 0, 1], repeat=3):
        x = np.zeros(6, dtype=int)
        for ci, off in enumerate(choices):
            if off >= 0:
                x[2 * ci + off] = 1
        if problem.budget_cost @ x <= max_b + 1e-9 and problem.support_slots @ x <= max_s:
            su = U_plan @ x
            val = 0.75 * float(np.mean(su)) + 0.25 * float(np.min(su))
            bf_cvar = max(bf_cvar, val)

    cvar_res = solve_cvar_utility(problem, U_plan, max_budget=max_b, max_slots=max_s, alpha_tail=1.0 / 3.0, cvar_weight=0.25, mip_rel_gap=0.0)
    assert cvar_res.solver_status == "OPTIMAL"
    assert cvar_res.objective_value == pytest.approx(bf_cvar, abs=1e-5)


def test_optimization_benchmark_artifact_valid() -> None:
    """Ar-Ge karşılaştırma çıktısının 5 yöntemi, Normal/Olumsuz ayrımını ve 0 kısıt ihlalini doğrulaması."""
    bench_path = PROJECT_ROOT / "ml" / "artifacts" / "optimization_benchmark.json"
    data = json.loads(bench_path.read_text(encoding="utf-8"))

    expected_methods = {
        "B1_LegacyRiskRule",
        "B3_ValueCostGreedy",
        "B4_NominalMILP",
        "B5_RobustBertsimasSim",
        "B6_CVaRUtility",
    }
    required_metrics = {
        "total_expected_net_benefit_try",
        "used_budget_try",
        "remaining_budget_try",
        "used_support_slots",
        "remaining_support_slots",
        "mean_decision_regret_try",
        "cvar10_tail_regret_try",
        "median_runtime_ms",
        "constraint_violations",
    }

    for section_key in ("normal_scenario_S1", "adverse_scenarios_S2_to_S8"):
        sec = data[section_key]
        assert expected_methods.issubset(sec.keys())
        for m in expected_methods:
            assert required_metrics.issubset(sec[m].keys())
            assert sec[m]["constraint_violations"] == 0

    assert data["normal_scenario_S1"]["B3_ValueCostGreedy"]["total_expected_net_benefit_try"] > data["normal_scenario_S1"]["B1_LegacyRiskRule"]["total_expected_net_benefit_try"]
