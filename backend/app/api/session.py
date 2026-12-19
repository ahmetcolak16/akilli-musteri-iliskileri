"""Giriş, aktif kullanıcı ve çıkış (B6).

| Adres               | Yanıt                                                                     |
|---------------------|---------------------------------------------------------------------------|
| POST /api/session   | 200 + `session` çerezi · 401 invalid_credentials · 403 account_inactive   |
| GET /api/session    | 200 aktif kullanıcı · 401 session_invalid                                 |
| DELETE /api/session | 200 · 401 session_invalid                                                 |

Yanlış kullanıcı adı ile yanlış parola aynı yanıtı alır. Hesabın pasif olduğu yalnız doğru
parolayla girene söylenir.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from app.api.errors import ApiError, error_responses
from app.api.schemas import LoginIn, LogoutOut, UserOut
from app.dependencies import (
    SESSION_COOKIE,
    current_user,
    get_session_store,
    get_user_store,
    session_token,
)
from app.repositories.base import UserAccount, UserStore
from app.services.security import verify_password, waste_password_check
from app.services.sessions import SessionStore

router = APIRouter(prefix="/api", tags=["oturum"])

# Tarayıcılar `Secure` çerezi http://localhost adresinde de kabul eder.
_COOKIE = {"key": SESSION_COOKIE, "httponly": True, "secure": True, "samesite": "lax", "path": "/"}


def _user_out(user: UserAccount) -> UserOut:
    return UserOut(
        user_id=str(user.user_id),
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        status=user.status,
        is_protected=user.is_protected,
    )


@router.post(
    "/session", response_model=UserOut, summary="Oturum aç", responses=error_responses(401, 403, 422, 500)
)
def login(
    body: LoginIn,
    response: Response,
    users: UserStore = Depends(get_user_store),
    sessions: SessionStore = Depends(get_session_store),
    old_token: str | None = Depends(session_token),
) -> UserOut:
    user = users.find(body.username)
    if user is None:
        waste_password_check(body.password)
    if user is None or not verify_password(body.password, user.password_hash):
        raise ApiError(401, "invalid_credentials", "Kullanıcı adı veya parola hatalı.")
    if user.status != "active":
        raise ApiError(403, "account_inactive", "Hesap etkin değil.")
    if old_token:
        sessions.remove(old_token)
    response.set_cookie(value=sessions.create(user.user_id, user.password_hash), **_COOKIE)
    return _user_out(user)


@router.get(
    "/session", response_model=UserOut, summary="Aktif kullanıcı", responses=error_responses(401, 403, 500)
)
def me(user: UserAccount = Depends(current_user)) -> UserOut:
    return _user_out(user)


@router.delete(
    "/session",
    response_model=LogoutOut,
    summary="Oturumu kapat",
    responses=error_responses(401, 403, 500),
    dependencies=[Depends(current_user)],
)
def logout(
    response: Response,
    token: str = Depends(session_token),
    sessions: SessionStore = Depends(get_session_store),
) -> LogoutOut:
    sessions.remove(token)
    response.delete_cookie(**_COOKIE)
    return LogoutOut(logged_out=True)
