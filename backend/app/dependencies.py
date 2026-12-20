"""FastAPI bağımlılıkları.

Uç noktalar depoyu ve analizörü `Depends(...)` ile alır; testlerde
`app.dependency_overrides` ile değiştirilir. Analiz durumu her zaman yüklemenin yazıldığı
depodan okunur. Analizörü `ANALYZER` ayarı seçer (`real` ya da `fake`).
Oturum isteyen işlemler `current_user` bağımlılığını kullanır; kullanıcı ve rol yalnız buradan gelir.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

from fastapi import Depends
from fastapi.security import APIKeyCookie

from app.api.errors import ApiError
from app.config import get_settings
from app.db import get_pool
from app.repositories.base import (
    AnalysisStore,
    DecisionStore,
    ResultStore,
    SubscriberRepository,
    UserAccount,
    UserStore,
)
from app.repositories.memory import InMemorySubscriberRepository
from app.repositories.postgres_imports import PostgresSubscriberRepository
from app.services.analyzer import Analyzer, FakeAnalyzer
from app.services.real_analyzer import load_real_analyzer
from app.services.sessions import SessionStore

SESSION_COOKIE = "session"

# Çerezin değeri ya da None; oturumun geçerliliğine `current_user` bakar.
session_token = APIKeyCookie(name=SESSION_COOKIE, scheme_name="session", auto_error=False)


@lru_cache
def _repository() -> SubscriberRepository:
    database_url = get_settings().database_url
    if database_url:
        return PostgresSubscriberRepository(get_pool(database_url))
    return InMemorySubscriberRepository()


@lru_cache
def _analyzer() -> Analyzer:
    # Model uygulama ömrü boyunca bir kez yüklenir.
    return FakeAnalyzer() if get_settings().analyzer == "fake" else load_real_analyzer()


def get_subscriber_repository() -> SubscriberRepository:
    return _repository()


def get_analysis_job_store(
    repository: SubscriberRepository = Depends(get_subscriber_repository),
) -> AnalysisStore:
    return repository.analyses


def _needs_postgresql() -> ApiError:
    return ApiError(
        500, "internal_error", "Bu işlem için PostgreSQL gerekir (DATABASE_URL tanımlı değil)."
    )


def get_result_store(
    repository: SubscriberRepository = Depends(get_subscriber_repository),
) -> ResultStore:
    if repository.results is None:
        raise _needs_postgresql()
    return repository.results


def get_user_store(
    repository: SubscriberRepository = Depends(get_subscriber_repository),
) -> UserStore:
    if repository.users is None:
        raise _needs_postgresql()
    return repository.users


def get_decision_store(
    repository: SubscriberRepository = Depends(get_subscriber_repository),
) -> DecisionStore:
    if repository.decisions is None:
        raise _needs_postgresql()
    return repository.decisions


@lru_cache
def get_session_store() -> SessionStore:
    return SessionStore()


def current_user(
    token: str | None = Depends(session_token),
    sessions: SessionStore = Depends(get_session_store),
    users: UserStore = Depends(get_user_store),
) -> UserAccount:
    """Oturumdaki etkin kullanıcı. Her başarılı istek hareketsizlik süresini baştan başlatır."""
    session = sessions.get(token) if token else None
    if session is not None:
        found = users.load_for_session(session.user_id)
        if found is not None:
            user, timeout_minutes = found
            unchanged = user.status == "active" and user.password_hash == session.password_hash
            if unchanged and sessions.renew(token, timeout_minutes * 60):
                return user
        sessions.remove(token)
    raise ApiError(401, "session_invalid", "Oturum geçersiz veya süresi doldu.")


def require_role(role: str) -> Callable[..., None]:
    """Yalnız bu roldeki kullanıcıya izin veren bağımlılık; diğerleri 403 alır."""

    def check(user: UserAccount = Depends(current_user)) -> None:
        if user.role != role:
            raise ApiError(403, "forbidden", "Bu işlem için yetkiniz yok.")

    return check


def get_analyzer() -> Analyzer:
    return _analyzer()
