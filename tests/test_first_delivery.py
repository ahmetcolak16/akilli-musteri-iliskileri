"""İlk Teslim doğrulama testleri (CSV şeması, abone bazlı bölünme ve sızıntısız temel model)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import joblib
import pandas as pd

from ml.features import STRUCTURED_INPUT_COLUMNS
from ml.schema import MAX_CSV_BYTES, REQUIRED_COLUMNS, validate_csv_file

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_demo_small_csv_meets_first_delivery_requirements() -> None:
    small_path = PROJECT_ROOT / "data" / "examples" / "demo_subscribers_small.csv"
    res = validate_csv_file(small_path, expect_label=False)

    assert res.valid
    assert 10 <= res.valid_rows <= 20
    assert small_path.stat().st_size <= MAX_CSV_BYTES

    with small_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert tuple(reader.fieldnames or ()) == REQUIRED_COLUMNS
        rows = list(reader)

    assert len({r["subscription_plan"] for r in rows}) == 3
    assert any(not r["last_login_at"] for r in rows)
    assert any(not r["latest_support_message"] for r in rows)
    assert any(r["latest_support_message"] for r in rows)
    assert any(int(r["payments_due_last_90d"]) == 0 for r in rows)
    assert any("," in r["latest_support_message"] for r in rows)


def test_1000_upload_and_training_csv_valid() -> None:
    upload_path = PROJECT_ROOT / "data" / "examples" / "subscribers_1000.csv"
    train_path = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"

    res_upload = validate_csv_file(upload_path, expect_label=False)
    res_train = validate_csv_file(train_path, expect_label=True)

    assert res_upload.valid and res_upload.valid_rows == 1000
    assert res_train.valid and res_train.valid_rows >= 1000

    train_df = pd.read_csv(train_path)
    assert set(train_df["churned_next_30d"].unique()) == {0, 1}


def test_baseline_metrics_and_untouched_test_split() -> None:
    metrics_path = PROJECT_ROOT / "ml" / "artifacts" / "baseline_metrics.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))

    assert metrics["held_out_test_evaluated"] is False
    dummy_auc = metrics["validation_metrics"]["DummyClassifier"]["roc_auc"]
    logreg_auc = metrics["validation_metrics"]["LogisticRegression"]["roc_auc"]

    assert dummy_auc == 0.5
    assert logreg_auc > 0.75


def test_baseline_model_has_zero_leakage() -> None:
    model_path = PROJECT_ROOT / "ml" / "artifacts" / "baseline_model.joblib"
    artifact = joblib.load(model_path)
    pipe = artifact["pipeline"]

    sample_a = {
        "subscriber_id": "TST-001",
        "full_name": "Deneme Bir",
        "snapshot_date": "2026-12-07",
        "last_login_at": "2026-12-03T15:00:00Z",
        "logins_last_30d": 4,
        "logins_prev_30d": 12,
        "usage_minutes_last_30d": 95,
        "subscription_started_at": "2026-03-10",
        "payments_due_last_90d": 3,
        "late_payments_last_90d": 1,
        "latest_support_message": "",
        "subscription_plan": "Premium",
    }
    sample_b = dict(
        sample_a,
        subscriber_id="TST-999",
        full_name="Farklı İsim",
        latest_support_message="Aboneliğimi hemen iptal etmek istiyorum!",
    )

    df = pd.DataFrame(
        [
            {col: sample_a[col] for col in STRUCTURED_INPUT_COLUMNS},
            {col: sample_b[col] for col in STRUCTURED_INPUT_COLUMNS},
        ]
    )
    probs = pipe.predict_proba(df)[:, 1]
    assert probs[0] == probs[1]
