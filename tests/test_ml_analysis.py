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
from ml.interventions import NO_INTERVENTION_MESSAGE, ScenarioConstraints, recommend_batch
from ml.laya_classifier import (
    CLASSIFICATION_FAILED_STATUS,
    CLASSIFIED_STATUS,
    NO_MESSAGE_STATUS,
    UNDETERMINED_VALUE,
    LayaSupportClassifier,
)
from ml.loyalty import compute_loyalty_indicators, compute_payment_regularity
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
        probs = {c: (0.95 if c == cat else 0.05) for c in ("Ödeme", "Teknik Sorun", "İptal Talebi", "Diğer")}
        return {
            "answers": {
                "category": {"choice": cat, "probabilities": probs},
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
    assert meta["selected_model"]["val_roc_auc"] >= 0.89
    assert meta["selected_model"]["val_brier"] <= 0.12
    assert meta["selected_model"]["selection_rationale"]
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
    assert eval_data["category_metrics"]["per_class"]["Ödeme"]["recall"] >= 0.70

    holdout = eval_data["holdout_evaluation"]
    assert holdout["eval_count"] >= 100
    assert holdout["category_metrics"]["macro_f1"] >= 0.70
    assert holdout["category_metrics"]["nfr_020_passed"] is True
    assert holdout["category_metrics"]["per_class"]["Ödeme"]["recall"] >= 0.60

    eval_csv = PROJECT_ROOT / "data" / "eval" / "support_messages_eval.csv"
    holdout_csv = PROJECT_ROOT / "data" / "eval" / "support_messages_holdout_eval.csv"
    with eval_csv.open("r", encoding="utf-8") as f1, holdout_csv.open("r", encoding="utf-8") as f2:
        primary_texts = {r["message_text"].strip() for r in csv.DictReader(f1)}
        holdout_texts = {r["message_text"].strip() for r in csv.DictReader(f2)}
    assert primary_texts.isdisjoint(holdout_texts)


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
    assert data["scenario_settings"]["configurable"] is True
    assert data["scenario_settings"]["followup_window_start_rule"] is None
    assert data["scenario_settings"]["followup_window_days"] is None

    constraints = ScenarioConstraints()
    assert constraints.followup_window_start_rule is None
    assert constraints.followup_window_days is None

    outcomes = {r["scenario_outcome"] for r in records}
    assert outcomes == {"Geri döndü", "Dönmedi", "Sonuç bekliyor"}

    by_offer: dict[str, set[str]] = {}
    for r in records:
        assert LABEL_COLUMN not in r
        assert "followup_7d_logins" not in r
        assert "followup_window_logins" in r
        assert r["officer_decision"] in {"Onaylandı", "Reddedildi", "Beklemede"}
        by_offer.setdefault(r["offer_type"], set()).add(r["scenario_outcome"])

    assert any(len(vals) >= 2 for vals in by_offer.values())
    assert any(r.get("resubscribed_in_followup") is True and r["scenario_outcome"] == "Geri döndü" for r in records)


def test_loyalty_rejects_invalid_payment_data() -> None:
    with pytest.raises(ValueError):
        compute_payment_regularity(3, 99)
    with pytest.raises(ValueError):
        compute_payment_regularity(-1, 0)

    bad_rec = _sample_record(payments_due_last_90d=3, late_payments_last_90d=99)
    loy = compute_loyalty_indicators(bad_rec)
    assert loy["status"] == "failed"
    assert loy["combined_loyalty_score"] is None
    assert loy["payment_regularity"] is None

    analyzer = SubscriberAnalyzer(
        laya_classifier=LayaSupportClassifier(agent=_FakeLayaAgent()),
        use_laya=True,
    )
    res = analyzer.analyze_subscriber(bad_rec)
    assert res["churn"]["status"] == "failed"
    assert res["loyalty"]["status"] == "failed"
    assert res["intervention_recommendation"]["has_recommendation"] is False


def test_intervention_rationales_cite_only_detected_signals() -> None:
    rec_stable = _sample_record(
        subscriber_id="SIG-1",
        logins_last_30d=12,
        logins_prev_30d=12,
        usage_minutes_last_30d=250,
        payments_due_last_90d=3,
        late_payments_last_90d=0,
    )
    loy_stable = compute_loyalty_indicators(rec_stable)

    # 1) Yüksek risk ama iptal niyeti/mesajı ve teknik/ödeme sorunu yok -> "iptal" kelimesi geçmemeli
    recs, _ = recommend_batch(
        [
            {
                "record": rec_stable,
                "churn": {"status": "completed", "risk_level": "Yüksek", "churn_probability": 0.72, "risk_signals": ["Yüksek risk örneği"]},
                "loyalty": loy_stable,
                "laya": LayaSupportClassifier.no_message_result(),
            },
            # 2) Orta risk, kullanım düşüşü yok -> "kullanım düşüşü" geçmemeli
            {
                "record": rec_stable,
                "churn": {"status": "completed", "risk_level": "Orta", "churn_probability": 0.35, "risk_signals": ["Orta risk örneği"]},
                "loyalty": loy_stable,
                "laya": LayaSupportClassifier.no_message_result(),
            },
            # 3) Ödeme mesajı var ama late_payments_last_90d == 0 -> "ödeme gecikmesi" geçmemeli
            {
                "record": rec_stable,
                "churn": {"status": "completed", "risk_level": "Orta", "churn_probability": 0.35, "risk_signals": ["Ödeme mesajı"]},
                "loyalty": loy_stable,
                "laya": {
                    "status": CLASSIFIED_STATUS,
                    "category": "Ödeme",
                    "cancellation_intent": "Hayır",
                    "rationale": "Ödeme mesajı.",
                    "laya_scores": None,
                    "error": None,
                },
            },
        ]
    )

    assert "iptal" not in recs[0]["rationale"].lower()
    assert "kullanım düşüşü" not in recs[1]["rationale"].lower()
    assert "iptal" not in recs[1]["rationale"].lower()
    assert "ödeme gecikmesi" not in recs[2]["rationale"].lower()


class _ShortBatchLayaAgent(_FakeLayaAgent):
    """Toplu çağrıda eksik sonuç döndüren ve belirli bir mesajda tekil hata veren sahte ajan."""

    def predict(self, state: dict[str, str], questions: dict[str, Any]) -> dict[str, Any]:
        if "patlat" in state["body"].lower():
            raise RuntimeError("Tekil mesaj işleme hatası")
        return super().predict(state, questions)

    def predict_batch(
        self, states: list[dict[str, str]], questions: dict[str, Any], batch_size: int = 16
    ) -> list[dict[str, Any]]:
        # Kasıtlı olarak eksik sayıda sonuç döndürür (yalnızca ilk öğe).
        return [super(_ShortBatchLayaAgent, self).predict(states[0], questions)]


def test_laya_short_batch_fallback_preserves_alignment() -> None:
    clf = LayaSupportClassifier(agent=_ShortBatchLayaAgent())
    texts = [
        "",
        "Faturamda çift çekim görünüyor.",
        "Bu mesajı patlat lütfen hata alıyorum.",
        "Uygulama açılırken çöküyor.",
        "Faturamda çift çekim görünüyor.",
    ]
    outs = clf.classify_batch(texts)

    assert len(outs) == len(texts)
    assert outs[0]["status"] == NO_MESSAGE_STATUS
    assert outs[1]["status"] == CLASSIFIED_STATUS
    assert outs[1]["category"] == "Ödeme"
    assert outs[2]["status"] == CLASSIFICATION_FAILED_STATUS
    assert outs[3]["status"] == CLASSIFIED_STATUS
    assert outs[3]["category"] == "Teknik Sorun"
    assert outs[4]["status"] == CLASSIFIED_STATUS
    assert outs[4]["category"] == "Ödeme"


def test_sample_outputs_consistency_and_diverse_benchmark() -> None:
    bundle_path = PROJECT_ROOT / "ml" / "artifacts" / "sample_outputs.json"
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    examples = bundle["demo_small_examples"]

    high_ex = examples["high_risk_with_cancel_message"]
    assert high_ex["churn"]["risk_level"] == "Yüksek"
    assert high_ex["support_message_analysis"]["cancellation_intent"] == "Evet"

    assert examples["medium_risk_subscriber"]["churn"]["risk_level"] == "Orta"
    assert examples["low_risk_no_intervention"]["churn"]["risk_level"] == "Düşük"
    assert examples["low_risk_no_intervention"]["intervention_recommendation"]["has_recommendation"] is False

    invalid_ex = examples["simulated_invalid_payment_failure"]
    assert invalid_ex["churn"]["status"] == "failed"
    assert invalid_ex["loyalty"]["status"] == "failed"
    assert invalid_ex["loyalty"]["combined_loyalty_score"] is None

    assert bundle["batch_1000_benchmark"]["nfr_002_passed"] is True
    diverse_bench = bundle["batch_1000_diverse_benchmark"]
    assert diverse_bench["unique_non_empty_messages"] >= 200
    assert diverse_bench["optimizer_solve_ms"] <= 1000.0
    assert diverse_bench["run_count"] >= 3
    assert len(diverse_bench["run_elapsed_secs"]) >= 3
    assert diverse_bench["median_elapsed_sec"] > 0.0
    assert diverse_bench["max_elapsed_sec"] >= diverse_bench["median_elapsed_sec"]
    assert diverse_bench["median_elapsed_sec"] <= 60.0
    assert diverse_bench["max_elapsed_sec"] <= 60.0
    assert diverse_bench["nfr_002_passed"] is True


def test_payment_regularity_canonical_sql_labels_and_zero_legacy_label() -> None:
    p_partial = compute_payment_regularity(3, 1)
    assert p_partial["status"] == "Kısmen Düzenli"
    assert p_partial["score"] == 66.7
    assert p_partial["has_data"] is True

    p_none = compute_payment_regularity(0, 0)
    assert p_none["status"] == "Veri yok"
    assert p_none["score"] is None
    assert p_none["has_data"] is False

    p_all_late = compute_payment_regularity(3, 3)
    assert p_all_late["status"] == "Düzensiz"
    assert p_all_late["score"] == 0.0

    p_regular = compute_payment_regularity(3, 0)
    assert p_regular["status"] == "Düzenli"
    assert p_regular["score"] == 100.0

    allowed_statuses = {"Düzenli", "Kısmen Düzenli", "Düzensiz", "Veri yok"}
    for rel_path in (
        "data/examples/demo_subscribers_small.csv",
        "data/examples/subscribers_1000.csv",
    ):
        csv_path = PROJECT_ROOT / rel_path
        with csv_path.open("r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) > 0
        for row in rows:
            loy = compute_loyalty_indicators(row)
            assert loy["status"] == "completed"
            pay_status = loy["payment_regularity"]["status"]
            assert pay_status != "Kısmen Gecikmeli"
            assert pay_status in allowed_statuses


def test_churn_reliability_invalid_probs_isolation_and_mixed_utc_formats() -> None:
    import numpy as np
    import pandas as pd

    from ml.features import STRUCTURED_INPUT_COLUMNS, SubscriberFeatureBuilder

    class _StubProbaPipeline:
        def predict_proba(self, df: Any) -> Any:
            p = np.array([float("nan"), float("inf"), -0.1, 1.1, 0.0, 0.42], dtype=float)
            return np.column_stack([1.0 - p, p])

    predictor = ChurnPredictor()
    predictor.pipeline = _StubProbaPipeline()
    records = [_sample_record(subscriber_id=f"P-{i}") for i in range(6)]
    outs = predictor.predict_batch(records)

    assert len(outs) == 6
    for i in range(4):
        assert outs[i]["status"] == "failed"
        assert outs[i]["churn_probability"] is None
        assert outs[i]["risk_level"] is None
        assert outs[i]["risk_signals"] == []
        assert outs[i]["primary_risk_signal"] is None
        assert outs[i]["error"]
    assert outs[4]["status"] == "completed"
    assert outs[4]["churn_probability"] == 0.0
    assert outs[4]["risk_level"] == "Düşük"
    assert outs[4]["error"] is None
    assert outs[5]["status"] == "completed"
    assert outs[5]["churn_probability"] == 0.42
    assert outs[5]["risk_level"] == "Orta"
    assert outs[5]["error"] is None

    # Hatalı komşu ('²') geçerli komşuyu etkilememeli
    real_predictor = ChurnPredictor()
    mixed_outs = real_predictor.predict_batch(
        [
            _sample_record(subscriber_id="BAD-SUP", logins_last_30d="²"),
            _sample_record(subscriber_id="OK-NBR"),
        ]
    )
    assert mixed_outs[0]["status"] == "failed"
    assert mixed_outs[0]["churn_probability"] is None
    assert mixed_outs[1]["status"] == "completed"
    assert mixed_outs[1]["churn_probability"] is not None

    # Karışık geçerli ISO-8601 UTC biçimleri (Z ve .000Z) birlikte verildiğinde son giriş kaybolmamalı
    rows_utc = [
        _sample_record(subscriber_id="U1", last_login_at="2026-12-03T15:00:00Z"),
        _sample_record(subscriber_id="U2", last_login_at="2026-12-03T15:00:00.000Z"),
    ]
    df_utc = pd.DataFrame([{c: r[c] for c in STRUCTURED_INPUT_COLUMNS} for r in rows_utc])
    transformed = SubscriberFeatureBuilder().transform(df_utc)
    assert transformed["has_last_login"].tolist() == [1.0, 1.0]
    assert transformed["days_since_last_login"].tolist() == [4.0, 4.0]


def test_laya_rejects_invalid_and_missing_raw_scores_before_optimization() -> None:
    bad_payloads: dict[str, Any] = {
        "msg_nan": {"answers": {"Ödeme": {"noul": float("nan")}, "Teknik Sorun": {"noul": 0.1}, "İptal Talebi": {"noul": 0.1}}},
        "msg_inf": {"answers": {"Ödeme": {"noul": float("inf")}, "Teknik Sorun": {"noul": 0.1}, "İptal Talebi": {"noul": 0.1}}},
        "msg_ninf": {"answers": {"Ödeme": {"noul": float("-inf")}, "Teknik Sorun": {"noul": 0.1}, "İptal Talebi": {"noul": 0.1}}},
        "msg_neg": {"answers": {"Ödeme": {"noul": -0.1}, "Teknik Sorun": {"noul": 0.1}, "İptal Talebi": {"noul": 0.1}}},
        "msg_gt1": {"answers": {"Ödeme": {"noul": 0.2}, "Teknik Sorun": {"noul": 0.1}, "İptal Talebi": {"noul": 1.1}}},
        "msg_missing_noul": {"answers": {"Ödeme": {"noul": 0.2}, "Teknik Sorun": {"noul": 0.1}}},
        "msg_missing_cat_prob": {
            "answers": {
                "category": {"choice": "Ödeme", "probabilities": {"Ödeme": 0.9}},
                "cancellation_intent": {"noul": 0.1},
            }
        },
        "msg_bool": {"answers": {"Ödeme": {"noul": True}, "Teknik Sorun": {"noul": 0.1}, "İptal Talebi": {"noul": 0.1}}},
        "msg_ok": {"answers": {"Ödeme": {"noul": 0.85}, "Teknik Sorun": {"noul": 0.1}, "İptal Talebi": {"noul": 0.2}}},
    }

    class _MixedRawLayaAgent:
        def predict(self, state: dict[str, str], questions: dict[str, Any]) -> dict[str, Any]:
            return bad_payloads[state["body"]]

        def predict_batch(self, states: list[dict[str, str]], questions: dict[str, Any], batch_size: int = 32) -> list[dict[str, Any]]:
            return [self.predict(s, questions) for s in states]

    clf = LayaSupportClassifier(agent=_MixedRawLayaAgent())
    texts = [
        "msg_nan",
        "msg_inf",
        "msg_ninf",
        "msg_neg",
        "msg_gt1",
        "msg_missing_noul",
        "msg_missing_cat_prob",
        "msg_bool",
        "msg_ok",
        "",
    ]
    outs = clf.classify_batch(texts)
    assert len(outs) == len(texts)
    for idx in range(8):
        assert outs[idx]["status"] == CLASSIFICATION_FAILED_STATUS
        assert outs[idx]["category"] == UNDETERMINED_VALUE
        assert outs[idx]["cancellation_intent"] == UNDETERMINED_VALUE
        assert outs[idx]["laya_scores"] is None
        assert outs[idx]["error"]

    assert outs[8]["status"] == CLASSIFIED_STATUS
    assert outs[8]["category"] == "Ödeme"
    assert outs[8]["cancellation_intent"] == "Hayır"
    assert outs[9]["status"] == NO_MESSAGE_STATUS
    assert outs[9]["category"] is None


def test_analyzer_alignment_checks_and_no_offer_on_component_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recs = [
        _sample_record(subscriber_id="ALN-1", latest_support_message="İptal etmek istiyorum."),
        _sample_record(subscriber_id="ALN-2", latest_support_message="Uygulama çöküyor."),
    ]
    analyzer = SubscriberAnalyzer(
        laya_classifier=LayaSupportClassifier(agent=_FakeLayaAgent()),
        use_laya=True,
    )

    # Kısa churn listesi sessizce kesilmemeli
    monkeypatch.setattr(analyzer.churn_predictor, "predict_batch", lambda rows: [{"status": "completed"}])
    with pytest.raises(RuntimeError, match="Churn çıktı sayısı"):
        analyzer.analyze_batch(recs)

    # Kısa Laya listesi sessizce kesilmemeli
    monkeypatch.undo()
    monkeypatch.setattr(
        analyzer.laya_classifier,
        "classify_batch",
        lambda msgs: [LayaSupportClassifier.no_message_result()],
    )
    with pytest.raises(RuntimeError, match="Laya çıktı sayısı"):
        analyzer.analyze_batch(recs)

    # Churn başarısız (sadakat geçerli) veya sadakat başarısız (churn geçerli) -> öneri üretilmemeli
    monkeypatch.undo()
    monkeypatch.setattr(
        analyzer.churn_predictor,
        "predict_batch",
        lambda rows: [
            {
                "status": "failed",
                "churn_probability": None,
                "risk_level": None,
                "risk_signals": [],
                "primary_risk_signal": None,
                "error": "Simüle churn hatası",
            }
        ],
    )
    out_churn_fail = analyzer.analyze_batch([recs[0]])
    assert out_churn_fail["subscribers"][0]["loyalty"]["status"] == "completed"
    assert out_churn_fail["subscribers"][0]["intervention_recommendation"]["has_recommendation"] is False
    assert out_churn_fail["summary"]["model_info"]["churn_model_name"]

    monkeypatch.undo()
    import ml.analyzer as analyzer_mod

    monkeypatch.setattr(
        analyzer_mod,
        "compute_loyalty_indicators",
        lambda rec, weights=None: {
            "status": "failed",
            "error": "Simüle sadakat hatası",
            "usage_continuity": None,
            "subscription_tenure": None,
            "payment_regularity": None,
            "combined_loyalty_score": None,
            "scenario_weights_used": None,
            "plan_priority": None,
        },
    )
    out_loy_fail = analyzer.analyze_batch([recs[0]])
    assert out_loy_fail["subscribers"][0]["churn"]["status"] == "completed"
    assert out_loy_fail["subscribers"][0]["intervention_recommendation"]["has_recommendation"] is False


def test_real_laya_classifier_integration() -> None:
    clf = LayaSupportClassifier()
    inputs = [
        "Faturamda fazla ücret çekilmiş, iade istiyorum.",
        "Son güncellemeden sonra uygulama açılırken sürekli çöküyor ve hata veriyor.",
        "Üyeliğimi tamamen iptal etmek istiyorum, artık yenilenmesin.",
        "Kullanım kılavuzunu PDF olarak nereden indirebilirim?",
        "",
    ]
    outs = clf.classify_batch(inputs)
    assert len(outs) == len(inputs)

    for res in outs[:4]:
        assert res["status"] == CLASSIFIED_STATUS
        assert res["category"] in {"Ödeme", "Teknik Sorun", "İptal Talebi", "Diğer"}
        assert res["cancellation_intent"] in {"Evet", "Hayır"}
        assert res["laya_scores"] is not None

    assert outs[0]["category"] == "Ödeme"
    assert outs[1]["category"] == "Teknik Sorun"
    assert outs[2]["category"] == "İptal Talebi"
    assert outs[2]["cancellation_intent"] == "Evet"
    assert outs[3]["category"] == "Diğer"
    assert outs[3]["cancellation_intent"] == "Hayır"
    assert outs[4]["status"] == NO_MESSAGE_STATUS
    assert outs[4]["category"] is None
