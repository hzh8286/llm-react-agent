"""健康检查与就绪探针。"""
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_db

router = APIRouter(tags=["健康检查"])


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)):
    db_ok = True
    try:
        await db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.APP_NAME,
        "database": db_ok,
        "model": settings.MODEL_NAME,
        "embedding_provider": settings.EMBEDDING_PROVIDER
        if settings.EMBEDDING_API_KEY or settings.EMBEDDING_PROVIDER == "hash"
        else "missing_key(hash fallback)",
        "task_backend": settings.TASK_BACKEND,
    }
