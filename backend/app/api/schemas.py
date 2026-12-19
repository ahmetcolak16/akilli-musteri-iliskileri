"""Ortak sözleşmedeki (hedef_openapi.json, 1.2 taslağı) yanıt modelleri."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import Path
from pydantic import BaseModel, ConfigDict, Field

from app.repositories.analysis_jobs import AnalysisStatus

ID_PATTERN = "^[1-9][0-9]*$"
AnalysisIdPath = Annotated[str, Path(pattern=ID_PATTERN, description="POST /api/imports yanıtındaki kimlik.")]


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
