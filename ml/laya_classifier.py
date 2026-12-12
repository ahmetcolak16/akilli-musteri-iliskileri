"""Laya Multilingual destek mesajı sınıflandırma ve iptal niyeti modülü.

İlgili isterler: FR-010, FR-011, FR-012, NFR-020, İK-003, §4.2 Tablo 10.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCAL_HF_CACHE = PROJECT_ROOT / ".hf_cache"

LAYA_MODEL_ID = "convaiinnovations/laya-multilingual"
LAYA_REVISION = "1720e3e"

MESSAGE_CATEGORIES: tuple[str, ...] = (
    "Ödeme",
    "Teknik Sorun",
    "İptal Talebi",
    "Diğer",
)

NO_MESSAGE_STATUS = "Destek mesajı yok"
CLASSIFICATION_FAILED_STATUS = "Destek mesajı sınıflandırılamadı"
UNDETERMINED_VALUE = "Belirlenemedi"
CLASSIFIED_STATUS = "Sınıflandırıldı"

SUPPORT_QUESTIONS: dict[str, Any] = {
    "Ödeme": {
        "type": "noul",
        "instructions": "Is this customer message about billing, invoices, charges, refunds, or payment issues?",
    },
    "Teknik Sorun": {
        "type": "noul",
        "instructions": "Is this customer message reporting a technical bug, crash, login failure, freeze, or system error?",
    },
    "İptal Talebi": {
        "type": "noul",
        "instructions": "Is this customer message asking to cancel, close, or stop renewing their subscription?",
    },
    "cancellation_intent": {
        "type": "noul",
        "instructions": (
            "Does the customer express intent to cancel, close, or leave their paid subscription?"
        ),
    },
}


class LayaSupportClassifier:
    """Yerel Laya Multilingual modeliyle destek mesajlarını sınıflandırır."""

    def __init__(
        self,
        model_id: str = LAYA_MODEL_ID,
        revision: str = LAYA_REVISION,
        device: str = "cpu",
        cancellation_threshold: float = 0.50,
        agent: Any = None,
    ) -> None:
        self.model_id = model_id
        self.revision = revision
        self.device = device
        self.cancellation_threshold = cancellation_threshold
        self._agent = agent

    def _ensure_agent(self) -> Any:
        if self._agent is not None:
            return self._agent
        if LOCAL_HF_CACHE.exists():
            os.environ.setdefault("HF_HOME", str(LOCAL_HF_CACHE))
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import laya

        self._agent = laya.load(
            self.model_id,
            revision=self.revision,
            device=self.device,
        )
        return self._agent

    def _format_success(self, raw_result: dict[str, Any]) -> dict[str, Any]:
        answers = raw_result["answers"]

        if "category" in answers:
            cat_ans = answers["category"]
            category = str(cat_ans["choice"])
            cat_probs = {k: round(float(v), 4) for k, v in cat_ans.get("probabilities", {}).items()}
        else:
            primary_cats = ("Ödeme", "Teknik Sorun", "İptal Talebi")
            cat_probs = {cat: round(float(answers[cat]["noul"]), 4) for cat in primary_cats}
            best_cat = max(primary_cats, key=lambda c: cat_probs[c])
            if cat_probs[best_cat] >= 0.72:
                category = best_cat
            else:
                category = "Diğer"
            cat_probs["Diğer"] = round(max(0.0, 1.0 - max(cat_probs.values())), 4)

        if category not in MESSAGE_CATEGORIES:
            raise ValueError(f"Beklenmeyen Laya kategorisi: {category}")

        intent_ans = answers["cancellation_intent"]
        intent_prob = float(intent_ans["noul"])
        cancellation_intent = "Evet" if intent_prob >= self.cancellation_threshold else "Hayır"

        rationale = (
            f"Mesaj '{category}' kategorisinde sınıflandırıldı; "
            f"iptal niyeti '{cancellation_intent}' olarak işaretlendi."
        )

        # İK-003: Laya güven/olasılık puanları yalnızca bilgi amaçlıdır;
        # churn olasılığı veya sadakat puanı olarak kullanılmaz.
        return {
            "status": CLASSIFIED_STATUS,
            "category": category,
            "cancellation_intent": cancellation_intent,
            "rationale": rationale,
            "laya_scores": {
                "category_probabilities": cat_probs,
                "cancellation_intent_probability": round(intent_prob, 4),
                "note": "İK-003 uyarınca yalnızca bilgilendirme amaçlıdır; churn veya sadakat puanı değildir.",
            },
            "error": None,
        }

    @staticmethod
    def no_message_result() -> dict[str, Any]:
        """Destek mesajı bulunmayan abone için standart sonuç (FR-012)."""
        return {
            "status": NO_MESSAGE_STATUS,
            "category": None,
            "cancellation_intent": None,
            "rationale": "Aboneye ait destek mesajı bulunmuyor.",
            "laya_scores": None,
            "error": None,
        }

    @staticmethod
    def failure_result(error_msg: str) -> dict[str, Any]:
        """Laya sınıflandırması başarısız olduğunda standart sonuç (§4.2 Tablo 10)."""
        return {
            "status": CLASSIFICATION_FAILED_STATUS,
            "category": UNDETERMINED_VALUE,
            "cancellation_intent": UNDETERMINED_VALUE,
            "rationale": "Destek mesajı sınıflandırma bileşeni geçerli bir sonuç üretemedi.",
            "laya_scores": None,
            "error": error_msg,
        }

    def classify_message(self, text: str | None) -> dict[str, Any]:
        return self.classify_batch([text])[0]

    def classify_batch(self, texts: list[str | None]) -> list[dict[str, Any]]:
        """Birden fazla mesajı toplu olarak sınıflandırır; boşları ve aynı metinleri tekilleştirir."""
        results: list[dict[str, Any] | None] = [None] * len(texts)
        text_to_indices: dict[str, list[int]] = {}
        unique_texts: list[str] = []

        for idx, raw_text in enumerate(texts):
            cleaned = "" if raw_text is None else str(raw_text).strip()
            if not cleaned:
                results[idx] = self.no_message_result()
            else:
                if cleaned not in text_to_indices:
                    text_to_indices[cleaned] = []
                    unique_texts.append(cleaned)
                text_to_indices[cleaned].append(idx)

        if unique_texts:
            unique_states = [{"body": t} for t in unique_texts]
            try:
                agent = self._ensure_agent()
                if hasattr(agent, "predict_batch") and len(unique_states) > 1:
                    raw_outputs = agent.predict_batch(
                        unique_states,
                        SUPPORT_QUESTIONS,
                        batch_size=32,
                    )
                else:
                    raw_outputs = [
                        agent.predict(state, SUPPORT_QUESTIONS) for state in unique_states
                    ]

                for text_val, raw_out in zip(unique_texts, raw_outputs):
                    try:
                        formatted = self._format_success(raw_out)
                    except Exception as item_exc:
                        formatted = self.failure_result(str(item_exc))
                    for pos in text_to_indices[text_val]:
                        results[pos] = copy.deepcopy(formatted)
            except Exception as exc:
                for text_val in unique_texts:
                    for pos in text_to_indices[text_val]:
                        results[pos] = self.failure_result(str(exc))

        return [r for r in results if r is not None]
