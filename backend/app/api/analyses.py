"""GET /api/analyses/{analysis_id}: yüklemeyle başlayan analizin durumunu döndürür.

Ön yüz `POST /api/imports` yanıtındaki `analysis_id` ile bu adresi birkaç saniyede bir
sorgular; durum `completed` ya da `failed` olunca izlemeyi bırakır (NFR-014).

| status    | Anlamı                                                               |
|-----------|----------------------------------------------------------------------|
| pending   | İş oluşturuldu, henüz başlamadı                                      |
| running   | Analiz sürüyor                                                       |
| completed | Bütün kayıtlar için sonuç üretildi; `summary` dolu                   |
| failed    | Analiz yarıda kaldı; hiçbir sonuç saklanmadı, `message` nedeni verir  |

Bilinmeyen kimlik: 404 `{"code": "analysis_not_found", "message": ...}`.
İsterler: FR-014, FR-016, NFR-014, NFR-015.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.dependencies import get_analysis_job_store
from app.repositories.analysis_jobs import AnalysisStatus, InMemoryAnalysisJobStore

router = APIRouter(prefix="/api", tags=["analiz"])

ANALYSIS_NOT_FOUND = "analysis_not_found"


class AnalysisStatusOut(BaseModel):
    analysis_id: str
    status: Literal["pending", "running", "completed", "failed"]
    message: str = Field(description="Kullanıcıya gösterilebilecek Türkçe durum metni.")
    subscriber_count: int = Field(description="Analize gönderilen kayıt sayısı.")
    analyzed_count: int = Field(description="Risk analizi tamamlanan abone sayısı (yalnızca completed).")
    failed_count: int = Field(description="Risk tahmini yapılamayan abone sayısı (yalnızca completed).")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    summary: dict[str, Any] | None = Field(
        description="Analiz özeti; yalnızca status=completed iken dolu, aksi hâlde null."
    )


class AnalysisNotFound(BaseModel):
    code: Literal["analysis_not_found"]
    message: str


@router.get(
    "/analyses/{analysis_id}",
    response_model=AnalysisStatusOut,
    summary="Analiz durumunu sorgula",
    responses={404: {"model": AnalysisNotFound, "description": "Bu kimlikle bir analiz yok."}},
)
def get_analysis(
    analysis_id: str,
    store: InMemoryAnalysisJobStore = Depends(get_analysis_job_store),
) -> AnalysisStatusOut | JSONResponse:
    job = store.get(analysis_id)
    if job is None:
        return JSONResponse(
            status_code=404,
            content={
                "code": ANALYSIS_NOT_FOUND,
                "message": "Bu kimlikle bir analiz bulunamadı. Sunucu yeniden başlatıldıysa analiz kaydı silinmiş olabilir.",
            },
        )
    return AnalysisStatusOut(
        analysis_id=job.analysis_id,
        status=job.status.value,
        message=job.message,
        subscriber_count=job.subscriber_count,
        analyzed_count=job.analyzed_count,
        failed_count=job.failed_count,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        summary=job.summary if job.status is AnalysisStatus.COMPLETED else None,
    )
