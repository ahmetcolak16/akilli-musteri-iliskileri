"""Uçtan uca demo ve 1.000 kayıtlık performans ölçüm betiği.

Kullanım:
    python -m ml.demo_pipeline
"""

from __future__ import annotations

import csv
import json
import statistics
import time
from pathlib import Path
from typing import Any

from ml.analyzer import SubscriberAnalyzer
from ml.interventions import ScenarioConstraints, recommend_batch
from ml.laya_classifier import LayaSupportClassifier

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SMALL_CSV = PROJECT_ROOT / "data" / "examples" / "demo_subscribers_small.csv"
BATCH_1000_CSV = PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv"
EVAL_CSV = PROJECT_ROOT / "data" / "eval" / "support_messages_eval.csv"
HOLDOUT_EVAL_CSV = PROJECT_ROOT / "data" / "eval" / "support_messages_holdout_eval.csv"
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"


def _pick_example(
    subscribers: list[dict[str, Any]],
    predicate: Any,
    label: str,
) -> dict[str, Any]:
    for sub in subscribers:
        if predicate(sub):
            return sub
    raise RuntimeError(f"Beklenen örnek senaryo bulunamadı: {label}")


def _unique_non_empty_messages(rows: list[dict[str, str]]) -> int:
    return len(
        {
            str(r.get("latest_support_message") or "").strip()
            for r in rows
            if str(r.get("latest_support_message") or "").strip()
        }
    )


def _build_diverse_1000_rows(rows_1000: list[dict[str, str]]) -> list[dict[str, str]]:
    message_pool: list[str] = []
    seen: set[str] = set()
    for csv_path in (EVAL_CSV, HOLDOUT_EVAL_CSV):
        with csv_path.open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                msg = str(row.get("message_text") or "").strip()
                if msg and msg not in seen:
                    seen.add(msg)
                    message_pool.append(msg)

    diverse_rows: list[dict[str, str]] = []
    pool_idx = 0
    for row in rows_1000:
        copied = dict(row)
        if str(copied.get("latest_support_message") or "").strip():
            if pool_idx >= len(message_pool):
                raise RuntimeError("212 benzersiz mesaj havuzu yetersiz.")
            copied["latest_support_message"] = message_pool[pool_idx]
            pool_idx += 1
        diverse_rows.append(copied)
    return diverse_rows


class _BrokenLayaAgent:
    def predict(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simüle edilmiş Laya model hatası")

    def predict_batch(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simüle edilmiş Laya toplu çıkarım hatası")


def run_demo() -> dict[str, Any]:
    with SMALL_CSV.open("r", encoding="utf-8") as f:
        small_rows = list(csv.DictReader(f))

    analyzer = SubscriberAnalyzer(use_laya=True)
    small_output = analyzer.analyze_batch(small_rows)

    broken_laya_analyzer = SubscriberAnalyzer(
        laya_classifier=LayaSupportClassifier(agent=_BrokenLayaAgent()),
        use_laya=True,
    )
    laya_failure_example = broken_laya_analyzer.analyze_subscriber(small_rows[0])

    corrupt_row = dict(small_rows[0])
    corrupt_row["late_payments_last_90d"] = "99"  # late > due hatası
    invalid_payment_example = analyzer.analyze_subscriber(corrupt_row)
    assert invalid_payment_example["churn"]["status"] == "failed"
    assert invalid_payment_example["loyalty"]["status"] == "failed"
    assert invalid_payment_example["loyalty"]["combined_loyalty_score"] is None
    assert invalid_payment_example["intervention_recommendation"]["has_recommendation"] is False

    invalid_plan_row = dict(small_rows[0])
    invalid_plan_row["subscriber_id"] = "DEMO-BAD-PLAN"
    invalid_plan_row["subscription_plan"] = "Enterprise"
    invalid_plan_example = analyzer.analyze_subscriber(invalid_plan_row)
    assert invalid_plan_example["churn"]["status"] == "failed"
    assert invalid_plan_example["loyalty"]["status"] == "failed"
    assert invalid_plan_example["intervention_recommendation"]["has_recommendation"] is False

    small_subs = small_output["subscribers"]
    high_risk_cancel = _pick_example(
        small_subs,
        lambda s: s["churn"].get("risk_level") == "Yüksek"
        and s["support_message_analysis"].get("cancellation_intent") == "Evet",
        "high_risk_with_cancel_message",
    )
    medium_risk_ex = _pick_example(
        small_subs,
        lambda s: s["churn"].get("risk_level") == "Orta",
        "medium_risk_subscriber",
    )
    no_msg_ex = _pick_example(
        small_subs,
        lambda s: s["support_message_analysis"].get("status") == "Destek mesajı yok",
        "no_support_message",
    )
    zero_payment_ex = _pick_example(
        small_subs,
        lambda s: (s["loyalty"].get("payment_regularity") or {}).get("has_data") is False,
        "zero_payment_due",
    )
    low_risk_no_int_ex = _pick_example(
        small_subs,
        lambda s: s["churn"].get("risk_level") == "Düşük"
        and not s["intervention_recommendation"].get("has_recommendation"),
        "low_risk_no_intervention",
    )

    with BATCH_1000_CSV.open("r", encoding="utf-8") as f:
        rows_1000 = list(csv.DictReader(f))

    t0 = time.perf_counter()
    batch_1000_output = analyzer.analyze_batch(rows_1000)
    total_1000_sec = round(time.perf_counter() - t0, 3)

    diverse_rows_1000 = _build_diverse_1000_rows(rows_1000)
    diverse_unique_count = _unique_non_empty_messages(diverse_rows_1000)
    diverse_elapsed_runs: list[float] = []
    diverse_1000_output: dict[str, Any] = {}
    for _ in range(3):
        t1 = time.perf_counter()
        diverse_1000_output = analyzer.analyze_batch(diverse_rows_1000)
        diverse_elapsed_runs.append(round(time.perf_counter() - t1, 3))
    diverse_median_sec = round(float(statistics.median(diverse_elapsed_runs)), 3)
    diverse_max_sec = round(max(diverse_elapsed_runs), 3)
    diverse_1000_sec = diverse_median_sec

    # Aynı 1.000 abone üzerinde eski kural motoru vs yeni değer/maliyet optimizasyonu kıyaslaması
    items_1000 = [
        {
            "record": rec,
            "churn": sub["churn"],
            "loyalty": sub["loyalty"],
            "laya": sub["support_message_analysis"],
        }
        for rec, sub in zip(rows_1000, batch_1000_output["subscribers"])
    ]
    budget_regime_comparison: dict[str, Any] = {}
    for budget_val in (2500.0, 5000.0):
        regime_key = f"budget_{int(budget_val)}_slots_15"
        regime_entry: dict[str, Any] = {}
        for method_key in ("legacy_risk_rule", "value_cost_greedy"):
            recs_m, sum_m = recommend_batch(
                items_1000,
                constraints=ScenarioConstraints(max_budget_try=budget_val, max_support_slots=15),
                selection_method=method_key,
            )
            regime_entry[method_key] = {
                "used_budget_try": sum_m["used_budget_try"],
                "remaining_budget_try": sum_m["remaining_budget_try"],
                "used_support_slots": sum_m["used_support_slots"],
                "recommendations_created": sum(1 for r in recs_m if r["has_recommendation"]),
                "total_expected_net_benefit_try": sum_m["total_expected_net_benefit_try"],
                "downgraded_due_to_constraints": sum_m["downgraded_due_to_constraints"],
                "constraint_violations": sum_m["constraint_violations"],
                "negative_utility_assignments": sum_m["negative_utility_assignments"],
                "solve_ms": sum_m["solve_ms"],
            }
        budget_regime_comparison[regime_key] = regime_entry

    sample_bundle = {
        "demo_small_summary": small_output["summary"],
        "demo_small_examples": {
            "high_risk_with_cancel_message": high_risk_cancel,
            "medium_risk_subscriber": medium_risk_ex,
            "no_support_message": no_msg_ex,
            "zero_payment_due": zero_payment_ex,
            "low_risk_no_intervention": low_risk_no_int_ex,
            "simulated_laya_failure": laya_failure_example,
            "simulated_invalid_payment_failure": invalid_payment_example,
            "simulated_invalid_plan_failure": invalid_plan_example,
        },
        "batch_1000_benchmark": {
            "total_subscribers": batch_1000_output["summary"]["total_subscribers"],
            "laya_classified": batch_1000_output["summary"]["laya_classified"],
            "unique_non_empty_messages": _unique_non_empty_messages(rows_1000),
            "laya_no_message": batch_1000_output["summary"]["laya_no_message"],
            "recommendations_created": batch_1000_output["summary"]["recommendations_created"],
            "total_expected_net_benefit_try": batch_1000_output["summary"]["budget_and_capacity"]["total_expected_net_benefit_try"],
            "used_budget_try": batch_1000_output["summary"]["budget_and_capacity"]["used_budget_try"],
            "used_support_slots": batch_1000_output["summary"]["budget_and_capacity"]["used_support_slots"],
            "optimizer_solve_ms": batch_1000_output["summary"]["budget_and_capacity"]["solve_ms"],
            "total_elapsed_sec": total_1000_sec,
            "nfr_002_target_sec": 60.0,
            "nfr_002_passed": total_1000_sec <= 60.0,
        },
        "batch_1000_diverse_benchmark": {
            "total_subscribers": diverse_1000_output["summary"]["total_subscribers"],
            "laya_classified": diverse_1000_output["summary"]["laya_classified"],
            "unique_non_empty_messages": diverse_unique_count,
            "laya_no_message": diverse_1000_output["summary"]["laya_no_message"],
            "recommendations_created": diverse_1000_output["summary"]["recommendations_created"],
            "total_expected_net_benefit_try": diverse_1000_output["summary"]["budget_and_capacity"]["total_expected_net_benefit_try"],
            "used_budget_try": diverse_1000_output["summary"]["budget_and_capacity"]["used_budget_try"],
            "used_support_slots": diverse_1000_output["summary"]["budget_and_capacity"]["used_support_slots"],
            "optimizer_solve_ms": diverse_1000_output["summary"]["budget_and_capacity"]["solve_ms"],
            "run_count": len(diverse_elapsed_runs),
            "run_elapsed_secs": diverse_elapsed_runs,
            "median_elapsed_sec": diverse_median_sec,
            "max_elapsed_sec": diverse_max_sec,
            "total_elapsed_sec": diverse_1000_sec,
            "nfr_002_target_sec": 60.0,
            "nfr_002_passed": diverse_max_sec <= 60.0,
        },
        "legacy_vs_value_cost_1000_comparison": budget_regime_comparison,
    }

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS_DIR / "sample_outputs.json").write_text(
        json.dumps(sample_bundle, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return sample_bundle


def main() -> None:
    res = run_demo()
    print(json.dumps(res["batch_1000_benchmark"], ensure_ascii=False, indent=2))
    print(json.dumps(res["batch_1000_diverse_benchmark"], ensure_ascii=False, indent=2))
    print(json.dumps(res["legacy_vs_value_cost_1000_comparison"], ensure_ascii=False, indent=2))
    print(json.dumps(res["demo_small_summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
