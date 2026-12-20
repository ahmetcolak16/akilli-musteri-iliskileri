"""Laya Multilingual bağımsız değerlendirme betiği (NFR-020, §5 Sonraki teslimler #3).

Önceden etiketlenmiş 120 ayrı sentetik destek mesajı üzerinde Makro F1 (>= 0.70),
sınıf bazında hata tablosu (confusion matrix) ve iptal niyeti başarımını ölçer.

Kullanım:
    python -m ml.evaluate_laya
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Any

from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

from ml.laya_classifier import (
    CATEGORY_THRESHOLDS,
    CLASSIFIED_STATUS,
    LAYA_MODEL_ID,
    LAYA_REVISION,
    MESSAGE_CATEGORIES,
    LayaSupportClassifier,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EVAL_CSV = PROJECT_ROOT / "data" / "eval" / "support_messages_eval.csv"
HOLDOUT_EVAL_CSV = PROJECT_ROOT / "data" / "eval" / "support_messages_holdout_eval.csv"
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"


def _evaluate_dataset(
    csv_path: Path,
    classifier: LayaSupportClassifier,
) -> dict[str, Any]:
    with csv_path.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    if len(rows) < 100:
        raise RuntimeError(f"NFR-020 için en az 100 mesaj gerekir ({csv_path.name}), mevcut: {len(rows)}")

    texts = [r["message_text"] for r in rows]
    y_true_cat = [r["true_category"] for r in rows]
    y_true_intent = [r["true_cancellation_intent"] for r in rows]

    t0 = time.perf_counter()
    preds = classifier.classify_batch(texts)
    elapsed_sec = round(time.perf_counter() - t0, 3)

    y_pred_cat = [p["category"] for p in preds]
    y_pred_intent = [p["cancellation_intent"] for p in preds]
    failed_count = sum(1 for p in preds if p["status"] != CLASSIFIED_STATUS)

    labels = list(MESSAGE_CATEGORIES)
    macro_f1 = round(float(f1_score(y_true_cat, y_pred_cat, labels=labels, average="macro")), 4)
    cat_accuracy = round(float(accuracy_score(y_true_cat, y_pred_cat)), 4)

    report_dict = classification_report(
        y_true_cat,
        y_pred_cat,
        labels=labels,
        output_dict=True,
        zero_division=0,
    )
    per_class = {
        lbl: {
            "precision": round(float(report_dict[lbl]["precision"]), 4),
            "recall": round(float(report_dict[lbl]["recall"]), 4),
            "f1": round(float(report_dict[lbl]["f1-score"]), 4),
            "support": int(report_dict[lbl]["support"]),
        }
        for lbl in labels
    }

    cm = confusion_matrix(y_true_cat, y_pred_cat, labels=labels).tolist()

    intent_labels = ["Evet", "Hayır"]
    intent_macro_f1 = round(
        float(f1_score(y_true_intent, y_pred_intent, labels=intent_labels, average="macro")),
        4,
    )
    intent_accuracy = round(float(accuracy_score(y_true_intent, y_pred_intent)), 4)
    intent_cm = confusion_matrix(y_true_intent, y_pred_intent, labels=intent_labels).tolist()

    examples: list[dict[str, Any]] = []
    seen_cats: set[str] = set()
    for row, pred in zip(rows, preds):
        if row["true_category"] not in seen_cats:
            seen_cats.add(row["true_category"])
            examples.append(
                {
                    "message_id": row["message_id"],
                    "message_text": row["message_text"],
                    "true_category": row["true_category"],
                    "pred_category": pred["category"],
                    "true_cancellation_intent": row["true_cancellation_intent"],
                    "pred_cancellation_intent": pred["cancellation_intent"],
                    "rationale": pred["rationale"],
                }
            )

    return {
        "dataset": str(csv_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "eval_count": len(rows),
        "failed_count": failed_count,
        "elapsed_sec": elapsed_sec,
        "ms_per_message": round((elapsed_sec * 1000.0) / len(rows), 2),
        "category_metrics": {
            "macro_f1": macro_f1,
            "accuracy": cat_accuracy,
            "nfr_020_target": 0.70,
            "nfr_020_passed": macro_f1 >= 0.70,
            "labels": labels,
            "per_class": per_class,
            "confusion_matrix": cm,
            "confusion_matrix_total": int(sum(sum(r) for r in cm)),
        },
        "cancellation_intent_metrics": {
            "macro_f1": intent_macro_f1,
            "accuracy": intent_accuracy,
            "labels": intent_labels,
            "confusion_matrix": intent_cm,
            "confusion_matrix_total": int(sum(sum(r) for r in intent_cm)),
        },
        "examples": examples,
        "_texts": texts,
    }


def evaluate_laya() -> dict[str, Any]:
    classifier = LayaSupportClassifier()
    primary = _evaluate_dataset(EVAL_CSV, classifier)
    holdout = _evaluate_dataset(HOLDOUT_EVAL_CSV, classifier)

    overlap = set(primary.pop("_texts")) & set(holdout.pop("_texts"))
    if overlap:
        raise RuntimeError(f"Geliştirme ve ayrılmış doğrulama kümeleri çakışıyor: {len(overlap)}")

    summary = {
        "model_id": LAYA_MODEL_ID,
        "revision": LAYA_REVISION,
        "device": "cpu",
        "thresholds": {
            "categories": dict(CATEGORY_THRESHOLDS),
            "cancellation_intent": classifier.cancellation_threshold,
        },
        "eval_count": primary["eval_count"],
        "failed_count": primary["failed_count"],
        "elapsed_sec": primary["elapsed_sec"],
        "ms_per_message": primary["ms_per_message"],
        "category_metrics": primary["category_metrics"],
        "cancellation_intent_metrics": primary["cancellation_intent_metrics"],
        "examples": primary["examples"],
        "holdout_evaluation": holdout,
    }

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS_DIR / "laya_evaluation.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary


def main() -> None:
    res = evaluate_laya()
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
