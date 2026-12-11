"""Doğrulama bölümünden bir abone satırı için sonraki 30 günde ayrılma olasılığı tahmini (§5 İlk teslim #5).

Kullanım:
    python -m ml.predict_sample
    python -m ml.predict_sample --subscriber-id TRN-0003
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import joblib
import pandas as pd

from ml.features import STRUCTURED_INPUT_COLUMNS
from ml.train_baseline import train_baseline

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"
MODEL_PATH = ARTIFACTS_DIR / "baseline_model.joblib"
METRICS_PATH = ARTIFACTS_DIR / "baseline_metrics.json"
SAMPLE_CSV = ARTIFACTS_DIR / "validation_sample.csv"


def predict_sample(subscriber_id: str | None = None) -> dict:
    if not MODEL_PATH.exists() or not METRICS_PATH.exists() or not SAMPLE_CSV.exists():
        train_baseline()

    artifact = joblib.load(MODEL_PATH)
    metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8"))

    with SAMPLE_CSV.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if not rows:
        raise RuntimeError(f"Doğrulama örnek dosyası boş: {SAMPLE_CSV}")

    target = rows[0]
    if subscriber_id:
        matches = [r for r in rows if r["subscriber_id"] == subscriber_id]
        if not matches:
            raise ValueError(f"Doğrulama örneğinde abone bulunamadı: {subscriber_id}")
        target = matches[0]

    X_one = pd.DataFrame(
        [{col: target.get(col, "") for col in STRUCTURED_INPUT_COLUMNS}],
        columns=list(STRUCTURED_INPUT_COLUMNS),
    )
    prob = round(float(artifact["pipeline"].predict_proba(X_one)[0, 1]), 4)

    return {
        "subscriber_id": target["subscriber_id"],
        "full_name": target["full_name"],
        "snapshot_date": target["snapshot_date"],
        "subscription_plan": target["subscription_plan"],
        "logins_last_30d": int(target["logins_last_30d"]),
        "logins_prev_30d": int(target["logins_prev_30d"]),
        "usage_minutes_last_30d": int(target["usage_minutes_last_30d"]),
        "payments_due_last_90d": int(target["payments_due_last_90d"]),
        "late_payments_last_90d": int(target["late_payments_last_90d"]),
        "churn_probability_next_30d": prob,
        "model_name": artifact["model_name"],
        "validation_roc_auc": metrics["validation_metrics"]["LogisticRegression"]["roc_auc"],
        "dummy_validation_roc_auc": metrics["validation_metrics"]["DummyClassifier"]["roc_auc"],
        "training_dataset_summary": {
            "total_rows": metrics["splits"]["total_rows"],
            "unique_subscribers": metrics["splits"]["total_unique_subscribers"],
            "positive_rate": metrics["splits"]["total_positive_rate"],
            "train_rows": metrics["splits"]["train"]["rows"],
            "validation_rows": metrics["splits"]["validation"]["rows"],
            "held_out_test_rows": metrics["splits"]["held_out_test"]["rows"],
        },
        "held_out_test_evaluated": metrics["held_out_test_evaluated"],
        "note": metrics["note"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Örnek doğrulama abonesi için ayrılma olasılığı tahmini")
    parser.add_argument("--subscriber-id", type=str, default=None, help="Seçilecek abone kimliği")
    args = parser.parse_args()
    print(json.dumps(predict_sample(subscriber_id=args.subscriber_id), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
