"""Laya Multilingual destek mesajı sınıflandırma ve iptal niyeti modülü.

İlgili isterler: FR-010, FR-011, FR-012, NFR-020, İK-003, §4.2 Tablo 10.
"""

from __future__ import annotations

import copy
import math
import numbers
import os
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCAL_HF_CACHE = PROJECT_ROOT / ".hf_cache"
PARENT_HF_CACHE = PROJECT_ROOT.parent / ".hf_cache"

LAYA_MODEL_ID = "convaiinnovations/laya-multilingual"
LAYA_REVISION = "1720e3e"

MESSAGE_CATEGORIES: tuple[str, ...] = (
    "Ödeme",
    "Teknik Sorun",
    "İptal Talebi",
    "Diğer",
)

CATEGORY_THRESHOLDS: dict[str, float] = {
    "Ödeme": 0.45,
    "Teknik Sorun": 0.80,
    "İptal Talebi": 0.72,
}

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
}


def _validate_unit_score(value: Any, label: str) -> float:
    """Ham skorun sonlu, sayısal (bool olmayan) ve [0, 1] aralığında olduğunu doğrular."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"Geçersiz Laya skoru ({label}): sayısal değil ({value!r}).")
    score = float(value)
    if not math.isfinite(score) or not (0.0 <= score <= 1.0):
        raise ValueError(f"Geçersiz Laya skoru ({label}): [0, 1] dışında veya sonlu değil ({score!r}).")
    return score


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
        if "HF_HOME" not in os.environ:
            for cache_dir in (LOCAL_HF_CACHE, PARENT_HF_CACHE):
                if cache_dir.exists():
                    os.environ["HF_HOME"] = str(cache_dir)
                    os.environ.setdefault("HF_HUB_OFFLINE", "1")
                    break
        import laya

        self._agent = laya.load(
            self.model_id,
            revision=self.revision,
            device=self.device,
            fast=True,
        )
        return self._agent

    def _format_success(self, raw_result: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(raw_result, dict) or not isinstance(raw_result.get("answers"), dict):
            raise ValueError("Laya yanıt yapısı geçersiz: 'answers' sözlüğü bulunamadı.")
        answers = raw_result["answers"]

        if "category" in answers:
            cat_ans = answers["category"]
            if not isinstance(cat_ans, dict) or "choice" not in cat_ans:
                raise ValueError("Laya 'category' yanıtı eksik veya geçersiz.")
            category = str(cat_ans["choice"])
            raw_probs = cat_ans.get("probabilities")
            if not isinstance(raw_probs, dict):
                raise ValueError("Laya 'category.probabilities' sözlüğü eksik veya geçersiz.")
            cat_probs: dict[str, float] = {}
            for cat in MESSAGE_CATEGORIES:
                if cat not in raw_probs:
                    raise ValueError(f"Laya kategori olasılığı eksik: '{cat}'.")
                cat_probs[cat] = round(_validate_unit_score(raw_probs[cat], cat), 4)
        else:
            primary_cats = ("Ödeme", "Teknik Sorun", "İptal Talebi")
            raw_primary: dict[str, float] = {}
            for cat in primary_cats:
                ans = answers.get(cat)
                if not isinstance(ans, dict) or "noul" not in ans:
                    raise ValueError(f"Laya '{cat}' noul skoru eksik.")
                raw_primary[cat] = _validate_unit_score(ans["noul"], cat)
            cat_probs = {cat: round(raw_primary[cat], 4) for cat in primary_cats}
            scaled_scores = {
                cat: (raw_primary[cat] - CATEGORY_THRESHOLDS[cat]) / (1.0 - CATEGORY_THRESHOLDS[cat])
                for cat in primary_cats
                if raw_primary[cat] >= CATEGORY_THRESHOLDS[cat]
            }
            if scaled_scores:
                category = max(scaled_scores, key=lambda c: scaled_scores[c])
            else:
                category = "Diğer"
            other_raw = max(0.0, 1.0 - max(raw_primary.values()))
            cat_probs["Diğer"] = round(_validate_unit_score(other_raw, "Diğer"), 4)

        if category not in MESSAGE_CATEGORIES:
            raise ValueError(f"Beklenmeyen Laya kategorisi: {category}")

        intent_ans = answers["cancellation_intent"] if "cancellation_intent" in answers else answers.get("İptal Talebi")
        if not isinstance(intent_ans, dict) or "noul" not in intent_ans:
            raise ValueError("Laya iptal niyeti noul skoru eksik.")
        intent_prob = _validate_unit_score(intent_ans["noul"], "cancellation_intent")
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
            raw_outputs: list[Any] | None = None
            batch_error: Exception | None = None

            try:
                agent = self._ensure_agent()
            except Exception as exc:
                for text_val in unique_texts:
                    for pos in text_to_indices[text_val]:
                        results[pos] = self.failure_result(str(exc))
                agent = None

            if agent is not None:
                if hasattr(agent, "predict_batch") and len(unique_states) > 1:
                    try:
                        try:
                            candidate_outputs = agent.predict_batch(
                                unique_states,
                                SUPPORT_QUESTIONS,
                                batch_size=32,
                                max_len=128,
                                sort_by_length=True,
                            )
                        except TypeError:
                            candidate_outputs = agent.predict_batch(
                                unique_states,
                                SUPPORT_QUESTIONS,
                                batch_size=32,
                            )
                        if (
                            isinstance(candidate_outputs, list)
                            and len(candidate_outputs) == len(unique_states)
                        ):
                            raw_outputs = candidate_outputs
                    except Exception as exc:
                        batch_error = exc

                if raw_outputs is not None:
                    for text_val, raw_out in zip(unique_texts, raw_outputs):
                        try:
                            formatted = self._format_success(raw_out)
                        except Exception as item_exc:
                            formatted = self.failure_result(str(item_exc))
                        for pos in text_to_indices[text_val]:
                            results[pos] = copy.deepcopy(formatted)
                else:
                    # Eksik veya başarısız toplu çıktıda her benzersiz metin için tekil yedek çıkarım çalıştır.
                    for text_val, state in zip(unique_texts, unique_states):
                        try:
                            raw_out = agent.predict(state, SUPPORT_QUESTIONS)
                            formatted = self._format_success(raw_out)
                        except Exception as item_exc:
                            err_text = str(item_exc) if str(item_exc) else str(batch_error or "Laya tekil çıkarım hatası")
                            formatted = self.failure_result(err_text)
                        for pos in text_to_indices[text_val]:
                            results[pos] = copy.deepcopy(formatted)

        final_results = [
            r
            if r is not None
            else self.failure_result("Destek mesajı için sonuç hizalaması üretilemedi.")
            for r in results
        ]
        assert len(final_results) == len(texts)
        return final_results
