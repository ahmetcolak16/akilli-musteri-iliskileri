"""Kullanıcı hesapları ve sistem ayarları (B6). Bütün işlemler yalnız Sistem Yöneticisi içindir.

| Adres                              | Hata                                        |
|------------------------------------|---------------------------------------------|
| GET /api/users                     |                                             |
| PATCH /api/users/{user_id}/status  | 404 user_not_found, 409 protected_account   |
| GET, PUT /api/settings             |                                             |

Diğer roller 403 `forbidden`, geçersiz alanlar 422 `validation_error` alır. Yeni oturum süresi ve
hesap durumu açık oturumlara da uygulanır, çünkü ikisi de her istekte veritabanından okunur.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.errors import ApiError, error_responses
from app.api.schemas import SystemSettings, UserIdPath, UserListOut, UserOut, UserStatusIn
from app.dependencies import current_user, get_user_store, require_role
from app.repositories.base import ADMIN_ROLE, UserAccount, UserStore

router = APIRouter(prefix="/api", tags=["yönetici"], dependencies=[Depends(require_role(ADMIN_ROLE))])


@router.get(
    "/users",
    response_model=UserListOut,
    summary="Hesapları listele",
    responses=error_responses(401, 403, 422, 500),
)
def list_users(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    users: UserStore = Depends(get_user_store),
) -> UserListOut:
    accounts, total = users.list_users(page, page_size)
    return UserListOut(
        items=[UserOut.from_account(account) for account in accounts],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.patch(
    "/users/{user_id}/status",
    response_model=UserOut,
    summary="Hesap durumunu değiştir",
    responses=error_responses(401, 403, 404, 409, 422, 500),
)
def change_status(
    user_id: UserIdPath, body: UserStatusIn, users: UserStore = Depends(get_user_store)
) -> UserOut:
    account = users.set_status(user_id, body.status)
    if account is None:
        raise ApiError(404, "user_not_found", "İstenen hesap bulunamadı.")
    if account.is_protected:
        raise ApiError(409, "protected_account", "Korumalı hesabın durumu değiştirilemez.")
    return UserOut.from_account(account)


@router.get(
    "/settings",
    response_model=SystemSettings,
    summary="Ayarları getir",
    responses=error_responses(401, 403, 500),
)
def read_settings(users: UserStore = Depends(get_user_store)) -> SystemSettings:
    return SystemSettings(**users.read_settings())


@router.put(
    "/settings",
    response_model=SystemSettings,
    summary="Ayarları kaydet",
    responses=error_responses(401, 403, 422, 500),
)
def save_settings(
    body: SystemSettings,
    users: UserStore = Depends(get_user_store),
    user: UserAccount = Depends(current_user),
) -> SystemSettings:
    """İki alan birlikte gönderilir. Bütçe modu ve kaynak sayaçları buradan değişmez."""
    saved = users.save_settings(body.session_timeout_minutes, body.notifications_enabled, user.user_id)
    return SystemSettings(**saved)
