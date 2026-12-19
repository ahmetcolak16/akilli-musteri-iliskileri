"""Sunucunun ayakta olduğunu doğrulayan uç nokta."""

from fastapi import APIRouter

from app.api.errors import error_responses

router = APIRouter(prefix="/api", tags=["sistem"])


@router.get("/health", responses=error_responses(500))
def health() -> dict[str, str]:
    return {"status": "ok"}
