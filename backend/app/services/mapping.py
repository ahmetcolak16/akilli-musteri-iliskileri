"""Analizör çıktısını Talha'nın tablolarındaki alanlara çevirir (B4).

Değerler yeniden hesaplanmaz, yalnız adları ve yerleri değişir. Eksik ya da tanınmayan değer
tahminle doldurulmaz: `InvalidAnalysisOutput` fırlatılır ve analiz `failed` olur.
"""

from __future__ import annotations

from typing import Any

from app.services.analyzer import CLASSIFIED_STATUS, NO_MESSAGE_STATUS

NO_INTERVENTION = "no_intervention"
NO_INTERVENTION_TITLE = "Müdahale önerilmedi"
UNCLASSIFIED_STATUS = "Destek mesajı sınıflandırılamadı"
UNDETERMINED = "Belirlenemedi"

PAYMENT_STATUSES = {"Düzenli", "Kısmen Düzenli", "Düzensiz", "Veri yok"}
# Alp'in eski çıktılarındaki etiket; ortak sözleşmedeki karşılığına çevrilir.
OLD_PAYMENT_STATUSES = {"Kısmen Gecikmeli": "Kısmen Düzenli"}

_LOYALTY_FIELDS = {
    "usage_continuity_score": ("usage_continuity", "score"),
    "usage_continuity_level": ("usage_continuity", "level"),
    "usage_trend": ("usage_continuity", "trend"),
    "subscription_tenure_days": ("subscription_tenure", "days"),
    "subscription_tenure_level": ("subscription_tenure", "level"),
    "payment_regularity_status": ("payment_regularity", "status"),
    "payment_regularity_score": ("payment_regularity", "score"),
    "combined_loyalty_score": ("combined_loyalty_score",),
}


class InvalidAnalysisOutput(Exception):
    """Analizör çıktısı eksik ya da sözleşmeye uymuyor. Mesaj kullanıcıya gösterilebilir."""


def _need(source: Any, *path: str) -> Any:
    value = source
    for key in path:
        if not isinstance(value, dict) or key not in value:
            raise InvalidAnalysisOutput(f"Analiz çıktısında beklenen alan yok: {'.'.join(path)}.")
        value = value[key]
    return value


def _error_text(component: dict[str, Any], default: str) -> str:
    return str(component.get("error") or "").strip() or default


def _churn(churn: dict[str, Any]) -> dict[str, Any]:
    if churn.get("status") != "completed":
        return {
            "churn_status": "failed",
            "churn_probability": None,
            "risk_level": None,
            "primary_risk_signal": None,
            "risk_signals": [],
            "churn_error": _error_text(churn, "Ayrılma riski hesaplanamadı."),
        }
    return {
        "churn_status": "completed",
        "churn_probability": _need(churn, "churn_probability"),
        "risk_level": _need(churn, "risk_level"),
        "primary_risk_signal": churn.get("primary_risk_signal"),
        "risk_signals": list(churn.get("risk_signals") or []),
        "churn_error": None,
    }


def _loyalty(loyalty: dict[str, Any]) -> dict[str, Any]:
    if loyalty.get("status") != "completed":
        return {
            "loyalty_status": "failed",
            **dict.fromkeys(_LOYALTY_FIELDS),
            "loyalty_error": _error_text(loyalty, "Sadakat göstergeleri hesaplanamadı."),
        }
    row = {column: _need(loyalty, *path) for column, path in _LOYALTY_FIELDS.items()}
    payment = row["payment_regularity_status"]
    payment = OLD_PAYMENT_STATUSES.get(payment, payment)
    if payment not in PAYMENT_STATUSES:
        raise InvalidAnalysisOutput(f"Tanınmayan ödeme düzeni değeri: {payment}.")
    row["payment_regularity_status"] = payment
    return {"loyalty_status": "completed", **row, "loyalty_error": None}


def _support(message: dict[str, Any]) -> dict[str, Any]:
    status = message.get("status")
    if status == CLASSIFIED_STATUS:
        category = _need(message, "category")
        return {
            "support_analysis_status": status,
            "support_message_category": category,
            "cancellation_intent": _need(message, "cancellation_intent"),
            "laya_confidence_score": _need(message, "laya_scores", "category_probabilities", category),
            "laya_scores": message["laya_scores"],
            "support_analysis_error": None,
        }
    row = {
        "support_analysis_status": NO_MESSAGE_STATUS,
        "support_message_category": None,
        "cancellation_intent": None,
        "laya_confidence_score": None,
        "laya_scores": None,
        "support_analysis_error": None,
    }
    if status != NO_MESSAGE_STATUS:
        row.update(
            support_analysis_status=UNCLASSIFIED_STATUS,
            support_message_category=UNDETERMINED,
            cancellation_intent=UNDETERMINED,
            support_analysis_error=_error_text(message, "Destek mesajı sınıflandırılamadı."),
        )
    return row


def to_result_row(ml: dict[str, Any]) -> dict[str, Any]:
    """`analysis_results` sütunları (analiz ve kayıt kimliği hariç)."""
    return {
        **_churn(_need(ml, "churn")),
        **_loyalty(_need(ml, "loyalty")),
        **_support(_need(ml, "support_message_analysis")),
    }


def has_offer(ml: dict[str, Any]) -> bool:
    return bool(_need(ml, "intervention_recommendation", "has_recommendation"))


def selected_offer_code(ml: dict[str, Any]) -> str:
    return _need(ml, "intervention_recommendation", "offer_code") if has_offer(ml) else NO_INTERVENTION


def to_candidate_rows(ml: dict[str, Any]) -> list[dict[str, Any]]:
    """`intervention_candidates` satırları: değerlendirilen seçenekler.

    Teklif çıkmadıysa `no_intervention` satırı eklenir ve gerekçe onda saklanır. Aynı abonenin
    eski tarihli kaydına öneri satırı yazılamadığı için gerekçenin tek yeri burasıdır.
    """
    recommendation = _need(ml, "intervention_recommendation")
    selected = selected_offer_code(ml)
    rows = [
        {
            "offer_code": _need(option, "offer_code"),
            "offer_type": _need(option, "offer_title"),
            "estimated_cost_try": _need(option, "estimated_cost_try"),
            "support_slots_required": _need(option, "support_slots_required"),
            "estimated_retention_lift": _need(option, "expected_retention_gain"),
            "expected_economic_benefit_try": _need(option, "expected_economic_benefit_try"),
            "expected_net_benefit_try": _need(option, "expected_net_benefit_try"),
            "non_selection_reason": (
                None if option["offer_code"] == selected else option.get("elimination_reason")
            ),
        }
        for option in recommendation.get("evaluated_alternatives") or []
    ]
    if selected == NO_INTERVENTION:
        rows.append(
            {
                "offer_code": NO_INTERVENTION,
                "offer_type": NO_INTERVENTION_TITLE,
                "estimated_cost_try": 0,
                "support_slots_required": 0,
                "estimated_retention_lift": 0,
                "expected_economic_benefit_try": 0,
                "expected_net_benefit_try": 0,
                "non_selection_reason": _need(recommendation, "rationale"),
            }
        )
    elif all(row["offer_code"] != selected for row in rows):
        raise InvalidAnalysisOutput(f"Önerilen teklif seçenekler arasında yok: {selected}.")
    return rows


def to_recommendation_row(ml: dict[str, Any]) -> dict[str, Any]:
    """`intervention_recommendations` sütunları. Ayrılan kaynağı veritabanı tetikleyicisi yazar."""
    recommendation = _need(ml, "intervention_recommendation")
    return {
        "selection_rationale": _need(recommendation, "rationale"),
        "selection_algorithm": _need(recommendation, "selection_method"),
        "constraint_affected": bool(recommendation.get("constraint_applied")),
        "expected_net_benefit_try": (
            _need(recommendation, "expected_net_benefit_try") if has_offer(ml) else 0
        ),
    }


# --- SQL satırı → API yanıtı ----------------------------------------------------

# Veritabanındaki hata metni teknik ayrıntı içerebilir; kullanıcıya yalnız bunlar gösterilir.
CHURN_ERROR = "Ayrılma riski hesaplanamadı."
LOYALTY_ERROR = "Sadakat göstergeleri hesaplanamadı."
SUPPORT_ERROR = "Destek mesajı sınıflandırılamadı."
NO_OFFER_RATIONALE = "Bu kayıt için müdahale önerilmedi."

_INTENT = {"Evet": True, "Hayır": False}


def _usage_summary(last: int, previous: int, minutes: int) -> str:
    """Alp'in `ml/loyalty.py` cümlesi; tabloda sütunu olmadığı için abone kaydından kurulur."""
    if last == 0:
        return f"Son 30 günde giriş yok (önceki 30 gün: {previous} giriş)."
    change = round((last - previous) / previous * 100.0, 1) if previous else 100.0
    return (
        f"Son 30 günde {last} giriş / {minutes} dk "
        f"(önceki 30 gün: {previous} giriş, değişim: %{change:+.1f})."
    )


def to_list_item(row: dict[str, Any]) -> dict[str, Any]:
    churn_ok = row["churn_status"] == "completed"
    unclassified = row["support_analysis_status"] == UNCLASSIFIED_STATUS
    return {
        "analysis_id": str(row["analysis_run_id"]),
        "analysis_result_id": str(row["analysis_result_id"]),
        "subscriber_id": row["subscriber_id"],
        "full_name": row["full_name"],
        "snapshot_date": row["snapshot_date"],
        "subscription_plan": row["subscription_plan"],
        "last_login_at": row["last_login_at"],
        "review_status": row["review_status"],
        "decision": row["decision"],
        "churn": {
            "status": row["churn_status"],
            "churn_probability": row["churn_probability"],
            "risk_level": row["risk_level"],
            "risk_signals": row["risk_signals"],
            "primary_risk_signal": row["primary_risk_signal"],
            "error": None if churn_ok else CHURN_ERROR,
        },
        "support_message_analysis": {
            "status": row["support_analysis_status"],
            "category": row["support_message_category"],
            "cancellation_intent": _INTENT.get(row["cancellation_intent"]),
            "error": SUPPORT_ERROR if unclassified else None,
        },
    }


def _loyalty_out(row: dict[str, Any]) -> dict[str, Any]:
    if row["loyalty_status"] != "completed":
        return {
            "status": "failed",
            "usage_continuity": None,
            "subscription_tenure": None,
            "payment_regularity": None,
            "combined_loyalty_score": None,
            "error": LOYALTY_ERROR,
        }
    days = row["subscription_tenure_days"]
    return {
        "status": "completed",
        "usage_continuity": {
            "score": row["usage_continuity_score"],
            "level": row["usage_continuity_level"],
            "trend": row["usage_trend"],
            "summary": _usage_summary(
                row["logins_last_30d"], row["logins_prev_30d"], row["usage_minutes_last_30d"]
            ),
        },
        "subscription_tenure": {
            "days": days,
            "months": round(days / 30.4375, 1),
            "level": row["subscription_tenure_level"],
        },
        "payment_regularity": {
            "status": row["payment_regularity_status"],
            "score": row["payment_regularity_score"],
        },
        "combined_loyalty_score": row["combined_loyalty_score"],
        "error": None,
    }


def _recommendation_out(row: dict[str, Any]) -> dict[str, Any]:
    rationale = row["rationale"] or NO_OFFER_RATIONALE
    if row["offer_code"] is None:
        return {"has_recommendation": False, "rationale": rationale}
    return {
        "has_recommendation": True,
        "recommendation_id": str(row["recommendation_id"]),
        "is_current": row["is_current"],
        "offer_code": row["offer_code"],
        "offer_title": row["offer_type"],
        "rationale": rationale,
        "resource_status": row["resource_status"],
    }


def to_detail(row: dict[str, Any]) -> dict[str, Any]:
    return {
        **to_list_item(row),
        "latest_support_message": row["latest_support_message"],
        "payments_due_last_90d": row["payments_due_last_90d"],
        "late_payments_last_90d": row["late_payments_last_90d"],
        "loyalty": _loyalty_out(row),
        "intervention_recommendation": _recommendation_out(row),
    }
