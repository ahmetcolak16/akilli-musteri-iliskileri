"""Sunucunun ayakta olduğunu doğrulayan uç nokta."""

from fastapi import APIRouter

router = APIRouter(prefix="/api", tags=["sistem"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
