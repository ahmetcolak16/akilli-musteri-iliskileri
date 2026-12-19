"""Akıllı Müşteri İlişkileri FastAPI uygulamasının giriş noktası."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.analyses import router as analyses_router
from app.api.errors import InternalErrorMiddleware, install_error_handlers
from app.api.health import router as health_router
from app.api.imports import router as imports_router
from app.api.results import router as results_router
from app.config import Settings, get_settings
from app.db import describe, get_pool
from app.dependencies import get_analyzer, get_subscriber_repository
from app.repositories.base import RepositoryError

logger = logging.getLogger("uvicorn.error")  # sunucu penceresinde görünür


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        repository = get_subscriber_repository()  # havuz ilk isteği beklemeden açılır
        if settings.database_url:
            logger.info("Kayıtlar PostgreSQL'e yazılıyor: %s", describe(settings.database_url))
        else:
            logger.warning("DATABASE_URL tanımlı değil; kayıtlar bellekte, sunucu kapanınca silinir.")
        try:
            interrupted = repository.analyses.fail_interrupted_runs()
        except RepositoryError:
            logger.warning("Veritabanına ulaşılamadı; yarıda kalan analizler denetlenemedi.")
        else:
            if interrupted:
                logger.warning("Yarıda kalan %d analiz başarısız olarak işaretlendi.", interrupted)
        get_analyzer()  # model ilk yüklemeyi beklemeden hazırlanır
        if settings.analyzer == "fake":
            logger.warning("ANALYZER=fake: analiz sonuçları örnektir, gerçek model çıktısı değildir.")
        yield
        repository.analyses.close()
        if settings.database_url:
            get_pool(settings.database_url).close()

    application = FastAPI(
        lifespan=lifespan,
        title="Akıllı Müşteri İlişkileri API",
        version="0.1.0",
        description="Sentetik abone verilerini içe aktaran ve analiz sonuçlarını sunan arka uç.",
    )

    install_error_handlers(application)
    # CORS'tan önce eklenir ki 500 yanıtları da CORS başlıklarını taşısın.
    application.add_middleware(InternalErrorMiddleware)

    # Yalnızca yerel React geliştirme sunucusundan gelen tarayıcı isteklerine izin verilir.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    application.include_router(health_router)
    application.include_router(imports_router)
    application.include_router(analyses_router)
    application.include_router(results_router)
    return application


app = create_app()
