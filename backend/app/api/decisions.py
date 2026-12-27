"""Onay/ret kararı ve onaylananların takip listesi (B7).

Kararı yalnız Müşteri İlişkileri Yetkilisi verebilir; takip listesini iki rol de görür.

POST /api/recommendations/{recommendation_id}/decision → 201. Kayıtlı karar kesindir: geri alınamaz,
değiştirilemez ve aynı kararı tekrar göndermek de 409 döner.

| Kod                           | Durum | Anlamı                                           |
|-------------------------------|-------|--------------------------------------------------|
| recommendation_not_found      | 404   | Böyle bir öneri yok                              |
| no_actionable_offer           | 409   | Kayıtta uygulanacak teklif yok                   |
| decision_already_recorded     | 409   | Karar daha önce verildi                          |
| recommendation_superseded     | 409   | Daha yeni bir analiz bu önerinin yerini aldı     |
| decision_storage_error        | 503   | Kayıt yazılamadı; karar, takip ve kaynak değişmedi |

GET /api/analyses/{analysis_id}/outcomes → 200 ya da 404 analysis_not_found. Bitmemiş analizde liste boştur.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.errors import ApiError, error_responses
from app.api.schemas import (
    AnalysisIdPath,
    DecisionIn,
    DecisionOut,
    OutcomeListOut,
    OutcomeOut,
    OutcomeStatus,
    OutcomeSummaryOut,
    RecommendationIdPath,
)
from app.dependencies import current_user, get_analysis_job_store, get_decision_store, require_role
from app.repositories.base import (
    OFFICER_ROLE,
    AnalysisStore,
    DecisionRefused,
    DecisionStore,
    RepositoryError,
    UserAccount,
)

router = APIRouter(prefix="/api", tags=["kararlar"])

_REFUSALS = {
    "recommendation_not_found": (404, "İstenen öneri bulunamadı."),
    "no_actionable_offer": (409, "Bu kayıt için uygulanabilir teklif yok."),
    "decision_already_recorded": (409, "Bu öneri için karar zaten kaydedildi."),
    "recommendation_superseded": (409, "Bu öneri güncelliğini yitirdi."),
}


@router.post(
    "/recommendations/{recommendation_id}/decision",
    status_code=201,
    response_model=DecisionOut,
    summary="Kesin karar kaydet",
    responses=error_responses(401, 403, 404, 409, 422, 500, 503),
    dependencies=[Depends(require_role(OFFICER_ROLE))],
)
def decide(
    recommendation_id: RecommendationIdPath,
    body: DecisionIn,
    decisions: DecisionStore = Depends(get_decision_store),
    user: UserAccount = Depends(current_user),
) -> DecisionOut:
    """Onay ayrılan kaynağı harcar ve varsa tanımlı senaryo sonucuyla takip açar; ret kaynağı serbest bırakır."""
    try:
        return DecisionOut(**decisions.decide(recommendation_id, user.user_id, body.decision))
    except DecisionRefused as refused:
        status, message = _REFUSALS[refused.code]
        raise ApiError(status, refused.code, message) from refused
    except RepositoryError as exc:
        raise ApiError(
            503,
            "decision_storage_error",
            "Karar kaydı doğrulanamadı. Sayfayı yenileyip kararın kaydedilip kaydedilmediğine bakın.",
        ) from exc


@router.get(
    "/analyses/{analysis_id}/outcomes",
    response_model=OutcomeListOut,
    summary="Aktif onaylı takipleri listele",
    responses=error_responses(401, 403, 404, 422, 500),
)
def list_outcomes(
    analysis_id: AnalysisIdPath,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    outcome_status: OutcomeStatus | None = None,
    analyses: AnalysisStore = Depends(get_analysis_job_store),
    decisions: DecisionStore = Depends(get_decision_store),
) -> OutcomeListOut:
    """Son onaylanan en üsttedir. Reddedilen ve teklif çıkmayan aboneler listede yoktur."""
    if analyses.get(analysis_id) is None:
        raise ApiError(404, "analysis_not_found", "İstenen analiz bulunamadı.")
    rows, counts = decisions.list_outcomes(analysis_id, outcome_status, page, page_size)
    return OutcomeListOut(
        items=[OutcomeOut(**row) for row in rows],
        page=page,
        page_size=page_size,
        total=counts[outcome_status] if outcome_status else sum(counts.values()),
        summary=OutcomeSummaryOut(
            returned_count=counts["Geri döndü"],
            not_returned_count=counts["Dönmedi"],
            pending_count=counts["Sonuç bekliyor"],
        ),
    )
