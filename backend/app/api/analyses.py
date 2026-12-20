"""GET /api/analyses/{analysis_id}: yüklemeyle başlayan analizin durumunu döndürür.

Ön yüz `POST /api/imports` yanıtındaki `analysis_id` ile bu adresi birkaç saniyede bir
sorgular; durum `pending` ya da `running` değilse izlemeyi bırakır (NFR-014).

| status                | Anlamı                                                                  |
|-----------------------|-------------------------------------------------------------------------|
| pending               | İş oluşturuldu, henüz başlamadı                                         |
| running               | Analiz sürüyor                                                          |
| completed             | Bütün kayıtlar için sonuç üretildi                                      |
| completed_with_errors | Bütün kayıtlar işlendi, bazılarında churn, sadakat ya da Laya hata verdi |
| failed                | Analiz yarıda kaldı; hiçbir sonuç saklanmadı, nedeni `error_message`    |

Bilinmeyen kimlik 404 `analysis_not_found`, sayı olmayan kimlik 422 `validation_error` döner.
İsterler: FR-014, FR-016, NFR-014, NFR-015.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.errors import ApiError, error_responses
from app.api.schemas import AnalysisIdPath, AnalysisOut, ResourcesOut
from app.dependencies import get_analysis_job_store
from app.repositories.base import AnalysisStore

router = APIRouter(prefix="/api", tags=["analiz"])

class LatestAnalysisOut(BaseModel):
    analysis_id: str | None


@router.get(
    "/analyses/latest",
    response_model=LatestAnalysisOut,
    summary="Son oluşturulan analiz",
    responses=error_responses(401, 403, 500),
)
def get_latest_analysis(
    store: AnalysisStore = Depends(get_analysis_job_store),
) -> dict[str, str | None]:
    job = store.get_latest()
    return {
        "analysis_id": job.analysis_id if job else None
    }

@router.get(
    "/analyses/{analysis_id}",
    response_model=AnalysisOut,
    summary="Analiz ve kaynak durumu",
    responses=error_responses(401, 403, 404, 422, 500),
)
def get_analysis(
    analysis_id: AnalysisIdPath,
    store: AnalysisStore = Depends(get_analysis_job_store),
) -> AnalysisOut:
    job = store.get(analysis_id)
    if job is None:
        raise ApiError(404, "analysis_not_found", "İstenen analiz bulunamadı.")
    resources = job.resources
    return AnalysisOut(
        analysis_id=job.analysis_id,
        status=job.status,
        started_at=job.started_at,
        completed_at=job.completed_at,
        analyzed_subscriber_count=job.analyzed_subscriber_count,
        error_message=job.error_message,
        resources=ResourcesOut(
            **{name: getattr(resources, name) for name in ResourcesOut.model_fields}
        ),
    )
