"""Bütün hata yanıtlarının ortak biçimi: {"code": ..., "message": ...}.

- Uç noktalar `ApiError` fırlatır.
- FastAPI'nin kendi doğrulama hataları 422 `validation_error` olur.
- Yakalanmayan hatalar 500 `internal_error` olur; teknik ayrıntı yalnızca günlüğe yazılır.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.schemas import ErrorOut

logger = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.body = {"code": code, "message": message, **extra}


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Uç noktanın OpenAPI belgesine ortak hata gövdesini ekler."""
    descriptions = {
        401: "Oturum yok, geçersiz ya da süresi dolmuş.",
        403: "Yetki yok.",
        404: "Kayıt bulunamadı.",
        409: "Kaydın durumu bu işleme uygun değil.",
        413: "Dosya 10 MB sınırını aşıyor.",
        422: "Geçersiz girdi.",
        500: "Beklenmeyen hata.",
        503: "Kayıtlar depoya yazılamadı; kayıt oluşturulmadı.",
    }
    return {status: {"model": ErrorOut, "description": descriptions[status]} for status in statuses}


def _validation_error() -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"code": "validation_error", "message": "Gönderilen alanlar geçersiz."},
    )


class InternalErrorMiddleware:
    """Yakalanmayan hatayı 500 `internal_error` yanıtına çevirir.

    `@app.exception_handler(Exception)` CORS katmanının dışında çalışır; o yanıtı tarayıcı
    React'e vermez. Bu katman CORS'un içinde durduğu için yanıt başlıkları eksiksiz olur.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracked_send(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except Exception:
            if started:
                raise  # Yanıt yola çıktı; yeni bir yanıt gönderilemez.
            logger.exception("Beklenmeyen hata: %s %s", scope["method"], scope["path"])
            response = JSONResponse(
                status_code=500,
                content={"code": "internal_error", "message": "İşlem tamamlanamadı."},
            )
            await response(scope, receive, send)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content=exc.body)

    @app.exception_handler(RequestValidationError)
    async def on_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _validation_error()

    @app.exception_handler(HTTPException)
    async def on_http_error(request: Request, exc: HTTPException) -> Any:
        # Okunamayan istek gövdesi (ör. bozuk multipart) sözleşmede 400 değil 422'dir.
        if exc.status_code == 400:
            return _validation_error()
        return await http_exception_handler(request, exc)
