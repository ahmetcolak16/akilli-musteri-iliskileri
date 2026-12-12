"""İkinci Teslim (feat/ml-analysis) doğrulama testleri:
6 model karşılaştırması, Laya değerlendirmesi, sadakat göstergeleri ve müdahale kuralları (NFR-018).
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest

from ml.analyzer import SubscriberAnalyzer
from ml.churn_service import ChurnPredictor
from ml.interventions import NO_INTERVENTION_MESSAGE, ScenarioConstraints
from ml.laya_classifier import (
    CLASSIFICATION_FAILED_STATUS,
    NO_MESSAGE_STATUS,
    UNDETERMINED_VALUE,
    LayaSupportClassifier,
)
from ml.loyalty import compute_loyalty_indicators
from ml.schema import LABEL_COLUMN
from ml.train_churn import train_and_evaluate

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session", autouse=True)
def _ensure_churn_model_exists() -> None:
    model_path = PROJECT_ROOT / "ml" / "artifacts" / "churn_model.joblib"
    if not model_path.exists():
        train_and_evaluate()


class _FakeLayaAgent:
    """Hızlı birim testleri için deterministik sahte Laya ajanı."""

    def predict(self, state: dict[str, str], questions: dict[str, Any]) -> dict[str, Any]:
        body = state["body"].lower()
        if "iptal" in body or "kapat" in body or "sonlandır" in body:
            cat = "İptal Talebi"
            intent_p = 0.92
        elif "fatura" in body or "çekim" in body or "ödeme" in body:
            cat = "Ödeme"
            intent_p = 0.10
        elif "hata" in body or "çök" in body or "giriş" in body:
            cat = "Teknik Sorun"
            intent_p = 0.12
        else:
            cat = "Diğer"
            intent_p = 0.05
        return {
            "answers": {
                "category": {"choice": cat, "probabilities": {cat: 0.95}},
                "cancellation_intent": {"noul": intent_p},
            }
        }

    def predict_batch(
        self, states: list[dict[str, str]], questions: dict[str, Any], batch_size: int = 16
    ) -> list[dict[str, Any]]:
        return [self.predict(s, questions) for s in states]


class _BrokenLayaAgent:
    def predict(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Laya inference crashed")

    def predict_batch(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Laya batch inference crashed")


def _sample_record(**overrides: Any) -> dict[str, Any]:
    base = {
        "subscriber_id": "TST-001",
        "full_name": "Test Abone",
        "snapshot_date": "2026-12-07",
        "last_login_at": "2026-12-05T10:00:00Z",
        "logins_last_30d": 12,
        "logins_prev_30d": 14,
        "usage_minutes_last_30d": 240,
        "subscription_started_at": "2025-12-01",
        "payments_due_last_90d": 3,
        "late_payments_last_90d": 0,
        "latest_support_message": "",
        "subscription_plan": "Standard",
    }
    base.update(overrides)
    return base


def test_six_model_comparison_tuning_and_nfr016_passed() -> None:
    meta_path = PROJECT_ROOT / "ml" / "artifacts" / "churn_model_metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    assert meta["held_out_test_metrics"]["roc_auc"] >= 0.75
    assert meta["held_out_test_metrics"]["nfr_016_passed"] is True
    assert len(meta["model_comparison_validation"]) == 6
    assert len(meta["top2_candidates"]) == 2
    assert len(meta["hyperparameter_tuning"]) == 2


def test_churn_zero_leakage_and_uniform_thresholds() -> None:
    predictor = ChurnPredictor()

    rec_a = _sample_record(subscriber_id="SUB-A", full_name="Ali Kaya", latest_support_message="")
    rec_b = _sample_record(
        subscriber_id="SUB-B",
        full_name="Veli Demir",
        latest_support_message="Aboneliğimi hemen iptal etmek istiyorum!",
    )

    out_a = predictor.predict_one(rec_a)
    out_b = predictor.predict_one(rec_b)

    assert out_a["status"] == "completed"
    assert out_a["churn_probability"] == out_b["churn_probability"]
    assert out_a["risk_level"] == out_b["risk_level"]

    low_max = float(predictor.thresholds["low_max"])
    med_max = float(predictor.thresholds["medium_max"])
    assert predictor.classify_risk_level(low_max - 0.01) == "Düşük"
    assert predictor.classify_risk_level(low_max) == "Orta"
    assert predictor.classify_risk_level(med_max) == "Yüksek"


def test_churn_failure_does_not_fabricate_score() -> None:
    predictor = ChurnPredictor()
    bad_rec = _sample_record(payments_due_last_90d=2, late_payments_last_90d=5)
    out = predictor.predict_one(bad_rec)

    assert out["status"] == "failed"
    assert out["churn_probability"] is None
    assert out["risk_level"] is None
    assert out["error"]


def test_loyalty_three_indicators_zero_payment_and_resubscription_tenure() -> None:
    rec = _sample_record(payments_due_last_90d=0, late_payments_last_90d=0)
    loy = compute_loyalty_indicators(rec)

    assert "usage_continuity" in loy
    assert "subscription_tenure" in loy
    assert "payment_regularity" in loy
    assert loy["payment_regularity"]["has_data"] is False
    assert loy["payment_regularity"]["status"] == "Veri yok"
    assert loy["payment_regularity"]["score"] is None
    assert loy["combined_loyalty_score"] is not None
    assert pytest.approx(sum(loy["scenario_weights_used"].values()), abs=1e-3) == 1.0

    # Yeniden abone olan müşteride abonelik süresi mevcut kesintisiz dönemin başlangıcından hesaplanır
    train_path = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"
    with train_path.open("r", encoding="utf-8") as f:
        by_sub: dict[str, list[dict[str, str]]] = {}
        for r in csv.DictReader(f):
            by_sub.setdefault(r["subscriber_id"], []).append(r)

    resub_pair = next(
        snaps
        for snaps in by_sub.values()
        if len(snaps) == 2 and snaps[0]["subscription_started_at"] != snaps[1]["subscription_started_at"]
    )
    resub_pair = sorted(resub_pair, key=lambda x: x["snapshot_date"])
    loy_p2 = compute_loyalty_indicators(resub_pair[1])
    assert loy_p2["subscription_tenure"]["days"] < 60
    assert loy_p2["subscription_tenure"]["level"] == "Yeni"


def test_laya_no_message_and_failure_isolation() -> None:
    rec_no_msg = _sample_record(latest_support_message="")
    analyzer_ok = SubscriberAnalyzer(
        laya_classifier=LayaSupportClassifier(agent=_FakeLayaAgent()),
        use_laya=True,
    )
    res_no_msg = analyzer_ok.analyze_subscriber(rec_no_msg)
    assert res_no_msg["support_message_analysis"]["status"] == NO_MESSAGE_STATUS
    assert res_no_msg["support_message_analysis"]["category"] is None
    assert res_no_msg["churn"]["status"] == "completed"

    rec_with_msg = _sample_record(latest_support_message="Uygulama sürekli çöküyor!")
    analyzer_broken = SubscriberAnalyzer(
        laya_classifier=LayaSupportClassifier(agent=_BrokenLayaAgent()),
        use_laya=True,
    )
    res_broken = analyzer_broken.analyze_subscriber(rec_with_msg)
    assert res_broken["support_message_analysis"]["status"] == CLASSIFICATION_FAILED_STATUS
    assert res_broken["support_message_analysis"]["category"] == UNDETERMINED_VALUE
    assert res_broken["support_message_analysis"]["cancellation_intent"] == UNDETERMINED_VALUE
    assert res_broken["churn"]["status"] == "completed"
    assert res_broken["loyalty"]["combined_loyalty_score"] is not None


def test_laya_evaluation_artifact_meets_nfr020() -> None:
    eval_path = PROJECT_ROOT / "ml" / "artifacts" / "laya_evaluation.json"
    eval_data = json.loads(eval_path.read_text(encoding="utf-8"))

    assert eval_data["eval_count"] >= 100
    assert eval_data["category_metrics"]["macro_f1"] >= 0.70
    assert eval_data["category_metrics"]["nfr_020_passed"] is True


def test_intervention_rules_budget_and_low_risk_none() -> None:
    analyzer = SubscriberAnalyzer(
        laya_classifier=LayaSupportClassifier(agent=_FakeLayaAgent()),
        use_laya=True,
        constraints=ScenarioConstraints(max_budget_try=100.0, max_support_slots=1),
    )

    low_risk_rec = _sample_record(
        subscriber_id="LOW-1",
        logins_last_30d=25,
        logins_prev_30d=20,
        usage_minutes_last_30d=600,
        subscription_started_at="2024-05-01",
        payments_due_last_90d=3,
        late_payments_last_90d=0,
        latest_support_message="",
        subscription_plan="Premium",
    )
    high_risk_1 = _sample_record(
        subscriber_id="HIGH-1",
        last_login_at="",
        logins_last_30d=0,
        logins_prev_30d=15,
        usage_minutes_last_30d=0,
        payments_due_last_90d=3,
        late_payments_last_90d=2,
        latest_support_message="Aboneliğimi iptal etmek istiyorum.",
        subscription_plan="Premium",
    )
    high_risk_2 = _sample_record(
        subscriber_id="HIGH-2",
        last_login_at="",
        logins_last_30d=0,
        logins_prev_30d=12,
        usage_minutes_last_30d=0,
        payments_due_last_90d=3,
        late_payments_last_90d=2,
        latest_support_message="Üyeliğimi kapatın.",
        subscription_plan="Premium",
    )

    out = analyzer.analyze_batch([low_risk_rec, high_risk_1, high_risk_2])
    subs = {s["subscriber_id"]: s for s in out["subscribers"]}

    assert subs["LOW-1"]["intervention_recommendation"]["has_recommendation"] is False
    assert subs["LOW-1"]["intervention_recommendation"]["message"] == NO_INTERVENTION_MESSAGE

    budget_info = out["summary"]["budget_and_capacity"]
    assert budget_info["used_budget_try"] <= 100.0
    assert budget_info["used_support_slots"] <= 1
    assert budget_info["downgraded_due_to_constraints"] >= 1


def test_demo_intervention_outcomes_separate_from_training_label() -> None:
    outcomes_path = PROJECT_ROOT / "data" / "examples" / "demo_intervention_outcomes.json"
    data = json.loads(outcomes_path.read_text(encoding="utf-8"))
    records = data["records"]

    assert "scenario_settings" in data
    assert data["scenario_settings"]["followup_window_days"] > 0

    outcomes = {r["scenario_outcome"] for r in records}
    assert outcomes == {"Geri döndü", "Dönmedi", "Sonuç bekliyor"}

    by_offer: dict[str, set[str]] = {}
    for r in records:
        assert LABEL_COLUMN not in r
        assert r["officer_decision"] in {"Onaylandı", "Reddedildi", "Beklemede"}
        by_offer.setdefault(r["offer_type"], set()).add(r["scenario_outcome"])

    assert any(len(vals) >= 2 for vals in by_offer.values())
    assert any(r.get("resubscribed_in_followup") is True and r["scenario_outcome"] == "Geri döndü" for r in records)
