"""Sadakat göstergeleri modülü (FR-009, BMT315_Gorev_Plani.md §5 Sonraki teslimler #2).

Üç sadakat göstergesini ayrı ayrı hesaplar:
1. Kullanım sürekliliği (usage_continuity)
2. Abonelik süresi (subscription_tenure) — mevcut kesintisiz ücretli abonelik döneminin başlangıcı esas alınır
3. Ödeme düzeni (payment_regularity)
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from ml.schema import validate_subscriber_row

DEFAULT_LOYALTY_WEIGHTS: dict[str, float] = {
    "usage_continuity": 0.40,
    "subscription_tenure": 0.25,
    "payment_regularity": 0.35,
}

PLAN_PRIORITY: dict[str, dict[str, Any]] = {
    "Premium": {"tier": "Premium", "rank": 3, "label": "Yüksek Öncelik"},
    "Standard": {"tier": "Standard", "rank": 2, "label": "Orta Öncelik"},
    "Basic": {"tier": "Basic", "rank": 1, "label": "Standart Öncelik"},
}


def _parse_date(val: Any) -> date:
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    return date.fromisoformat(str(val).strip())


def _parse_optional_utc_datetime(val: Any) -> datetime | None:
    if val is None:
        return None
    text = str(val).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_usage_continuity(
    logins_last_30d: int,
    logins_prev_30d: int,
    usage_minutes_last_30d: int,
    snapshot_date: date,
    last_login_at: datetime | None,
) -> dict[str, Any]:
    """Son 30 gün ve önceki 30 gün giriş sayılarını karşılaştırarak kullanım sürekliliğini üretir."""
    if logins_prev_30d > 0:
        login_change_pct = round(((logins_last_30d - logins_prev_30d) / logins_prev_30d) * 100.0, 1)
    elif logins_last_30d > 0:
        login_change_pct = 100.0
    else:
        login_change_pct = 0.0

    days_since_login: int | None = None
    if last_login_at is not None:
        days_since_login = max((snapshot_date - last_login_at.date()).days, 0)

    if logins_last_30d == 0:
        trend = "Hareketsiz"
    elif logins_prev_30d > 0 and logins_last_30d <= logins_prev_30d * 0.70:
        trend = "Düşüş"
    elif logins_prev_30d > 0 and logins_last_30d >= logins_prev_30d * 1.15:
        trend = "Artış"
    else:
        trend = "İstikrarlı"

    base_activity = min(logins_last_30d / 15.0, 1.0) * 50.0
    usage_bonus = min(usage_minutes_last_30d / 300.0, 1.0) * 25.0
    if logins_prev_30d > 0:
        retention_ratio = min(logins_last_30d / logins_prev_30d, 1.25) / 1.25
        continuity_bonus = retention_ratio * 25.0
    elif logins_last_30d > 0:
        continuity_bonus = 20.0
    else:
        continuity_bonus = 0.0

    score = round(min(max(base_activity + usage_bonus + continuity_bonus, 0.0), 100.0), 1)

    if score >= 65.0:
        level = "Yüksek"
    elif score >= 35.0:
        level = "Orta"
    else:
        level = "Düşük"

    if logins_last_30d == 0:
        summary = f"Son 30 günde giriş yok (önceki 30 gün: {logins_prev_30d} giriş)."
    else:
        summary = (
            f"Son 30 günde {logins_last_30d} giriş / {usage_minutes_last_30d} dk "
            f"(önceki 30 gün: {logins_prev_30d} giriş, değişim: %{login_change_pct:+.1f})."
        )

    return {
        "score": score,
        "level": level,
        "trend": trend,
        "logins_last_30d": logins_last_30d,
        "logins_prev_30d": logins_prev_30d,
        "login_change_pct": login_change_pct,
        "usage_minutes_last_30d": usage_minutes_last_30d,
        "days_since_last_login": days_since_login,
        "summary": summary,
    }


def compute_subscription_tenure(
    snapshot_date: date,
    subscription_started_at: date,
) -> dict[str, Any]:
    """Kayıt ve mevcut kesintisiz abonelik dönemi başlangıç tarihinden abonelik süresini hesaplar."""
    days = max((snapshot_date - subscription_started_at).days, 0)
    months = round(days / 30.4375, 1)

    score = round(min(days / 730.0, 1.0) * 100.0, 1)

    if days < 60:
        level = "Yeni"
    elif days < 180:
        level = "Gelişen"
    elif days < 365:
        level = "Yerleşik"
    else:
        level = "Uzun Süreli"

    if days < 30:
        summary = f"{days} gündür abone ({level})."
    else:
        summary = f"{int(round(months))} aydır abone ({days} gün, {level})."

    return {
        "days": days,
        "months": months,
        "score": score,
        "level": level,
        "summary": summary,
    }


def compute_payment_regularity(
    payments_due_last_90d: int,
    late_payments_last_90d: int,
) -> dict[str, Any]:
    """Ödeme sayılarına bakarak ödeme düzenini hesaplar."""
    if payments_due_last_90d < 0 or late_payments_last_90d < 0:
        raise ValueError(
            f"Geçersiz ödeme verisi: payments_due_last_90d ({payments_due_last_90d}) ve "
            f"late_payments_last_90d ({late_payments_last_90d}) negatif olamaz."
        )
    if late_payments_last_90d > payments_due_last_90d:
        raise ValueError(
            f"Geçersiz ödeme verisi: late_payments_last_90d ({late_payments_last_90d}) "
            f"payments_due_last_90d ({payments_due_last_90d}) değerinden büyük olamaz."
        )

    if payments_due_last_90d == 0:
        return {
            "has_data": False,
            "status": "Veri yok",
            "score": None,
            "on_time_rate": None,
            "payments_due_last_90d": 0,
            "late_payments_last_90d": 0,
            "summary": "Son 90 günde ödeme yükümlülüğü bulunmadığından ödeme düzeni değerlendirilemedi.",
        }

    on_time_count = max(payments_due_last_90d - late_payments_last_90d, 0)
    on_time_rate = round(on_time_count / payments_due_last_90d, 4)
    score = round(on_time_rate * 100.0, 1)

    if late_payments_last_90d == 0:
        status = "Düzenli"
    elif on_time_rate >= 0.5:
        status = "Kısmen Gecikmeli"
    else:
        status = "Düzensiz"

    summary = (
        f"Son 90 günde {payments_due_last_90d} ödemeden {on_time_count} tanesi zamanında, "
        f"{late_payments_last_90d} gecikme ({status})."
    )

    return {
        "has_data": True,
        "status": status,
        "score": score,
        "on_time_rate": on_time_rate,
        "payments_due_last_90d": payments_due_last_90d,
        "late_payments_last_90d": late_payments_last_90d,
        "summary": summary,
    }


def compute_loyalty_indicators(
    record: dict[str, Any],
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Bir abone kaydı için 3 sadakat göstergesini, birleşik puanı ve paket önceliğini üretir."""
    normalized = {k: ("" if v is None else str(v)) for k, v in record.items()}
    row_errors = validate_subscriber_row(normalized, row_num=1, expect_label=False)
    if row_errors:
        plan_raw = str(record.get("subscription_plan") or "").strip()
        return {
            "status": "failed",
            "error": "; ".join(err.message for err in row_errors),
            "usage_continuity": None,
            "subscription_tenure": None,
            "payment_regularity": None,
            "combined_loyalty_score": None,
            "scenario_weights_used": None,
            "plan_priority": PLAN_PRIORITY.get(plan_raw),
        }

    active_weights = dict(DEFAULT_LOYALTY_WEIGHTS if weights is None else weights)

    snapshot_dt = _parse_date(record["snapshot_date"])
    started_dt = _parse_date(record["subscription_started_at"])
    last_login_dt = _parse_optional_utc_datetime(record.get("last_login_at"))

    logins_last_30d = int(record["logins_last_30d"])
    logins_prev_30d = int(record["logins_prev_30d"])
    usage_minutes_last_30d = int(record["usage_minutes_last_30d"])
    payments_due_last_90d = int(record["payments_due_last_90d"])
    late_payments_last_90d = int(record["late_payments_last_90d"])
    plan = str(record["subscription_plan"]).strip()

    usage = compute_usage_continuity(
        logins_last_30d=logins_last_30d,
        logins_prev_30d=logins_prev_30d,
        usage_minutes_last_30d=usage_minutes_last_30d,
        snapshot_date=snapshot_dt,
        last_login_at=last_login_dt,
    )
    tenure = compute_subscription_tenure(
        snapshot_date=snapshot_dt,
        subscription_started_at=started_dt,
    )
    payment = compute_payment_regularity(
        payments_due_last_90d=payments_due_last_90d,
        late_payments_last_90d=late_payments_last_90d,
    )

    available_components: dict[str, float] = {
        "usage_continuity": usage["score"],
        "subscription_tenure": tenure["score"],
    }
    if payment["has_data"] and payment["score"] is not None:
        available_components["payment_regularity"] = float(payment["score"])

    weight_sum = sum(active_weights.get(k, 0.0) for k in available_components)
    if weight_sum <= 0:
        effective_weights = {k: round(1.0 / len(available_components), 4) for k in available_components}
    else:
        effective_weights = {
            k: round(active_weights.get(k, 0.0) / weight_sum, 4) for k in available_components
        }

    combined_score = round(
        sum(available_components[k] * effective_weights[k] for k in available_components),
        1,
    )

    plan_priority = PLAN_PRIORITY.get(
        plan,
        {"tier": plan, "rank": 1, "label": "Standart Öncelik"},
    )

    return {
        "status": "completed",
        "error": None,
        "usage_continuity": usage,
        "subscription_tenure": tenure,
        "payment_regularity": payment,
        "combined_loyalty_score": combined_score,
        "scenario_weights_used": effective_weights,
        "plan_priority": plan_priority,
    }
