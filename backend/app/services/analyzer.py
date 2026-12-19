"""Analiz bileşeni arayüzü ve testlerde kullanılan sahte uygulama.

Gerçek analiz Alp Eren'in `ml.analyzer.SubscriberAnalyzer` sınıfıdır; `real_analyzer.py` bağlar.
`FakeAnalyzer` yalnız `ANALYZER=fake` seçilirse kullanılır. İkisi aynı sözleşmeye uyar:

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

# Alp Eren'in senaryo varsayımındaki aylık fiyatlar (TL).
PLAN_PRICES = {"Basic": 199.0, "Standard": 349.0, "Premium": 599.0}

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


class AnalyzerUnavailable(Exception):
    """Analiz modeli yüklenemedi. Mesaj kullanıcıya gösterilebilir."""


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
        "laya_scores": {
            "category_probabilities": {
                name: 0.9 if name == category else 0.1
                for name in ("Ödeme", "Teknik Sorun", "İptal Talebi", "Diğer")
            },
            "cancellation_intent_probability": 0.9 if wants_cancel else 0.1,
        },
        "error": None,
    }


def _usage(last: int, prev: int, minutes: int) -> dict[str, Any]:
    score = round(min(100.0, last * 5 + minutes / 10), 1)
    if last == 0:
        trend = "Hareketsiz"
    elif prev > 0 and last <= prev * 0.70:
        trend = "Düşüş"
    elif prev > 0 and last >= prev * 1.15:
        trend = "Artış"
    else:
        trend = "İstikrarlı"
    return {
        "score": score,
        "level": "Yüksek" if score >= 65 else "Orta" if score >= 35 else "Düşük",
        "trend": trend,
        "summary": f"Son 30 günde {last} giriş / {minutes} dk (önceki 30 gün: {prev} giriş).",
    }


def _tenure(days: int) -> dict[str, Any]:
    if days < 60:
        level = "Yeni"
    elif days < 180:
        level = "Gelişen"
    elif days < 365:
        level = "Yerleşik"
    else:
        level = "Uzun Süreli"
    return {"days": days, "months": round(days / 30.4375, 1), "level": level}


def _payment(due: int, late: int) -> dict[str, Any]:
    if due == 0:
        return {"has_data": False, "status": "Veri yok", "score": None, "on_time_rate": None}
    rate = round((due - late) / due, 4)
    status = "Düzenli" if late == 0 else "Kısmen Düzenli" if rate >= 0.5 else "Düzensiz"
    return {"has_data": True, "status": status, "score": round(rate * 100, 1), "on_time_rate": rate}


def _option(
    code: str, title: str, *, cost: float, slots: int, gain: float, plan_price: float
) -> dict[str, Any]:
    benefit = round(plan_price * 2.25 * gain, 2)  # brüt katkı payı 0,75 × 3 ay
    return {
        "offer_code": code,
        "offer_title": title,
        "estimated_cost_try": cost,
        "support_slots_required": slots,
        "expected_retention_gain": round(gain, 4),
        "expected_economic_benefit_try": benefit,
        "expected_net_benefit_try": round(benefit - cost - 49.0 * slots, 2),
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
            "usage_continuity": _usage(last, prev, usage),
            "subscription_tenure": _tenure((snapshot - started).days),
            "payment_regularity": _payment(due, late),
            "combined_loyalty_score": round(100 * (1 - probability), 1),
        },
        "support_message_analysis": message,
    }


def _recommend(results: list[dict[str, Any]]) -> None:
    """Her abonenin en güncel kaydına risk düzeyine göre öneri ekler.

    Yüksek riskli Premium abone, bütçe ve destek hakkı yettiği sürece VIP paketini; diğer orta
    ve yüksek riskli aboneler kaynak gerektirmeyen rehberi alır.
    """
    budget, slots = 2500.0, 15
    newest: dict[str, str] = {}
    for item in results:
        key = item["subscriber_id"]
        newest[key] = max(newest.get(key, ""), item["snapshot_date"])

    for item in results:
        risk = item["churn"]["risk_level"]
        recommendation: dict[str, Any] = {
            "has_recommendation": False,
            "offer_code": None,
            "offer_title": None,
            "expected_net_benefit_try": 0.0,
            "based_on_signals": item["churn"]["risk_signals"],
            "rationale": "Düşük risk; müdahale önerilmedi.",
            "selection_method": FakeAnalyzer.info.selection_algorithm_name,
            "constraint_applied": False,
            "evaluated_alternatives": [],
        }
        item["intervention_recommendation"] = recommendation
        if item["snapshot_date"] != newest[item["subscriber_id"]]:
            recommendation["rationale"] = "Öneri yalnız abonenin en güncel kaydı için üretilir."
            continue
        if risk == "Düşük":
            continue

        price = PLAN_PRICES[item["subscription_plan"]]
        probability = item["churn"]["churn_probability"]
        options = [
            _option(
                "guided_reengagement",
                "Kişiselleştirilmiş Kullanım Rehberi ve Hatırlatma",
                cost=0.0,
                slots=0,
                gain=probability * 0.08,
                plan_price=price,
            )
        ]
        chosen = options[0]
        if risk == "Yüksek" and item["subscription_plan"] == "Premium":
            vip = _option(
                "vip_retention_bundle",
                "Özel Müşteri Temsilcisi Görüşmesi + %15 İndirim",
                cost=round(price * 0.15, 2),
                slots=1,
                gain=probability * 0.47,
                plan_price=price,
            )
            options.append(vip)
            if vip["estimated_cost_try"] <= budget and slots >= 1:
                chosen = vip
                budget -= vip["estimated_cost_try"]
                slots -= 1
            else:
                recommendation["constraint_applied"] = True
        for option in options:
            option["selected"] = option is chosen
            option["elimination_reason"] = (
                None if option is chosen else "Sahte analizörün risk kuralı başka seçeneği seçti."
            )
        recommendation.update(
            has_recommendation=True,
            offer_code=chosen["offer_code"],
            offer_title=chosen["offer_title"],
            expected_net_benefit_try=chosen["expected_net_benefit_try"],
            rationale=f"{risk} ayrılma riski nedeniyle örnek öneri üretildi.",
            evaluated_alternatives=options,
        )


class FakeAnalyzer:
    """Model kurulmadan çalışan, belirlenimci sahte analizör."""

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
        _recommend(subscribers)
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
