"""İlk Teslim temel churn modeli eğitimi (DummyClassifier + LogisticRegression).

`BMT315_Gorev_Plani.md` §5 İlk teslim #4 ve #5 uyarınca:
- Abone bazında katmanlı eğitim/doğrulama/test bölünmesi kurulur.
- Ön işleme adımları Pipeline içinde yalnızca eğitim verisinden öğrenilir.
- Nihai test bölümü model seçimi tamamlanana kadar ayrılır ve bu aşamada skorlanmaz.

Kullanım:
    python -m ml.train_baseline
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import pandas as pd
import sklearn
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedShuffleSplit

from ml.features import STRUCTURED_INPUT_COLUMNS, make_churn_pipeline
from ml.schema import LABEL_COLUMN, validate_csv_file

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRAINING_CSV = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"

RANDOM_SEED = 42


def _grouped_stratified_split(
    df: pd.DataFrame,
    seed: int = RANDOM_SEED,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Abone bazında (%60 eğitim, %20 doğrulama, %20 ayrılmış test) bölünmesi."""
    sub_df = (
        df.groupby("subscriber_id", as_index=False)[LABEL_COLUMN]
        .max()
        .sort_values("subscriber_id")
        .reset_index(drop=True)
    )

    sss1 = StratifiedShuffleSplit(n_splits=1, test_size=0.20, random_state=seed)
    train_val_idx, test_idx = next(sss1.split(sub_df, sub_df[LABEL_COLUMN]))
    sub_train_val = sub_df.iloc[train_val_idx].reset_index(drop=True)
    sub_test = sub_df.iloc[test_idx].reset_index(drop=True)

    sss2 = StratifiedShuffleSplit(n_splits=1, test_size=0.25, random_state=seed)
    train_idx, val_idx = next(sss2.split(sub_train_val, sub_train_val[LABEL_COLUMN]))
    sub_train = sub_train_val.iloc[train_idx].reset_index(drop=True)
    sub_val = sub_train_val.iloc[val_idx].reset_index(drop=True)

    train_ids = set(sub_train["subscriber_id"])
    val_ids = set(sub_val["subscriber_id"])
    test_ids = set(sub_test["subscriber_id"])

    assert train_ids.isdisjoint(val_ids), "Eğitim ve doğrulama aboneleri çakışıyor!"
    assert train_ids.isdisjoint(test_ids), "Eğitim ve test aboneleri çakışıyor!"
    assert val_ids.isdisjoint(test_ids), "Doğrulama ve test aboneleri çakışıyor!"

    train_df = df[df["subscriber_id"].isin(train_ids)].reset_index(drop=True)
    val_df = df[df["subscriber_id"].isin(val_ids)].reset_index(drop=True)
    test_df = df[df["subscriber_id"].isin(test_ids)].reset_index(drop=True)
    return train_df, val_df, test_df


def train_baseline() -> dict[str, Any]:
    val_res = validate_csv_file(TRAINING_CSV, expect_label=True)
    if not val_res.valid:
        raise RuntimeError(f"Eğitim verisi şema doğrulamasından geçemedi: {val_res}")

    df = pd.read_csv(TRAINING_CSV, keep_default_na=False)
    train_df, val_df, test_df = _grouped_stratified_split(df, seed=RANDOM_SEED)

    X_train = train_df.loc[:, list(STRUCTURED_INPUT_COLUMNS)]
    y_train = train_df[LABEL_COLUMN].astype(int).to_numpy()

    X_val = val_df.loc[:, list(STRUCTURED_INPUT_COLUMNS)]
    y_val = val_df[LABEL_COLUMN].astype(int).to_numpy()

    dummy_pipe = make_churn_pipeline(DummyClassifier(strategy="prior"), scale_numeric=False)
    dummy_pipe.fit(X_train, y_train)
    dummy_val_probs = dummy_pipe.predict_proba(X_val)[:, 1]

    logreg_pipe = make_churn_pipeline(
        LogisticRegression(max_iter=1000, random_state=RANDOM_SEED),
        scale_numeric=True,
    )
    logreg_pipe.fit(X_train, y_train)
    logreg_val_probs = logreg_pipe.predict_proba(X_val)[:, 1]

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    artifact = {
        "pipeline": logreg_pipe,
        "model_name": "LogisticRegression",
        "feature_columns": list(STRUCTURED_INPUT_COLUMNS),
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    joblib.dump(artifact, ARTIFACTS_DIR / "baseline_model.joblib")

    val_sample_df = val_df.drop(columns=[LABEL_COLUMN]).head(20)
    val_sample_df.to_csv(ARTIFACTS_DIR / "validation_sample.csv", index=False, encoding="utf-8")

    metrics = {
        "random_seed": RANDOM_SEED,
        "scikit_learn_version": sklearn.__version__,
        "trained_at_utc": artifact["trained_at_utc"],
        "splits": {
            "total_rows": len(df),
            "total_unique_subscribers": int(df["subscriber_id"].nunique()),
            "total_positive_count": int(df[LABEL_COLUMN].astype(int).sum()),
            "total_positive_rate": round(float(df[LABEL_COLUMN].astype(int).mean()), 4),
            "train": {
                "rows": len(train_df),
                "unique_subscribers": int(train_df["subscriber_id"].nunique()),
                "positive_count": int(y_train.sum()),
                "positive_rate": round(float(y_train.mean()), 4),
            },
            "validation": {
                "rows": len(val_df),
                "unique_subscribers": int(val_df["subscriber_id"].nunique()),
                "positive_count": int(y_val.sum()),
                "positive_rate": round(float(y_val.mean()), 4),
            },
            "held_out_test": {
                "rows": len(test_df),
                "unique_subscribers": int(test_df["subscriber_id"].nunique()),
                "positive_count": int(test_df[LABEL_COLUMN].astype(int).sum()),
                "positive_rate": round(float(test_df[LABEL_COLUMN].astype(int).mean()), 4),
            },
        },
        "validation_metrics": {
            "DummyClassifier": {
                "roc_auc": round(float(roc_auc_score(y_val, dummy_val_probs)), 4),
                "pr_auc": round(float(average_precision_score(y_val, dummy_val_probs)), 4),
                "brier": round(float(brier_score_loss(y_val, dummy_val_probs)), 4),
            },
            "LogisticRegression": {
                "roc_auc": round(float(roc_auc_score(y_val, logreg_val_probs)), 4),
                "pr_auc": round(float(average_precision_score(y_val, logreg_val_probs)), 4),
                "brier": round(float(brier_score_loss(y_val, logreg_val_probs)), 4),
            },
        },
        "held_out_test_evaluated": False,
        "note": "Nihai test bölümü model seçimi tamamlanana kadar ayrılmıştır (§5 İlk teslim #5).",
    }

    (ARTIFACTS_DIR / "baseline_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return metrics


def main() -> None:
    res = train_baseline()
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
