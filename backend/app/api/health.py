"""Sunucunun ayakta olduğunu doğrulayan uç nokta."""

from fastapi import APIRouter

from app.api.errors import error_responses
from app.api.schemas import HealthOut

router = APIRouter(prefix="/api", tags=["sistem"])


@router.get("/health", response_model=HealthOut, responses=error_responses(500))
def health() -> HealthOut:
    return HealthOut(status="ok")
