"""Uçtan uca demo ve 1.000 kayıtlık performans ölçüm betiği.

Kullanım:
    python -m ml.demo_pipeline
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Any

from ml.analyzer import SubscriberAnalyzer
from ml.laya_classifier import LayaSupportClassifier

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SMALL_CSV = PROJECT_ROOT / "data" / "examples" / "demo_subscribers_small.csv"
BATCH_1000_CSV = PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv"
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"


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
    churn_failure_example = analyzer.analyze_subscriber(corrupt_row)

    with BATCH_1000_CSV.open("r", encoding="utf-8") as f:
        rows_1000 = list(csv.DictReader(f))

    t0 = time.perf_counter()
    batch_1000_output = analyzer.analyze_batch(rows_1000)
    total_1000_sec = round(time.perf_counter() - t0, 3)

    sample_bundle = {
        "demo_small_summary": small_output["summary"],
        "demo_small_examples": {
            "high_risk_with_cancel_message": small_output["subscribers"][0],
            "no_support_message": small_output["subscribers"][3],
            "zero_payment_due": small_output["subscribers"][5],
            "low_risk_no_intervention": small_output["subscribers"][7],
            "simulated_laya_failure": laya_failure_example,
            "simulated_churn_failure": churn_failure_example,
        },
        "batch_1000_benchmark": {
            "total_subscribers": batch_1000_output["summary"]["total_subscribers"],
            "laya_classified": batch_1000_output["summary"]["laya_classified"],
            "laya_no_message": batch_1000_output["summary"]["laya_no_message"],
            "recommendations_created": batch_1000_output["summary"]["recommendations_created"],
            "total_elapsed_sec": total_1000_sec,
            "nfr_002_target_sec": 60.0,
            "nfr_002_passed": total_1000_sec <= 60.0,
        },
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
    print(json.dumps(res["demo_small_summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
