"""Analiz bileşeni arayüzü ve geçici sahte uygulama.

Gerçek analiz Alp Eren'in `ml.analyzer.SubscriberAnalyzer` sınıfıdır (`feat/ml-analysis`).
O dal main'e birleşene kadar arka uç `FakeAnalyzer` ile çalışır.
İkisi aynı sözleşmeye uyar:

    analyze_batch(records: list[dict[str, str]]) -> {"summary": {...}, "subscribers": [...]}

Girdi, Alp Eren'in demo akışında olduğu gibi CSV'den okunmuş metin satırlarıdır
(`csv.DictReader` biçimi). Bu yüzden tipli kayıt önce `record_to_analyzer_input` ile
metne çevrilir.

`FakeAnalyzer` basit ve belirlenimci kurallarla çıktı üretir. Sonuçları gerçek model
çıktısı değildir; API yanıtında sonuçların kendisi yer almaz, yalnız analizin durumu döner.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from app.services.csv_import import SubscriberRecord

# Alp Eren'in doğrulama verisinden seçtiği eşikler (ml/artifacts/sample_outputs.json).
FAKE_RISK_THRESHOLDS = {"low_max": 0.16, "medium_max": 0.54}

NO_MESSAGE_STATUS = "Destek mesajı yok"
CLASSIFIED_STATUS = "Sınıflandırıldı"

_CANCEL_WORDS = ("iptal", "ayrıl", "vazgeç", "kapat")
_PAYMENT_WORDS = ("ödeme", "fatura", "ücret", "kart")
_TECH_WORDS = ("hata", "açılmıyor", "çalışmıyor", "donuyor", "yavaş", "bağlan")


@dataclass(frozen=True)
class AnalyzerInfo:
    """Analiz açılırken `analysis_runs` tablosuna yazılan model ve algoritma bilgisi."""

    churn_model_name: str
    churn_model_version: str
    laya_model_version: str | None
    selection_algorithm_name: str
    """`analysis_runs` kısıtındaki adlardan biri olmalıdır (ör. value_cost_greedy)."""
    selection_algorithm_version: str


class Analyzer(Protocol):
    @property
    def info(self) -> AnalyzerInfo: ...

    def analyze_batch(self, records: list[dict[str, str]]) -> dict[str, Any]: ...


def record_to_analyzer_input(record: SubscriberRecord) -> dict[str, str]:
    """Tipli kaydı analizörün beklediği CSV satırı biçimine çevirir."""
    last_login = (
        record.last_login_at.isoformat().replace("+00:00", "Z") if record.last_login_at else ""
    )
    return {
        "subscriber_id": record.subscriber_id,
        "full_name": record.full_name,
        "snapshot_date": record.snapshot_date.isoformat(),
        "last_login_at": last_login,
        "logins_last_30d": str(record.logins_last_30d),
        "logins_prev_30d": str(record.logins_prev_30d),
        "usage_minutes_last_30d": str(record.usage_minutes_last_30d),
        "subscription_started_at": record.subscription_started_at.isoformat(),
        "payments_due_last_90d": str(record.payments_due_last_90d),
        "late_payments_last_90d": str(record.late_payments_last_90d),
        "latest_support_message": record.latest_support_message or "",
        "subscription_plan": record.subscription_plan,
    }


def _risk_level(probability: float) -> str:
    if probability <= FAKE_RISK_THRESHOLDS["low_max"]:
        return "Düşük"
    if probability <= FAKE_RISK_THRESHOLDS["medium_max"]:
        return "Orta"
    return "Yüksek"


def _classify_message(message: str) -> dict[str, Any]:
    if not message.strip():
        return {
            "status": NO_MESSAGE_STATUS,
            "category": None,
            "cancellation_intent": None,
            "rationale": "Aboneye ait destek mesajı bulunmuyor.",
            "laya_scores": None,
            "error": None,
        }
    text = message.casefold()
    wants_cancel = any(w in text for w in _CANCEL_WORDS)
    if wants_cancel:
        category = "İptal Talebi"
    elif any(w in text for w in _PAYMENT_WORDS):
        category = "Ödeme"
    elif any(w in text for w in _TECH_WORDS):
        category = "Teknik Sorun"
    else:
        category = "Diğer"
    intent = "Evet" if wants_cancel else "Hayır"
    return {
        "status": CLASSIFIED_STATUS,
        "category": category,
        "cancellation_intent": intent,
        "rationale": f"Mesaj '{category}' kategorisinde sınıflandırıldı; iptal niyeti '{intent}' olarak işaretlendi.",
        "laya_scores": None,
        "error": None,
    }


def _analyze_one(row: dict[str, str]) -> dict[str, Any]:
    last = int(row["logins_last_30d"])
    prev = int(row["logins_prev_30d"])
    usage = int(row["usage_minutes_last_30d"])
    due = int(row["payments_due_last_90d"])
    late = int(row["late_payments_last_90d"])
    snapshot = date.fromisoformat(row["snapshot_date"])
    started = date.fromisoformat(row["subscription_started_at"])
    message = _classify_message(row["latest_support_message"])

    signals: list[str] = []
    probability = 0.08
    if prev > 0 and last < prev:
        drop = (prev - last) / prev
        probability += 0.35 * drop
        if drop >= 0.5:
            signals.append(f"Giriş sıklığı önceki döneme göre belirgin düştü ({prev} -> {last})")
    elif prev == 0 and last == 0:
        probability += 0.30
        signals.append("Son 60 günde hiç giriş yok")
    if usage < 60:
        probability += 0.10
        signals.append(f"Aylık kullanım süresi çok düşük ({usage} dk)")
    if due > 0 and late > 0:
        probability += 0.30 * late / due
        signals.append(f"Son 90 günde {late}/{due} gecikmiş ödeme")
    if message["cancellation_intent"] == "Evet":
        probability += 0.10
        signals.append("Destek mesajında iptal niyeti tespit edildi")
    probability = round(min(probability, 0.95), 4)
    risk_level = _risk_level(probability)

    on_time_rate = round((due - late) / due, 4) if due else None
    tenure_days = (snapshot - started).days
    usage_score = round(min(100.0, last * 5 + usage / 10), 1)
    loyalty_score = round(100 * (1 - probability), 1)

    has_offer = risk_level != "Düşük"
    return {
        "subscriber_id": row["subscriber_id"],
        "full_name": row["full_name"],
        "snapshot_date": row["snapshot_date"],
        "subscription_plan": row["subscription_plan"],
        "churn": {
            "status": "completed",
            "churn_probability": probability,
            "risk_level": risk_level,
            "risk_signals": signals,
            "primary_risk_signal": signals[0] if signals else None,
            "error": None,
        },
        "loyalty": {
            "status": "completed",
            "error": None,
            "usage_continuity": {"score": usage_score, "logins_last_30d": last, "logins_prev_30d": prev},
            "subscription_tenure": {"days": tenure_days},
            "payment_regularity": {"has_data": due > 0, "on_time_rate": on_time_rate},
            "combined_loyalty_score": loyalty_score,
        },
        "support_message_analysis": message,
        "intervention_recommendation": {
            "has_recommendation": has_offer,
            "offer_code": "fake_retention_call" if has_offer else None,
            "offer_title": "Müşteri temsilcisi araması (örnek öneri)" if has_offer else None,
            "based_on_signals": signals,
            "rationale": (
                f"{risk_level} ayrılma riski nedeniyle örnek öneri üretildi."
                if has_offer
                else "Düşük risk; müdahale önerilmedi."
            ),
        },
    }


class FakeAnalyzer:
    """Gerçek model gelene kadar kullanılan, belirlenimci sahte analizör."""

    # Önerileri yalnız risk düzeyine baktığı için seçim yöntemi `legacy_risk_rule` olur.
    info = AnalyzerInfo(
        churn_model_name="fake",
        churn_model_version="0",
        laya_model_version=None,
        selection_algorithm_name="legacy_risk_rule",
        selection_algorithm_version="0",
    )

    def analyze_batch(self, records: list[dict[str, str]]) -> dict[str, Any]:
        subscribers = [_analyze_one(row) for row in records]
        messages = [s["support_message_analysis"]["status"] for s in subscribers]
        return {
            "summary": {
                "analyzer": "fake",
                "total_subscribers": len(subscribers),
                "churn_completed": len(subscribers),
                "churn_failed": 0,
                "loyalty_completed": len(subscribers),
                "loyalty_failed": 0,
                "laya_classified": messages.count(CLASSIFIED_STATUS),
                "laya_no_message": messages.count(NO_MESSAGE_STATUS),
                "laya_failed": 0,
                "recommendations_created": sum(
                    1 for s in subscribers if s["intervention_recommendation"]["has_recommendation"]
                ),
                "risk_thresholds": dict(FAKE_RISK_THRESHOLDS),
            },
            "subscribers": subscribers,
        }
