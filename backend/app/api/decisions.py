"""Onay/ret kararı (B7). Yalnız Müşteri İlişkileri Yetkilisi karar verebilir.

POST /api/recommendations/{recommendation_id}/decision → 201. Kayıtlı karar kesindir: geri alınamaz,
değiştirilemez ve aynı kararı tekrar göndermek de 409 döner.

| Kod                           | Durum | Anlamı                                           |
|-------------------------------|-------|--------------------------------------------------|
| recommendation_not_found      | 404   | Böyle bir öneri yok                              |
| no_actionable_offer           | 409   | Kayıtta uygulanacak teklif yok                   |
| decision_already_recorded     | 409   | Karar daha önce verildi                          |
| recommendation_superseded     | 409   | Daha yeni bir analiz bu önerinin yerini aldı     |
| decision_storage_error        | 503   | Kayıt yazılamadı; karar, takip ve kaynak değişmedi |
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.errors import ApiError, error_responses
from app.api.schemas import DecisionIn, DecisionOut, RecommendationIdPath
from app.dependencies import current_user, get_decision_store, require_role
from app.repositories.base import OFFICER_ROLE, DecisionRefused, DecisionStore, RepositoryError, UserAccount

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
    """Onay ayrılan kaynağı harcar ve "Sonuç bekliyor" takibi açar; ret kaynağı serbest bırakır."""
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
