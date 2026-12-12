"""Kişiselleştirilmiş müdahale öneri kuralları ve bütçe/kapasite kısıtı modülü.

İlgili isterler: FR-026, FR-027, FR-028, FR-032, İK-003, İK-005.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

NO_INTERVENTION_MESSAGE = "Bu abone için müdahale önerisi bulunmuyor."


@dataclass(frozen=True)
class ScenarioConstraints:
    """Senaryo bazlı bütçe, kapasite, paket ücreti ve takip penceresi parametreleri (İK-002, İK-006)."""

    max_budget_try: float = 2500.0
    max_support_slots: int = 15
    # Takip penceresi başlangıcı ve süresi ekip kararına göre değiştirilebilir senaryo ayarlarıdır.
    followup_window_start_rule: str | None = None
    followup_window_days: int | None = None
    plan_monthly_prices: dict[str, float] = field(
        default_factory=lambda: {
            "Basic": 199.0,
            "Standard": 349.0,
            "Premium": 599.0,
        }
    )


def _offer_catalog(plan_price: float) -> dict[str, dict[str, Any]]:
    return {
        "vip_retention_bundle": {
            "offer_code": "vip_retention_bundle",
            "offer_title": "Özel Müşteri Temsilcisi Görüşmesi + %15 İndirim",
            "estimated_cost_try": round(plan_price * 0.15, 2),
            "support_slots_required": 1,
        },
        "retention_discount": {
            "offer_code": "retention_discount",
            "offer_title": "Özel Tutundurma İndirimi (%20 - 1 Ay)",
            "estimated_cost_try": round(plan_price * 0.20, 2),
            "support_slots_required": 0,
        },
        "technical_support_call": {
            "offer_code": "technical_support_call",
            "offer_title": "Öncelikli Teknik Destek Görüşmesi",
            "estimated_cost_try": 0.0,
            "support_slots_required": 1,
        },
        "flexible_payment_plan": {
            "offer_code": "flexible_payment_plan",
            "offer_title": "Esnek Ödeme Planı ve Fatura Desteği",
            "estimated_cost_try": 0.0,
            "support_slots_required": 1,
        },
        "guided_reengagement": {
            "offer_code": "guided_reengagement",
            "offer_title": "Kişiselleştirilmiş Kullanım Rehberi ve Hatırlatma",
            "estimated_cost_try": 0.0,
            "support_slots_required": 0,
        },
    }


def _select_candidate_offer(
    record: dict[str, Any],
    churn_result: dict[str, Any],
    loyalty_result: dict[str, Any],
    laya_result: dict[str, Any],
    constraints: ScenarioConstraints,
) -> tuple[dict[str, Any] | None, list[str], str]:
    """Kural tabanlı birincil teklif adayını ve gerekçesini seçer."""
    if churn_result.get("status") != "completed" or loyalty_result.get("status") != "completed":
        return None, [], "Risk veya sadakat değerlendirmesi tamamlanamadığı için müdahale önerisi üretilmedi."

    risk_level = str(churn_result["risk_level"])
    plan = str(record.get("subscription_plan", "Basic")).strip()
    plan_price = constraints.plan_monthly_prices.get(plan, 199.0)
    catalog = _offer_catalog(plan_price)

    usage = loyalty_result["usage_continuity"]
    payment = loyalty_result["payment_regularity"]
    tenure = loyalty_result["subscription_tenure"]

    msg_cat = laya_result.get("category")
    cancel_intent = laya_result.get("cancellation_intent")

    has_late_payment = bool(payment["has_data"] and payment["late_payments_last_90d"] > 0)
    has_payment_msg = msg_cat == "Ödeme"
    has_payment_issue = has_late_payment or has_payment_msg
    has_tech_issue = msg_cat == "Teknik Sorun"
    has_cancel_signal = (msg_cat == "İptal Talebi") or (cancel_intent == "Evet")
    has_usage_drop = usage["trend"] in ("Düşüş", "Hareketsiz")

    signals: list[str] = list(churn_result.get("risk_signals", []))
    if msg_cat and msg_cat not in ("Belirlenemedi",):
        signals.append(f"Destek mesajı sınıfı: {msg_cat}")
    if cancel_intent == "Evet":
        signals.append("Destek mesajında iptal niyeti tespit edildi")
    if tenure["level"] in ("Yerleşik", "Uzun Süreli"):
        signals.append(f"Sadakat süresi: {tenure['summary']}")

    if risk_level == "Düşük" and not (has_cancel_signal or has_tech_issue or has_payment_issue):
        return None, [], NO_INTERVENTION_MESSAGE

    risk_phrase_map = {
        "Yüksek": "Yüksek ayrılma riski",
        "Orta": "Orta düzey ayrılma riski",
        "Düşük": "Düşük ayrılma riski",
    }
    risk_phrase = risk_phrase_map.get(risk_level, f"{risk_level} risk")

    if has_late_payment and has_payment_msg:
        payment_phrase = "son 90 gündeki ödeme gecikmesi ve ödeme/fatura içerikli destek mesajı"
    elif has_late_payment:
        payment_phrase = "son 90 gündeki ödeme gecikmesi"
    else:
        payment_phrase = "ödeme/fatura içerikli destek mesajı"

    if risk_level == "Yüksek":
        if has_cancel_signal and plan == "Premium":
            rationale = (
                "Yüksek ayrılma riski, destek mesajındaki iptal niyeti/talebi ve Premium paket "
                "önceliği nedeniyle birebir temsilci görüşmesi ve %15 indirim önerildi."
            )
            return catalog["vip_retention_bundle"], signals, rationale
        if has_tech_issue:
            rationale = (
                "Yüksek ayrılma riski ve destek mesajındaki teknik sorun bildirimi "
                "nedeniyle öncelikli teknik destek görüşmesi önerildi."
            )
            return catalog["technical_support_call"], signals, rationale
        if has_usage_drop and usage["logins_last_30d"] <= 2 and not has_payment_issue:
            rationale = (
                "Yüksek ayrılma riski ve son 30 gündeki belirgin kullanım düşüşü "
                "nedeniyle öncelikli destek görüşmesi önerildi."
            )
            return catalog["technical_support_call"], signals, rationale
        if has_payment_issue:
            rationale = (
                f"Yüksek ayrılma riski ve {payment_phrase} nedeniyle "
                "esnek ödeme planı ve fatura desteği önerildi."
            )
            return catalog["flexible_payment_plan"], signals, rationale
        if has_cancel_signal:
            rationale = (
                "Yüksek ayrılma riski ve destek mesajındaki iptal sinyali nedeniyle "
                "aboneliği korumaya yönelik %20 tutundurma indirimi önerildi."
            )
        elif has_usage_drop:
            rationale = (
                "Yüksek ayrılma riski ve kullanım düşüşü sinyali nedeniyle aboneliği "
                "korumaya yönelik %20 tutundurma indirimi önerildi."
            )
        else:
            rationale = (
                "Yüksek ayrılma riski skoru nedeniyle aboneliği korumaya yönelik "
                "%20 tutundurma indirimi önerildi."
            )
        return catalog["retention_discount"], signals, rationale

    if has_tech_issue:
        rationale = (
            f"{risk_phrase} ve destek mesajındaki teknik sorun bildirimi nedeniyle "
            "öncelikli teknik destek görüşmesi önerildi."
        )
        return catalog["technical_support_call"], signals, rationale
    if has_payment_issue:
        rationale = (
            f"{risk_phrase} ve {payment_phrase} nedeniyle esnek ödeme planı ve "
            "fatura desteği önerildi."
        )
        return catalog["flexible_payment_plan"], signals, rationale
    if has_cancel_signal:
        rationale = (
            f"{risk_phrase} ve destek mesajındaki iptal niyeti sinyali nedeniyle "
            "%20 tutundurma indirimi önerildi."
        )
        return catalog["retention_discount"], signals, rationale
    if has_usage_drop:
        rationale = (
            f"{risk_phrase} ve kullanım düşüşü ({usage['trend']}) sinyali nedeniyle "
            "kişiselleştirilmiş kullanım rehberi ve hatırlatma önerildi."
        )
    else:
        rationale = (
            f"{risk_phrase} nedeniyle abonelik bağlılığını desteklemek amacıyla "
            "kişiselleştirilmiş kullanım rehberi ve hatırlatma önerildi."
        )
    return catalog["guided_reengagement"], signals, rationale


def recommend_batch(
    items: list[dict[str, Any]],
    constraints: ScenarioConstraints | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Tüm aboneler için bütçe ve destek kapasitesi sınırlarını uygulayarak öneri üretir (FR-027)."""
    cfg = ScenarioConstraints() if constraints is None else constraints

    risk_rank_map = {"Yüksek": 3, "Orta": 2, "Düşük": 1}
    indexed = list(enumerate(items))
    indexed.sort(
        key=lambda pair: (
            -(risk_rank_map.get(str(pair[1]["churn"].get("risk_level")), 0)),
            -(float(pair[1]["churn"].get("churn_probability") or 0.0)),
            -(int((pair[1]["loyalty"].get("plan_priority") or {}).get("rank") or 0)),
            -(float(pair[1]["loyalty"].get("combined_loyalty_score") or 0.0)),
        )
    )

    remaining_budget = float(cfg.max_budget_try)
    remaining_slots = int(cfg.max_support_slots)
    recommendations: list[dict[str, Any] | None] = [None] * len(items)
    downgraded_count = 0

    for idx, item in indexed:
        rec = item["record"]
        churn = item["churn"]
        loyalty = item["loyalty"]
        laya_res = item["laya"]

        offer, signals, rationale = _select_candidate_offer(rec, churn, loyalty, laya_res, cfg)
        if offer is None:
            recommendations[idx] = {
                "has_recommendation": False,
                "offer_code": None,
                "offer_title": None,
                "estimated_cost_try": 0.0,
                "support_slots_required": 0,
                "based_on_signals": signals,
                "rationale": rationale,
                "constraint_applied": False,
                "message": rationale,
            }
            continue

        plan = str(rec.get("subscription_plan", "Basic")).strip()
        catalog = _offer_catalog(cfg.plan_monthly_prices.get(plan, 199.0))
        cost = float(offer["estimated_cost_try"])
        slots = int(offer["support_slots_required"])
        constraint_applied = False

        if cost > remaining_budget or slots > remaining_slots:
            fallback = catalog["guided_reengagement"]
            offer = fallback
            cost = 0.0
            slots = 0
            constraint_applied = True
            downgraded_count += 1
            rationale = (
                f"{rationale} (Senaryo bütçe/destek kapasitesi sınırı nedeniyle "
                "sıfır maliyetli kullanım rehberi önerisine uyarlandı.)"
            )

        remaining_budget = round(remaining_budget - cost, 2)
        remaining_slots -= slots

        recommendations[idx] = {
            "has_recommendation": True,
            "offer_code": offer["offer_code"],
            "offer_title": offer["offer_title"],
            "estimated_cost_try": cost,
            "support_slots_required": slots,
            "based_on_signals": signals,
            "rationale": rationale,
            "constraint_applied": constraint_applied,
            "message": offer["offer_title"],
        }

    budget_summary = {
        "max_budget_try": cfg.max_budget_try,
        "used_budget_try": round(cfg.max_budget_try - remaining_budget, 2),
        "remaining_budget_try": remaining_budget,
        "max_support_slots": cfg.max_support_slots,
        "used_support_slots": cfg.max_support_slots - remaining_slots,
        "remaining_support_slots": remaining_slots,
        "downgraded_due_to_constraints": downgraded_count,
        "followup_settings": {
            "configurable": True,
            "followup_window_start_rule": cfg.followup_window_start_rule,
            "followup_window_days": cfg.followup_window_days,
        },
    }
    return [r for r in recommendations if r is not None], budget_summary
