"""Adım 12: ML çıktısının SQL alanlarına dönüşümü (B4)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from app.services.mapping import (
    InvalidAnalysisOutput,
    selected_offer_code,
    to_candidate_rows,
    to_result_row,
)

EXAMPLES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "ml_examples.json").read_text(encoding="utf-8")
)


@pytest.fixture
def ml() -> dict[str, Any]:
    return copy.deepcopy(EXAMPLES["medium_risk_subscriber"])


def test_successful_result(ml: dict[str, Any]) -> None:
    row = to_result_row(ml)
    assert (row["churn_status"], row["churn_probability"], row["risk_level"]) == ("completed", 0.4561, "Orta")
    assert len(row["risk_signals"]) == 4
    assert (row["payment_regularity_status"], row["payment_regularity_score"]) == ("Kısmen Düzenli", 66.7)
    assert (row["subscription_tenure_days"], row["combined_loyalty_score"]) == (272, 35.2)
    # Güven, seçilen kategorinin skorudur.
    assert (row["support_message_category"], row["laya_confidence_score"]) == ("İptal Talebi", 0.9982)
    assert row["cancellation_intent"] == "Evet"


def test_old_payment_label_is_translated(ml: dict[str, Any]) -> None:
    ml["loyalty"]["payment_regularity"]["status"] = "Kısmen Gecikmeli"
    assert to_result_row(ml)["payment_regularity_status"] == "Kısmen Düzenli"


def test_unknown_payment_label_is_an_error_not_missing_data(ml: dict[str, Any]) -> None:
    ml["loyalty"]["payment_regularity"]["status"] = "Bilinmiyor"
    with pytest.raises(InvalidAnalysisOutput, match="Bilinmiyor"):
        to_result_row(ml)


def test_real_zero_probability_is_kept(ml: dict[str, Any]) -> None:
    ml["churn"].update(churn_probability=0.0, risk_level="Düşük")
    assert to_result_row(ml)["churn_probability"] == 0.0


def test_failed_components_are_null_not_zero() -> None:
    row = to_result_row(EXAMPLES["simulated_invalid_payment_failure"])
    assert (row["churn_status"], row["churn_probability"], row["risk_signals"]) == ("failed", None, [])
    assert row["loyalty_status"] == "failed" and row["combined_loyalty_score"] is None
    assert row["churn_error"] and row["loyalty_error"]


def test_failed_component_without_reason_gets_one(ml: dict[str, Any]) -> None:
    ml["churn"] = {"status": "failed"}
    ml["loyalty"] = {"status": "failed", "error": " "}
    row = to_result_row(ml)
    assert row["churn_error"] == "Ayrılma riski hesaplanamadı."
    assert row["loyalty_error"] == "Sadakat göstergeleri hesaplanamadı."


def test_support_message_states() -> None:
    none = to_result_row(EXAMPLES["no_support_message"])
    failed = to_result_row(EXAMPLES["simulated_laya_failure"])
    for row in (none, failed):
        assert row["laya_confidence_score"] is None and row["laya_scores"] is None
    assert (none["support_message_category"], none["support_analysis_error"]) == (None, None)
    assert (failed["support_message_category"], failed["cancellation_intent"]) == ("Belirlenemedi",) * 2
    assert failed["support_analysis_error"]


def test_classified_message_without_score_is_an_error(ml: dict[str, Any]) -> None:
    ml["support_message_analysis"]["laya_scores"] = None
    with pytest.raises(InvalidAnalysisOutput):
        to_result_row(ml)


def test_missing_field_is_an_error(ml: dict[str, Any]) -> None:
    del ml["loyalty"]["usage_continuity"]["trend"]
    with pytest.raises(InvalidAnalysisOutput, match="trend"):
        to_result_row(ml)


def test_candidates_keep_gross_net_and_direct_cost_apart(ml: dict[str, Any]) -> None:
    rows = {r["offer_code"]: r for r in to_candidate_rows(ml)}
    assert len(rows) == 4 and "no_intervention" not in rows
    vip = rows["vip_retention_bundle"]
    assert vip["offer_type"] == "Özel Müşteri Temsilcisi Görüşmesi + %15 İndirim"
    assert (vip["estimated_cost_try"], vip["support_slots_required"]) == (89.85, 1)
    assert (vip["expected_economic_benefit_try"], vip["expected_net_benefit_try"]) == (291.55, 152.7)
    assert vip["estimated_retention_lift"] == 0.2163
    assert vip["non_selection_reason"]
    assert rows[selected_offer_code(ml)]["non_selection_reason"] is None


def test_no_offer_becomes_no_intervention_with_its_rationale() -> None:
    ml = EXAMPLES["zero_payment_due"]
    assert selected_offer_code(ml) == "no_intervention"
    rows = to_candidate_rows(ml)
    assert len(rows) == 4  # değerlendirilen 3 seçenek + müdahale yok
    none = rows[-1]
    assert none["offer_code"] == "no_intervention" and none["estimated_cost_try"] == 0
    assert none["non_selection_reason"] == ml["intervention_recommendation"]["rationale"]


def test_offer_missing_from_alternatives_is_an_error(ml: dict[str, Any]) -> None:
    ml["intervention_recommendation"]["evaluated_alternatives"] = []
    with pytest.raises(InvalidAnalysisOutput, match="flexible_payment_plan"):
        to_candidate_rows(ml)
