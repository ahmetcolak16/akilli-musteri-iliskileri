"""Kişiselleştirilmiş çok seçenekli müdahale öneri kuralları, ekonomik fayda hesabı ve kısıt ayarları.

İlgili isterler: FR-026, FR-027, FR-028, FR-032, İK-002, İK-003, İK-005, İK-006.

Önemli Bilimsel Not:
    Müdahale başarı olasılıkları (`effectiveness_priors`) bu aşamada gerçek A/B testlerinden
    öğrenilmiş nedensel etkiler değil, değiştirilebilir sentetik senaryo varsayımlarıdır.
    Abonenin ayrılma olasılığı (`churn_probability`) hiçbir zaman doğrudan müdahale başarı
    olasılığı olarak kullanılmaz.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

NO_INTERVENTION_MESSAGE = "Bu abone için müdahale önerisi bulunmuyor."
PROJECT_ROOT = Path(__file__).resolve().parent.parent
LAYA_LABELS: tuple[str, ...] = ("Ödeme", "Teknik Sorun", "İptal Talebi", "Diğer")


def _default_effectiveness_priors() -> dict[str, dict[str, float]]:
    """Değiştirilebilir sentetik müdahale etkililik varsayımları (gerçek A/B verisi değildir)."""
    return {
        "guided_reengagement": {"matched": 0.08, "unmatched": 0.03},
        "retention_discount": {"matched": 0.28, "unmatched": 0.20},
        "technical_support_call": {"matched": 0.42, "unmatched": 0.05},
        "flexible_payment_plan": {"matched": 0.42, "unmatched": 0.06},
        "vip_retention_bundle": {"matched": 0.50, "unmatched": 0.30},
    }


@dataclass(frozen=True)
class ScenarioConstraints:
    """Senaryo bazlı bütçe, kapasite, ekonomi, etkililik ve takip penceresi parametreleri."""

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
    # Ekonomik fayda parametreleri (brüt katkı payı * elde tutma ufku; gelir doğrudan kâr sayılmaz).
    gross_contribution_margin: float = 0.75
    retention_horizon_months: float = 3.0
    support_slot_opportunity_cost_try: float = 49.0
    guided_reengagement_ops_cost_try: float = 2.0
    # Değiştirilebilir sentetik senaryo başarı varsayımları (gerçek A/B verisi toplanana kadar).
    effectiveness_priors: dict[str, dict[str, float]] = field(
        default_factory=_default_effectiveness_priors
    )


@dataclass(frozen=True)
class CandidateOffer:
    """Tek bir abone için değerlendirilen uygun müdahale alternatifi."""

    offer_code: str
    offer_title: str
    estimated_cost_try: float
    support_slots_required: int
    support_opportunity_cost_try: float
    ops_cost_try: float
    total_economic_cost_try: float
    estimated_effectiveness: float
    expected_retention_gain: float
    expected_economic_benefit_try: float
    expected_net_benefit_try: float
    rationale: str
    eligibility_reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "offer_code": self.offer_code,
            "offer_title": self.offer_title,
            "estimated_cost_try": self.estimated_cost_try,
            "support_slots_required": self.support_slots_required,
            "support_opportunity_cost_try": self.support_opportunity_cost_try,
            "ops_cost_try": self.ops_cost_try,
            "total_economic_cost_try": self.total_economic_cost_try,
            "estimated_effectiveness": self.estimated_effectiveness,
            "expected_retention_gain": self.expected_retention_gain,
            "estimated_retention_lift": self.expected_retention_gain,
            "expected_economic_benefit_try": self.expected_economic_benefit_try,
            "expected_net_benefit_try": self.expected_net_benefit_try,
            "rationale": self.rationale,
            "eligibility_reason": self.eligibility_reason,
        }


def load_dev_nlp_posterior(eval_json_path: Path | None = None) -> dict[str, Any] | None:
    """Yalnızca geliştirme (Dev) Laya değerlendirme matrisinden sızıntısız sonsal olasılıkları yükler.

    Holdout değerlendirme matrisini kesinlikle okumaz. Dosya yoksa `None` döndürür.
    """
    path = (
        PROJECT_ROOT / "ml" / "artifacts" / "laya_evaluation.json"
        if eval_json_path is None
        else Path(eval_json_path)
    )
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cat_cm = data["category_metrics"]["confusion_matrix"]
        intent_cm = data["cancellation_intent_metrics"]["confusion_matrix"]
        alpha = 0.5
        # Satır = gerçek sınıf, Sütun = tahmin edilen sınıf -> Sütun normalizasyonu ile P(true | pred)
        n_cls = len(cat_cm)
        cat_posterior: list[list[float]] = []
        col_totals = [sum(float(cat_cm[r][c]) + alpha for r in range(n_cls)) for c in range(n_cls)]
        for pred_idx in range(n_cls):
            denom = col_totals[pred_idx] if col_totals[pred_idx] > 0 else 1.0
            cat_posterior.append(
                [round((float(cat_cm[true_idx][pred_idx]) + alpha) / denom, 6) for true_idx in range(n_cls)]
            )

        tp, fn = float(intent_cm[0][0]), float(intent_cm[0][1])
        fp, tn = float(intent_cm[1][0]), float(intent_cm[1][1])
        p_yes_given_evet = (tp + alpha) / (tp + fp + 2.0 * alpha)
        p_yes_given_hayir = (fn + alpha) / (fn + tn + 2.0 * alpha)
        return {
            "cat_cm": cat_cm,
            "cat_posterior": cat_posterior,
            "intent_cm": intent_cm,
            "intent_posterior_evet": p_yes_given_evet,
            "intent_posterior_hayir": p_yes_given_hayir,
        }
    except Exception:
        return None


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


def _extract_signal_context(
    record: dict[str, Any],
    churn_result: dict[str, Any],
    loyalty_result: dict[str, Any],
    laya_result: dict[str, Any],
) -> dict[str, Any]:
    usage = loyalty_result["usage_continuity"]
    payment = loyalty_result["payment_regularity"]
    tenure = loyalty_result["subscription_tenure"]

    laya_ok = laya_result.get("status") == "Sınıflandırıldı"
    msg_cat = laya_result.get("category") if laya_ok else None
    cancel_intent = laya_result.get("cancellation_intent") if laya_ok else None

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

    risk_level = str(churn_result["risk_level"])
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

    return {
        "risk_level": risk_level,
        "risk_phrase": risk_phrase,
        "usage": usage,
        "payment": payment,
        "tenure": tenure,
        "laya_ok": laya_ok,
        "msg_cat": msg_cat,
        "cancel_intent": cancel_intent,
        "has_late_payment": has_late_payment,
        "has_payment_msg": has_payment_msg,
        "has_payment_issue": has_payment_issue,
        "has_tech_issue": has_tech_issue,
        "has_cancel_signal": has_cancel_signal,
        "has_usage_drop": has_usage_drop,
        "payment_phrase": payment_phrase,
        "signals": signals,
    }


def _build_offer_rationale(
    offer_code: str,
    plan: str,
    ctx: dict[str, Any],
) -> str:
    """Sadece gerçekten tespit edilmiş sinyallere dayalı Türkçe gerekçe üretir."""
    risk_phrase = ctx["risk_phrase"]
    has_cancel = ctx["has_cancel_signal"]
    has_usage_drop = ctx["has_usage_drop"]
    has_tech = ctx["has_tech_issue"]
    has_payment = ctx["has_payment_issue"]
    payment_phrase = ctx["payment_phrase"]
    usage = ctx["usage"]

    if offer_code == "vip_retention_bundle":
        if has_cancel:
            return (
                f"{risk_phrase}, destek mesajındaki iptal niyeti/talebi ve {plan} paket "
                "önceliği nedeniyle birebir temsilci görüşmesi ve %15 indirim önerildi."
            )
        return (
            f"{risk_phrase} ve {plan} paket önceliği nedeniyle birebir temsilci "
            "görüşmesi ve %15 indirim önerildi."
        )

    if offer_code == "technical_support_call":
        if has_tech:
            return (
                f"{risk_phrase} ve destek mesajındaki teknik sorun bildirimi nedeniyle "
                "öncelikli teknik destek görüşmesi önerildi."
            )
        return (
            f"{risk_phrase} ve son 30 gündeki belirgin kullanım düşüşü nedeniyle "
            "öncelikli teknik destek görüşmesi önerildi."
        )

    if offer_code == "flexible_payment_plan":
        if has_payment:
            return (
                f"{risk_phrase} ve {payment_phrase} nedeniyle esnek ödeme planı ve "
                "fatura desteği önerildi."
            )
        return f"{risk_phrase} nedeniyle esnek ödeme planı ve fatura desteği önerildi."

    if offer_code == "retention_discount":
        if has_cancel and has_usage_drop:
            return (
                f"{risk_phrase}, destek mesajındaki iptal sinyali ve kullanım düşüşü "
                "nedeniyle %20 tutundurma indirimi önerildi."
            )
        if has_cancel:
            return (
                f"{risk_phrase} ve destek mesajındaki iptal sinyali nedeniyle "
                "aboneliği korumaya yönelik %20 tutundurma indirimi önerildi."
            )
        if has_usage_drop:
            return (
                f"{risk_phrase} ve kullanım düşüşü ({usage['trend']}) sinyali nedeniyle "
                "aboneliği korumaya yönelik %20 tutundurma indirimi önerildi."
            )
        return (
            f"{risk_phrase} değerlendirmesi nedeniyle aboneliği korumaya yönelik "
            "%20 tutundurma indirimi önerildi."
        )

    if offer_code == "guided_reengagement":
        if has_usage_drop:
            return (
                f"{risk_phrase} ve kullanım düşüşü ({usage['trend']}) sinyali nedeniyle "
                "kişiselleştirilmiş kullanım rehberi ve hatırlatma önerildi."
            )
        return (
            f"{risk_phrase} nedeniyle abonelik bağlılığını desteklemek amacıyla "
            "kişiselleştirilmiş kullanım rehberi ve hatırlatma önerildi."
        )

    return f"{risk_phrase} nedeniyle müdahale önerildi."


def build_candidate_offers(
    record: dict[str, Any],
    churn_result: dict[str, Any],
    loyalty_result: dict[str, Any],
    laya_result: dict[str, Any],
    constraints: ScenarioConstraints,
    nlp_posterior: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tek bir abone için uygun müdahale alternatiflerini ve beklenen net faydalarını üretir."""
    sub_id_val = str(record.get("subscriber_id") or "").strip() or None
    if (
        churn_result.get("status") != "completed"
        or churn_result.get("churn_probability") is None
        or loyalty_result.get("status") != "completed"
    ):
        return {
            "subscriber_id": sub_id_val,
            "status": "invalid",
            "invalid_reason": "Risk veya sadakat değerlendirmesi tamamlanamadığı için müdahale önerisi üretilmedi.",
            "subscriber_economic_value_try": 0.0,
            "signals": [],
            "candidates": [],
        }

    plan = str(record.get("subscription_plan") or "").strip()
    if plan not in constraints.plan_monthly_prices:
        return {
            "subscriber_id": sub_id_val,
            "status": "invalid",
            "invalid_reason": f"Geçersiz veya tanımlı olmayan abonelik paketi: '{plan}'.",
            "subscriber_economic_value_try": 0.0,
            "signals": list(churn_result.get("risk_signals", [])),
            "candidates": [],
        }

    plan_price = float(constraints.plan_monthly_prices[plan])
    sub_value_try = round(
        plan_price
        * float(constraints.gross_contribution_margin)
        * float(constraints.retention_horizon_months),
        2,
    )
    p_i = float(churn_result["churn_probability"])
    ctx = _extract_signal_context(record, churn_result, loyalty_result, laya_result)

    if ctx["risk_level"] == "Düşük" and not (
        ctx["has_cancel_signal"] or ctx["has_tech_issue"] or ctx["has_payment_issue"]
    ):
        return {
            "subscriber_id": sub_id_val,
            "status": "no_trigger",
            "invalid_reason": NO_INTERVENTION_MESSAGE,
            "subscriber_economic_value_try": sub_value_try,
            "signals": ctx["signals"],
            "candidates": [],
        }

    # Gözlenen Laya sınıfına koşullu sonsal eşleşme olasılığı (sızıntısız Dev matrisi varsa).
    msg_cat = ctx["msg_cat"]
    if msg_cat in LAYA_LABELS and nlp_posterior is not None:
        cat_idx = LAYA_LABELS.index(msg_cat)
        post_row = nlp_posterior["cat_posterior"][cat_idx]
        p_true_pay_msg = float(post_row[0])
        p_true_tech_msg = float(post_row[1])
        p_true_cancel_msg = float(post_row[2])
        p_true_cancel_intent = float(
            nlp_posterior["intent_posterior_evet"]
            if ctx["cancel_intent"] == "Evet"
            else nlp_posterior["intent_posterior_hayir"]
        )
        p_true_cancel_any = max(p_true_cancel_msg, p_true_cancel_intent)
    else:
        p_true_pay_msg = 1.0 if ctx["has_payment_msg"] else 0.0
        p_true_tech_msg = 1.0 if ctx["has_tech_issue"] else 0.0
        p_true_cancel_any = 1.0 if ctx["has_cancel_signal"] else 0.0

    # Uygunluk kuralları (her teklif her aboneye uygun değildir).
    has_drop = ctx["has_usage_drop"]
    logins = int(ctx["usage"]["logins_last_30d"])
    has_pay_obs = ctx["has_payment_issue"]
    has_late = ctx["has_late_payment"]
    has_tech_obs = ctx["has_tech_issue"]
    has_cancel_obs = ctx["has_cancel_signal"]
    risk_level = ctx["risk_level"]

    eligible_specs: list[tuple[str, str]] = [
        (
            "guided_reengagement",
            "Bütçe ve destek kapasitesi gerektirmeyen temel tutundurma seçeneği olarak uygun.",
        ),
        (
            "retention_discount",
            "Destek kapasitesi gerektirmeyen fiyat indirimi alternatifi olarak uygun.",
        ),
    ]
    if has_tech_obs or (has_drop and logins <= 2 and not has_pay_obs):
        reason = (
            "Teknik sorun içerikli destek mesajı nedeniyle uygun."
            if has_tech_obs
            else "Belirgin kullanım düşüşü nedeniyle destek görüşmesi alternatifi olarak uygun."
        )
        eligible_specs.append(("technical_support_call", reason))
    if has_pay_obs:
        eligible_specs.append(
            ("flexible_payment_plan", "Ödeme gecikmesi veya ödeme/fatura mesajı nedeniyle uygun.")
        )
    if plan in ("Premium", "Standard") and (risk_level in ("Yüksek", "Orta") or has_cancel_obs):
        eligible_specs.append(
            (
                "vip_retention_bundle",
                f"{plan} paket önceliği ve yüksek/orta risk veya iptal sinyali nedeniyle uygun.",
            )
        )

    catalog = _offer_catalog(plan_price)
    default_priors = _default_effectiveness_priors()
    candidates: list[CandidateOffer] = []

    for code, elig_reason in eligible_specs:
        meta = catalog[code]
        budget_cost = float(meta["estimated_cost_try"])
        slots = int(meta["support_slots_required"])
        slot_opp_cost = round(slots * float(constraints.support_slot_opportunity_cost_try), 2)
        ops_cost = (
            round(float(constraints.guided_reengagement_ops_cost_try), 2)
            if code == "guided_reengagement"
            else 0.0
        )
        total_econ_cost = round(budget_cost + slot_opp_cost + ops_cost, 2)

        prior = constraints.effectiveness_priors.get(code, default_priors[code])
        em = float(prior["matched"])
        eu = float(prior["unmatched"])

        if code == "guided_reengagement":
            match_prob = 1.0 if has_drop else 0.0
        elif code == "retention_discount":
            match_prob = 1.0 if has_drop else p_true_cancel_any
        elif code == "technical_support_call":
            if has_drop and logins <= 2 and not has_pay_obs:
                match_prob = max(0.75, p_true_tech_msg)
            else:
                match_prob = p_true_tech_msg
        elif code == "flexible_payment_plan":
            match_prob = 1.0 if has_late else p_true_pay_msg
        elif code == "vip_retention_bundle":
            match_prob = p_true_cancel_any
        else:
            match_prob = 0.0

        eff = match_prob * em + (1.0 - match_prob) * eu
        # Churn olasılığı doğrudan başarı olasılığı değil, korunabilir baz risk oranıdır.
        delta_r = min(max(p_i * eff, 0.0), p_i)
        gross_econ_benefit = round(delta_r * sub_value_try, 2)
        net_benefit = round(gross_econ_benefit - total_econ_cost, 2)

        candidates.append(
            CandidateOffer(
                offer_code=code,
                offer_title=str(meta["offer_title"]),
                estimated_cost_try=budget_cost,
                support_slots_required=slots,
                support_opportunity_cost_try=slot_opp_cost,
                ops_cost_try=ops_cost,
                total_economic_cost_try=total_econ_cost,
                estimated_effectiveness=round(eff, 4),
                expected_retention_gain=round(delta_r, 4),
                expected_economic_benefit_try=gross_econ_benefit,
                expected_net_benefit_try=net_benefit,
                rationale=_build_offer_rationale(code, plan, ctx),
                eligibility_reason=elig_reason,
            )
        )

    return {
        "subscriber_id": sub_id_val,
        "status": "eligible",
        "invalid_reason": None,
        "subscriber_economic_value_try": sub_value_try,
        "signals": ctx["signals"],
        "candidates": candidates,
    }


def _select_candidate_offer(
    record: dict[str, Any],
    churn_result: dict[str, Any],
    loyalty_result: dict[str, Any],
    laya_result: dict[str, Any],
    constraints: ScenarioConstraints,
) -> tuple[dict[str, Any] | None, list[str], str]:
    """Referans yöntem (legacy_risk_rule): Eski tek seçenekli kural tabanlı aday seçimi."""
    if (
        churn_result.get("status") != "completed"
        or churn_result.get("churn_probability") is None
        or loyalty_result.get("status") != "completed"
    ):
        return None, [], "Risk veya sadakat değerlendirmesi tamamlanamadığı için müdahale önerisi üretilmedi."

    plan = str(record.get("subscription_plan") or "").strip()
    if plan not in constraints.plan_monthly_prices:
        return (
            None,
            list(churn_result.get("risk_signals", [])),
            f"Geçersiz veya tanımlı olmayan abonelik paketi: '{plan}'.",
        )

    plan_price = float(constraints.plan_monthly_prices[plan])
    catalog = _offer_catalog(plan_price)
    ctx = _extract_signal_context(record, churn_result, loyalty_result, laya_result)
    signals = ctx["signals"]

    if ctx["risk_level"] == "Düşük" and not (
        ctx["has_cancel_signal"] or ctx["has_tech_issue"] or ctx["has_payment_issue"]
    ):
        return None, [], NO_INTERVENTION_MESSAGE

    if ctx["risk_level"] == "Yüksek":
        if ctx["has_cancel_signal"] and plan == "Premium":
            code = "vip_retention_bundle"
        elif ctx["has_tech_issue"]:
            code = "technical_support_call"
        elif ctx["has_usage_drop"] and ctx["usage"]["logins_last_30d"] <= 2 and not ctx["has_payment_issue"]:
            code = "technical_support_call"
        elif ctx["has_payment_issue"]:
            code = "flexible_payment_plan"
        else:
            code = "retention_discount"
        return catalog[code], signals, _build_offer_rationale(code, plan, ctx)

    if ctx["has_tech_issue"]:
        code = "technical_support_call"
    elif ctx["has_payment_issue"]:
        code = "flexible_payment_plan"
    elif ctx["has_cancel_signal"]:
        code = "retention_discount"
    else:
        code = "guided_reengagement"
    return catalog[code], signals, _build_offer_rationale(code, plan, ctx)


def recommend_batch(
    items: list[dict[str, Any]],
    constraints: ScenarioConstraints | None = None,
    selection_method: str = "value_cost_greedy",
    nlp_posterior: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Tüm aboneler için bütçe ve destek kapasitesi sınırları altında müdahale seçer (FR-027)."""
    from ml.optimizer import optimize_interventions

    return optimize_interventions(
        items=items,
        constraints=constraints,
        selection_method=selection_method,
        nlp_posterior=nlp_posterior,
    )
