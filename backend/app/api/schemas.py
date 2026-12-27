"""Ortak sözleşmedeki (hedef_openapi.json, 1.2 taslağı) yanıt modelleri."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import Path
from pydantic import BaseModel, ConfigDict, Field

from app.repositories.analysis_jobs import AnalysisStatus
from app.repositories.base import UserAccount

ID_PATTERN = "^[1-9][0-9]*$"
AnalysisIdPath = Annotated[str, Path(pattern=ID_PATTERN, description="POST /api/imports yanıtındaki kimlik.")]
ResultIdPath = Annotated[
    str, Path(pattern=ID_PATTERN, description="Abone listesindeki analysis_result_id.")
]
RecommendationIdPath = Annotated[
    str, Path(pattern=ID_PATTERN, description="Abone ayrıntısındaki recommendation_id.")
]
UserIdPath = Annotated[str, Path(pattern=ID_PATTERN, description="Hesap listesindeki user_id.")]


class ContractModel(BaseModel):
    """Sözleşmede olmayan bir alanın yanıta karışmasını engeller."""

    model_config = ConfigDict(extra="forbid")


class ErrorOut(ContractModel):
    code: str
    message: str
    missing_columns: list[str] | None = Field(
        default=None, description="Yalnızca code=missing_required_columns olduğunda döner."
    )
    duplicate_columns: list[str] | None = Field(
        default=None, description="Yalnızca code=duplicate_columns olduğunda döner."
    )
    empty_column_positions: list[int] | None = Field(
        default=None,
        description="Yalnızca code=empty_column_headers olduğunda döner; adı boş sütunların 1'den başlayan sırası.",
    )


class HealthOut(ContractModel):
    status: Literal["ok"]


class RowErrorOut(ContractModel):
    row: int = Field(description="Dosyadaki fiziksel satır numarası (başlık = 1).")
    message: str


class ImportOut(ContractModel):
    imported_count: int = Field(description="Depoya başarıyla yazılan satır sayısı.")
    rejected_count: int = Field(description="Reddedilen veri satırı sayısı.")
    errors: list[RowErrorOut]
    analysis_id: str | None = Field(
        description=(
            "Arka planda başlayan analizin kimliği (GET /api/analyses/{analysis_id}). "
            "Hiç kayıt yazılmadıysa analiz başlamaz ve değer null olur."
        ),
    )


class ResourcesOut(ContractModel):
    initial_budget_try: float
    initial_support_slots: int
    reserved_budget_try: float
    reserved_support_slots: int
    consumed_budget_try: float
    consumed_support_slots: int
    remaining_budget_try: float
    remaining_support_slots: int


class AnalysisOut(ContractModel):
    analysis_id: str
    status: AnalysisStatus
    started_at: datetime
    completed_at: datetime | None
    analyzed_subscriber_count: int = Field(description="Sonucu kaydedilen abone kaydı sayısı.")
    error_message: str | None = Field(description="Kullanıcıya gösterilebilecek Türkçe hata metni.")
    resources: ResourcesOut


class ChurnOut(ContractModel):
    status: Literal["completed", "failed"]
    churn_probability: float | None
    risk_level: str | None
    risk_signals: list[str]
    primary_risk_signal: str | None
    error: str | None


class SupportMessageOut(ContractModel):
    status: str
    category: str | None
    cancellation_intent: bool | None = Field(description="Belirlenemediyse ya da mesaj yoksa null.")
    error: str | None


class SubscriberOut(ContractModel):
    analysis_id: str
    analysis_result_id: str
    subscriber_id: str
    full_name: str
    snapshot_date: date
    subscription_plan: str
    last_login_at: datetime | None
    review_status: Literal["reviewed", "unreviewed"]
    decision: Literal["approved", "rejected"] | None
    churn: ChurnOut
    support_message_analysis: SupportMessageOut


class SubscriberListOut(ContractModel):
    items: list[SubscriberOut]
    page: int
    page_size: int
    total: int = Field(description="Filtreye uyan bütün kayıtların sayısı.")


class UsageContinuityOut(ContractModel):
    score: float
    level: str
    trend: str
    summary: str


class SubscriptionTenureOut(ContractModel):
    days: int
    months: float
    level: str


class PaymentRegularityOut(ContractModel):
    status: str
    score: float | None


class LoyaltyOut(ContractModel):
    status: Literal["completed", "failed"]
    usage_continuity: UsageContinuityOut | None
    subscription_tenure: SubscriptionTenureOut | None
    payment_regularity: PaymentRegularityOut | None
    combined_loyalty_score: float | None
    error: str | None


class NoOfferOut(ContractModel):
    has_recommendation: Literal[False]
    rationale: str


class OfferOut(ContractModel):
    has_recommendation: Literal[True]
    recommendation_id: str
    is_current: bool = Field(description="false: daha yeni bir analiz bu önerinin yerini aldı.")
    offer_code: str
    offer_title: str
    rationale: str
    resource_status: Literal["none", "reserved", "consumed", "released"]


class ResultDetailOut(SubscriberOut):
    latest_support_message: str | None
    payments_due_last_90d: int
    late_payments_last_90d: int
    loyalty: LoyaltyOut
    intervention_recommendation: NoOfferOut | OfferOut


class ReviewOut(ContractModel):
    review_status: Literal["reviewed"]
    reviewed_at: datetime
    reviewed_by_user_id: str


class DecisionIn(ContractModel):
    decision: Literal["approved", "rejected"]


class DecisionOut(ContractModel):
    decision_id: str
    recommendation_id: str
    decision: Literal["approved", "rejected"]
    decided_at: datetime
    resource_status: Literal["none", "consumed", "released"]
    outcome_status: Literal["Sonuç bekliyor", "Geri döndü", "Dönmedi"] | None = Field(description="Rette null; takip açılmaz.")


OutcomeStatus = Literal["Sonuç bekliyor", "Geri döndü", "Dönmedi"]


class OutcomeOut(ContractModel):
    outcome_id: str
    subscriber_id: str
    recommendation_id: str
    decision: Literal["approved"] = "approved"
    offer_title: str
    outcome_status: OutcomeStatus
    is_simulated_scenario: bool = Field(description="true: ekranda sentetik senaryo etiketi gösterilir.")
    followup_started_at: datetime
    followup_ends_at: datetime | None = Field(description="Takip süresi kararlaşmadığı için şimdilik null.")
    resolved_at: datetime | None
    resubscribed_in_followup: bool | None
    followup_window_logins: int | None
    full_name: str
    subscription_plan: str
    last_login_at: datetime | None
    snapshot_date: date


class OutcomeSummaryOut(ContractModel):
    """Analizdeki bütün onaylı takipler; filtre ve sayfa bu sayıları değiştirmez."""

    returned_count: int
    not_returned_count: int
    pending_count: int


class OutcomeListOut(ContractModel):
    items: list[OutcomeOut]
    page: int
    page_size: int
    total: int = Field(description="Filtreye uyan bütün takiplerin sayısı.")
    summary: OutcomeSummaryOut


class LoginIn(ContractModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1, repr=False)


class LogoutOut(ContractModel):
    logged_out: Literal[True]


class UserOut(ContractModel):
    user_id: str
    username: str
    display_name: str
    role: Literal["Sistem Yöneticisi", "Müşteri İlişkileri Yetkilisi"]
    status: Literal["active", "inactive"]
    is_protected: bool

    @classmethod
    def from_account(cls, account: UserAccount) -> UserOut:
        """Parola özeti burada ayıklanır; yanıta hiç girmez."""
        return cls(
            user_id=str(account.user_id),
            username=account.username,
            display_name=account.display_name,
            role=account.role,
            status=account.status,
            is_protected=account.is_protected,
        )


class UserListOut(ContractModel):
    items: list[UserOut]
    page: int
    page_size: int
    total: int


class UserStatusIn(ContractModel):
    status: Literal["active", "inactive"]


class SystemSettings(ContractModel):
    """Hem istek hem yanıt. `"45"` ya da `1` gibi benzer değerler dönüştürülmez, reddedilir."""

    session_timeout_minutes: int = Field(strict=True, ge=5, le=120)
    notifications_enabled: bool = Field(strict=True)
