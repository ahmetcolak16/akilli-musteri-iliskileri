"""Abone listesi ve abone detayı (B5). `GET` işlemleri inceleme kaydı oluşturmaz;
inceleme yalnız `PUT .../review` ile yazılır.

| Adres                                       | Hata                                                     |
|---------------------------------------------|----------------------------------------------------------|
| GET /api/analyses/{analysis_id}/subscribers | 404 analysis_not_found, 409 analysis_not_ready           |
| GET /api/results/{analysis_result_id}       | 404 result_not_found                                     |
| PUT /api/results/{...}/review               | 404 result_not_found                                     |

Geçersiz filtre, sayfa ya da kimlik 422 `validation_error` döner. Filtreler birlikte uygulanır.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.api.errors import ApiError, error_responses
from app.api.schemas import AnalysisIdPath, ResultDetailOut, ResultIdPath, ReviewOut, SubscriberListOut
from app.dependencies import current_user, get_analysis_job_store, get_result_store
from app.repositories.analysis_jobs import AnalysisStatus
from app.repositories.base import AnalysisStore, ResultQuery, ResultStore, UserAccount
from app.services.mapping import to_detail, to_list_item

router = APIRouter(prefix="/api", tags=["aboneler"])

_READY = (AnalysisStatus.COMPLETED, AnalysisStatus.COMPLETED_WITH_ERRORS)
# Kayıt gününden geriye doğru en çok kaç gün (kayıt günü = 0).
_LOGIN_WINDOWS = {"day0": 0, "last7": 6, "last30": 29}


@router.get(
    "/analyses/{analysis_id}/subscribers",
    response_model=SubscriberListOut,
    summary="Aboneleri listele",
    responses=error_responses(401, 403, 404, 409, 422, 500),
)
def list_subscribers(
    analysis_id: AnalysisIdPath,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str | None, Query(description="Ad ve ana risk sinyalinde arama")] = None,
    risk_level: Literal["Düşük", "Orta", "Yüksek"] | None = None,
    review_status: Literal["reviewed", "unreviewed"] | None = None,
    decision: Literal["approved", "rejected", "undecided"] | None = None,
    category: Literal["Ödeme", "Teknik Sorun", "İptal Talebi", "Diğer"] | None = None,
    cancellation_intent: bool | None = None,
    last_login_window: Annotated[
        Literal["day0", "last7", "last30"] | None,
        Query(description="Kayıt gününe göre 0, 0–6 ya da 0–29 gün. Girişi bilinmeyenler gelmez."),
    ] = None,
    sort: Literal["risk_desc", "risk_asc", "name_asc", "last_login_desc"] = "risk_desc",
    analyses: AnalysisStore = Depends(get_analysis_job_store),
    results: ResultStore = Depends(get_result_store),
) -> SubscriberListOut:
    search = (q or "").strip()
    if "\x00" in search:  # PostgreSQL metni bu karakteri taşıyamaz
        raise ApiError(422, "validation_error", "Gönderilen alanlar geçersiz.")
    job = analyses.get(analysis_id)
    if job is None:
        raise ApiError(404, "analysis_not_found", "İstenen analiz bulunamadı.")
    if job.status not in _READY:
        raise ApiError(409, "analysis_not_ready", "Analiz sonuçları hazır değil.")
    found = results.list_results(
        analysis_id,
        ResultQuery(
            page=page,
            page_size=page_size,
            sort=sort,
            search=search or None,
            risk_level=risk_level,
            review_status=review_status,
            decision=decision,
            category=category,
            cancellation_intent=cancellation_intent,
            last_login_days=_LOGIN_WINDOWS[last_login_window] if last_login_window else None,
        ),
    )
    return SubscriberListOut(
        items=[to_list_item(row) for row in found.rows],
        page=page,
        page_size=page_size,
        total=found.total,
    )


@router.get(
    "/results/{analysis_result_id}",
    response_model=ResultDetailOut,
    summary="Abone ayrıntısını getir",
    responses=error_responses(401, 403, 404, 422, 500),
)
def get_result(
    analysis_result_id: ResultIdPath,
    results: ResultStore = Depends(get_result_store),
) -> ResultDetailOut:
    row = results.get_result(analysis_result_id)
    if row is None:
        raise ApiError(404, "result_not_found", "İstenen abone sonucu bulunamadı.")
    return ResultDetailOut(**to_detail(row))


@router.put(
    "/results/{analysis_result_id}/review",
    response_model=ReviewOut,
    summary="İlk başarılı görüntülemeyi kaydet",
    responses=error_responses(401, 403, 404, 422, 500),
)
def review_result(
    analysis_result_id: ResultIdPath,
    results: ResultStore = Depends(get_result_store),
    user: UserAccount = Depends(current_user),
) -> ReviewOut:
    """Tekrarlanırsa ilk inceleyen kullanıcı ve ilk zaman değişmeden döner."""
    row = results.mark_reviewed(analysis_result_id, user.user_id)
    if row is None:
        raise ApiError(404, "result_not_found", "İstenen abone sonucu bulunamadı.")
    return ReviewOut(
        review_status=row["review_status"],
        reviewed_at=row["reviewed_at"],
        reviewed_by_user_id=str(row["reviewed_by_user_id"]),
    )
