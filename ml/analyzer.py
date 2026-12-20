"""Birleşik abone analiz akışı (Churn + Sadakat + Laya + Müdahale Önerisi).

Abdulsamet Pamuk'un FastAPI arka ucu ile doğrudan bütünleştirme için tek giriş noktasıdır.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ml.churn_service import ChurnPredictor
from ml.interventions import ScenarioConstraints, recommend_batch
from ml.laya_classifier import LayaSupportClassifier
from ml.loyalty import compute_loyalty_indicators


class SubscriberAnalyzer:
    """Abone kayıtlarını uçtan uca analiz eder; kısmi hataları güvenli biçimde izole eder."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        laya_classifier: LayaSupportClassifier | None = None,
        use_laya: bool = True,
        loyalty_weights: dict[str, float] | None = None,
        constraints: ScenarioConstraints | None = None,
        selection_method: str = "value_cost_greedy",
    ) -> None:
        self.churn_predictor = ChurnPredictor(model_path=model_path)
        self.use_laya = use_laya
        self.laya_classifier = laya_classifier if laya_classifier is not None else LayaSupportClassifier()
        self.loyalty_weights = loyalty_weights
        self.constraints = constraints if constraints is not None else ScenarioConstraints()
        self.selection_method = selection_method

    def analyze_subscriber(self, record: dict[str, Any]) -> dict[str, Any]:
        return self.analyze_batch([record])["subscribers"][0]

    def analyze_batch(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        t0 = time.perf_counter()

        churn_results = self.churn_predictor.predict_batch(records)

        loyalty_results: list[dict[str, Any]] = []
        for rec in records:
            try:
                loyalty_results.append(compute_loyalty_indicators(rec, weights=self.loyalty_weights))
            except Exception as exc:
                loyalty_results.append(
                    {
                        "status": "failed",
                        "error": str(exc),
                        "usage_continuity": None,
                        "subscription_tenure": None,
                        "payment_regularity": None,
                        "combined_loyalty_score": None,
                        "scenario_weights_used": None,
                        "plan_priority": None,
                    }
                )

        messages = [rec.get("latest_support_message") for rec in records]
        if self.use_laya:
            laya_results = self.laya_classifier.classify_batch(messages)
        else:
            laya_results = [
                LayaSupportClassifier.no_message_result()
                if not str(m or "").strip()
                else LayaSupportClassifier.failure_result("Laya devre dışı bırakıldı.")
                for m in messages
            ]

        if len(churn_results) != len(records):
            raise RuntimeError(
                f"Churn çıktı sayısı ({len(churn_results)}) girdi kayıt sayısıyla ({len(records)}) eşleşmiyor."
            )
        if len(loyalty_results) != len(records):
            raise RuntimeError(
                f"Sadakat çıktı sayısı ({len(loyalty_results)}) girdi kayıt sayısıyla ({len(records)}) eşleşmiyor."
            )
        if len(laya_results) != len(records):
            raise RuntimeError(
                f"Laya çıktı sayısı ({len(laya_results)}) girdi kayıt sayısıyla ({len(records)}) eşleşmiyor."
            )

        combined_items = [
            {
                "record": rec,
                "churn": ch,
                "loyalty": loy,
                "laya": lay,
            }
            for rec, ch, loy, lay in zip(records, churn_results, loyalty_results, laya_results, strict=True)
        ]

        interventions, budget_summary = recommend_batch(
            combined_items,
            constraints=self.constraints,
            selection_method=self.selection_method,
        )
        if len(interventions) != len(combined_items):
            raise RuntimeError(
                f"Müdahale çıktı sayısı ({len(interventions)}) girdi kayıt sayısıyla ({len(combined_items)}) eşleşmiyor."
            )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        subscribers_out: list[dict[str, Any]] = []
        for item, inter in zip(combined_items, interventions, strict=True):
            if (
                item["churn"].get("status") != "completed"
                or item["loyalty"].get("status") != "completed"
            ) and inter.get("has_recommendation"):
                raise RuntimeError(
                    "Churn veya sadakat başarısız olan abone için müdahale önerisi üretildi."
                )
            rec = item["record"]
            subscribers_out.append(
                {
                    "subscriber_id": rec.get("subscriber_id"),
                    "full_name": rec.get("full_name"),
                    "snapshot_date": rec.get("snapshot_date"),
                    "subscription_plan": rec.get("subscription_plan"),
                    "churn": item["churn"],
                    "loyalty": item["loyalty"],
                    "support_message_analysis": item["laya"],
                    "intervention_recommendation": inter,
                }
            )

        summary = {
            "total_subscribers": len(records),
            "churn_completed": sum(1 for c in churn_results if c["status"] == "completed"),
            "churn_failed": sum(1 for c in churn_results if c["status"] == "failed"),
            "loyalty_completed": sum(1 for l in loyalty_results if l.get("status") == "completed"),
            "loyalty_failed": sum(1 for l in loyalty_results if l.get("status") != "completed"),
            "laya_classified": sum(1 for l in laya_results if l["status"] == "Sınıflandırıldı"),
            "laya_no_message": sum(1 for l in laya_results if l["status"] == "Destek mesajı yok"),
            "laya_failed": sum(1 for l in laya_results if l["status"] == "Destek mesajı sınıflandırılamadı"),
            "recommendations_created": sum(1 for i in interventions if i["has_recommendation"]),
            "selection_method": self.selection_method,
            "risk_thresholds": self.churn_predictor.thresholds,
            "model_info": {
                "churn_model_name": self.churn_predictor.model_name,
                "churn_model_version": self.churn_predictor.version,
                "laya_model_id": self.laya_classifier.model_id,
                "laya_revision": self.laya_classifier.revision,
            },
            "budget_and_capacity": budget_summary,
            "followup_settings": {
                "configurable": True,
                "followup_window_start_rule": self.constraints.followup_window_start_rule,
                "followup_window_days": self.constraints.followup_window_days,
            },
            "elapsed_ms": elapsed_ms,
        }

        return {
            "summary": summary,
            "subscribers": subscribers_out,
        }
