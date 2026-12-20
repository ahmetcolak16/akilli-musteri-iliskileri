"""Müşteri kaybı (churn) tahmin modeli eğitimi, 6 model karşılaştırması,
hiperparametre ayarı ve risk eşiği kalibrasyonu.

Kullanım:
    python -m ml.train_churn
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold
from sklearn.tree import DecisionTreeClassifier
from xgboost import XGBClassifier

from ml.features import STRUCTURED_INPUT_COLUMNS, make_churn_pipeline
from ml.schema import LABEL_COLUMN, validate_csv_file
from ml.train_baseline import RANDOM_SEED, _grouped_stratified_split

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRAINING_CSV = PROJECT_ROOT / "data" / "training" / "subscribers_training.csv"
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"


def _measure_1000_predict_ms(pipeline: Any, sample_df: pd.DataFrame) -> float:
    """1.000 satır üzerinde toplu tahmin süresini milisaniye cinsinden ölçer."""
    reps = int(np.ceil(1000 / len(sample_df)))
    batch_df = pd.concat([sample_df] * reps, ignore_index=True).iloc[:1000].copy()
    t0 = time.perf_counter()
    _ = pipeline.predict_proba(batch_df)[:, 1]
    t1 = time.perf_counter()
    return round((t1 - t0) * 1000.0, 2)


def _calibrate_risk_thresholds(val_probs: np.ndarray, val_y: np.ndarray) -> dict[str, Any]:
    """Doğrulama seti olasılıklarından Düşük / Orta / Yüksek eşiklerini belirler (İK-002)."""
    low_max = round(float(np.quantile(val_probs, 0.50)), 2)
    medium_max = round(float(np.quantile(val_probs, 0.80)), 2)

    low_max = float(np.clip(low_max, 0.15, 0.40))
    medium_max = float(np.clip(medium_max, max(low_max + 0.15, 0.40), 0.75))

    tiers = {}
    masks = {
        "Düşük": val_probs < low_max,
        "Orta": (val_probs >= low_max) & (val_probs < medium_max),
        "Yüksek": val_probs >= medium_max,
    }
    for name, mask in masks.items():
        count = int(mask.sum())
        churn_rate = round(float(val_y[mask].mean()), 4) if count > 0 else 0.0
        tiers[name] = {
            "count": count,
            "share": round(count / len(val_y), 4),
            "observed_churn_rate": churn_rate,
        }

    return {
        "low_max": low_max,
        "medium_max": medium_max,
        "rule": f"Düşük: p < {low_max:.2f}, Orta: {low_max:.2f} <= p < {medium_max:.2f}, Yüksek: p >= {medium_max:.2f}",
        "validation_tier_calibration": tiers,
    }


def _candidate_specs() -> list[dict[str, Any]]:
    return [
        {
            "name": "DummyClassifier",
            "is_baseline": True,
            "scale": False,
            "estimator": DummyClassifier(strategy="prior"),
            "param_grid": {},
        },
        {
            "name": "LogisticRegression",
            "is_baseline": False,
            "scale": True,
            "estimator": LogisticRegression(max_iter=1000, random_state=RANDOM_SEED),
            "param_grid": {
                "classifier__C": [0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0],
                "classifier__class_weight": [None],
            },
        },
        {
            "name": "DecisionTreeClassifier",
            "is_baseline": False,
            "scale": False,
            "estimator": DecisionTreeClassifier(
                max_depth=6, min_samples_leaf=20, random_state=RANDOM_SEED
            ),
            "param_grid": {
                "classifier__max_depth": [4, 5, 6, 8],
                "classifier__min_samples_leaf": [15, 25, 40],
            },
        },
        {
            "name": "RandomForestClassifier",
            "is_baseline": False,
            "scale": False,
            "estimator": RandomForestClassifier(
                n_estimators=200, min_samples_leaf=10, random_state=RANDOM_SEED, n_jobs=-1
            ),
            "param_grid": {
                "classifier__n_estimators": [150, 250],
                "classifier__max_depth": [6, 10, None],
                "classifier__min_samples_leaf": [8, 15],
            },
        },
        {
            "name": "HistGradientBoostingClassifier",
            "is_baseline": False,
            "scale": False,
            "estimator": HistGradientBoostingClassifier(random_state=RANDOM_SEED),
            "param_grid": {
                "classifier__max_iter": [100, 200],
                "classifier__max_depth": [3, 5, None],
                "classifier__learning_rate": [0.05, 0.1],
                "classifier__min_samples_leaf": [20, 35],
            },
        },
        {
            "name": "XGBoost",
            "is_baseline": False,
            "scale": False,
            "estimator": XGBClassifier(
                eval_metric="logloss",
                random_state=RANDOM_SEED,
                n_jobs=-1,
            ),
            "param_grid": {
                "classifier__n_estimators": [120, 200],
                "classifier__max_depth": [3, 4, 5],
                "classifier__learning_rate": [0.05, 0.1],
                "classifier__subsample": [0.8, 1.0],
            },
        },
    ]


def train_and_evaluate() -> dict[str, Any]:
    val_res = validate_csv_file(TRAINING_CSV, expect_label=True)
    if not val_res.valid:
        raise RuntimeError(f"Eğitim verisi şema doğrulamasından geçemedi: {val_res}")

    df = pd.read_csv(TRAINING_CSV, keep_default_na=False)
    train_df, val_df, test_df = _grouped_stratified_split(df, seed=RANDOM_SEED)

    X_train = train_df.loc[:, list(STRUCTURED_INPUT_COLUMNS)]
    y_train = train_df[LABEL_COLUMN].astype(int).to_numpy()
    groups_train = train_df["subscriber_id"].to_numpy()

    X_val = val_df.loc[:, list(STRUCTURED_INPUT_COLUMNS)]
    y_val = val_df[LABEL_COLUMN].astype(int).to_numpy()

    X_test = test_df.loc[:, list(STRUCTURED_INPUT_COLUMNS)]
    y_test = test_df[LABEL_COLUMN].astype(int).to_numpy()

    specs = _candidate_specs()
    comparison_results: list[dict[str, Any]] = []
    comparison_pipelines: dict[str, Any] = {}

    for spec in specs:
        pipe = make_churn_pipeline(spec["estimator"], scale_numeric=spec["scale"])
        t0 = time.perf_counter()
        pipe.fit(X_train, y_train)
        fit_sec = round(time.perf_counter() - t0, 4)

        val_probs = pipe.predict_proba(X_val)[:, 1]
        val_roc = round(float(roc_auc_score(y_val, val_probs)), 4)
        val_pr = round(float(average_precision_score(y_val, val_probs)), 4)
        val_brier = round(float(brier_score_loss(y_val, val_probs)), 4)
        pred_1000_ms = _measure_1000_predict_ms(pipe, X_val)

        comparison_results.append(
            {
                "model_name": spec["name"],
                "is_baseline": spec["is_baseline"],
                "val_roc_auc": val_roc,
                "val_pr_auc": val_pr,
                "val_brier": val_brier,
                "fit_time_sec": fit_sec,
                "predict_1000_ms": pred_1000_ms,
            }
        )
        comparison_pipelines[spec["name"]] = pipe

    non_baseline = [r for r in comparison_results if not r["is_baseline"]]
    non_baseline.sort(key=lambda r: (-r["val_roc_auc"], r["val_brier"], r["predict_1000_ms"]))
    top2_names = [non_baseline[0]["model_name"], non_baseline[1]["model_name"]]

    cv = StratifiedGroupKFold(n_splits=5)
    tuning_results: list[dict[str, Any]] = []
    tuned_pipelines: dict[str, Any] = {}

    for spec in specs:
        if spec["name"] not in top2_names:
            continue
        base_pipe = make_churn_pipeline(spec["estimator"], scale_numeric=spec["scale"])
        grid = GridSearchCV(
            estimator=base_pipe,
            param_grid=spec["param_grid"],
            scoring="roc_auc",
            cv=cv,
            n_jobs=-1,
            refit=True,
        )
        t0 = time.perf_counter()
        grid.fit(X_train, y_train, groups=groups_train)
        tune_sec = round(time.perf_counter() - t0, 3)

        best_pipe = grid.best_estimator_
        val_probs = best_pipe.predict_proba(X_val)[:, 1]
        val_roc = round(float(roc_auc_score(y_val, val_probs)), 4)
        val_pr = round(float(average_precision_score(y_val, val_probs)), 4)
        val_brier = round(float(brier_score_loss(y_val, val_probs)), 4)
        pred_1000_ms = _measure_1000_predict_ms(best_pipe, X_val)

        tuning_results.append(
            {
                "model_name": spec["name"],
                "best_cv_roc_auc": round(float(grid.best_score_), 4),
                "best_params": grid.best_params_,
                "val_roc_auc": val_roc,
                "val_pr_auc": val_pr,
                "val_brier": val_brier,
                "tune_time_sec": tune_sec,
                "predict_1000_ms": pred_1000_ms,
            }
        )
        tuned_pipelines[spec["name"]] = best_pipe

    untuned_by_name = {r["model_name"]: r for r in comparison_results}
    candidate_pool: list[dict[str, Any]] = []
    for name in top2_names:
        u = untuned_by_name[name]
        candidate_pool.append(
            {
                "model_name": name,
                "variant": "untuned",
                "val_roc_auc": u["val_roc_auc"],
                "val_pr_auc": u["val_pr_auc"],
                "val_brier": u["val_brier"],
                "predict_1000_ms": u["predict_1000_ms"],
                "pipeline": comparison_pipelines[name],
            }
        )
    for t in tuning_results:
        candidate_pool.append(
            {
                "model_name": t["model_name"],
                "variant": "tuned",
                "val_roc_auc": t["val_roc_auc"],
                "val_pr_auc": t["val_pr_auc"],
                "val_brier": t["val_brier"],
                "predict_1000_ms": t["predict_1000_ms"],
                "pipeline": tuned_pipelines[t["model_name"]],
            }
        )

    max_val_roc = max(c["val_roc_auc"] for c in candidate_pool)
    near_best = [c for c in candidate_pool if (max_val_roc - c["val_roc_auc"]) <= 0.003]
    near_best.sort(
        key=lambda c: (
            c["val_brier"],
            -c["val_roc_auc"],
            0 if c["variant"] == "untuned" else 1,
            c["predict_1000_ms"],
        )
    )
    selected = near_best[0]
    selected_name = selected["model_name"]
    selected_variant = selected["variant"]
    selected_pipeline = selected["pipeline"]
    selection_rationale = (
        f"En yüksek doğrulama ROC-AUC ({max_val_roc:.4f}) bandı (+/- 0.003) içindeki "
        f"optimize edilmiş ve edilmemiş Top-2 adayları arasında en düşük Brier skoru "
        f"(olasılık kalibrasyonu = {selected['val_brier']:.4f}) ve yüksek ROC-AUC "
        f"({selected['val_roc_auc']:.4f}) değerine sahip '{selected_name}' ({selected_variant}) seçildi."
    )

    val_probs_final = selected_pipeline.predict_proba(X_val)[:, 1]
    thresholds = _calibrate_risk_thresholds(val_probs_final, y_val)

    test_probs = selected_pipeline.predict_proba(X_test)[:, 1]
    test_roc_auc = round(float(roc_auc_score(y_test, test_probs)), 4)
    test_pr_auc = round(float(average_precision_score(y_test, test_probs)), 4)
    test_brier = round(float(brier_score_loss(y_test, test_probs)), 4)

    if test_roc_auc < 0.75:
        raise RuntimeError(f"NFR-016 hedefi karşılanamadı: test_roc_auc={test_roc_auc} < 0.75")

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    model_artifact = {
        "pipeline": selected_pipeline,
        "thresholds": {
            "low_max": thresholds["low_max"],
            "medium_max": thresholds["medium_max"],
        },
        "model_name": selected_name,
        "feature_columns": list(STRUCTURED_INPUT_COLUMNS),
        "version": "1.0.0",
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    joblib.dump(model_artifact, ARTIFACTS_DIR / "churn_model.joblib")

    metadata = {
        "random_seed": RANDOM_SEED,
        "trained_at_utc": model_artifact["trained_at_utc"],
        "versions": {
            "scikit_learn": sklearn.__version__,
            "xgboost": xgboost.__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
        },
        "splits": {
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
            "test": {
                "rows": len(test_df),
                "unique_subscribers": int(test_df["subscriber_id"].nunique()),
                "positive_count": int(y_test.sum()),
                "positive_rate": round(float(y_test.mean()), 4),
            },
        },
        "model_comparison_validation": comparison_results,
        "top2_candidates": top2_names,
        "hyperparameter_tuning": tuning_results,
        "selected_model": {
            "model_name": selected_name,
            "variant": selected_variant,
            "val_roc_auc": selected["val_roc_auc"],
            "val_pr_auc": selected["val_pr_auc"],
            "val_brier": selected["val_brier"],
            "predict_1000_ms": selected["predict_1000_ms"],
            "selection_rationale": selection_rationale,
        },
        "risk_thresholds": thresholds,
        "held_out_test_metrics": {
            "roc_auc": test_roc_auc,
            "pr_auc": test_pr_auc,
            "brier": test_brier,
            "nfr_016_target": 0.75,
            "nfr_016_passed": test_roc_auc >= 0.75,
        },
    }

    (ARTIFACTS_DIR / "churn_model_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return metadata


def main() -> None:
    meta = train_and_evaluate()
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
