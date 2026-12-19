"""管理端：用量统计与模型调用日志（仅管理员）。"""
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models import (
    Chunk,
    Conversation,
    Document,
    LLMLog,
    Message,
    User,
    KnowledgeBase,
)
from ..schemas import StatsOut
from ..security import require_admin

router = APIRouter(prefix="/api/admin", tags=["管理"])


@router.get("/stats", response_model=StatsOut)
async def stats(db: AsyncSession = Depends(get_db), _=Depends(require_admin)):
    async def count(model):
        return await db.scalar(select(func.count(model.id))) or 0

    total_tokens = await db.scalar(
        select(func.coalesce(func.sum(LLMLog.total_tokens), 0))
    )
    failed_docs = await db.scalar(
        select(func.count(Document.id)).where(Document.status == "failed")
    )
    return StatsOut(
        user_count=await count(User),
        kb_count=await count(KnowledgeBase),
        document_count=await count(Document),
        chunk_count=await count(Chunk),
        message_count=await count(Message),
        total_tokens=int(total_tokens or 0),
        failed_documents=int(failed_docs or 0),
    )


@router.get("/logs")
async def recent_logs(limit: int = 50, db: AsyncSession = Depends(get_db), _=Depends(require_admin)):
    limit = min(limit, 200)
    rows = (
        await db.execute(select(LLMLog).order_by(LLMLog.id.desc()).limit(limit))
    ).scalars().all()
    return [
        {
            "id": r.id,
            "trace_id": r.trace_id,
            "user_id": r.user_id,
            "kind": r.kind,
            "model": r.model,
            "total_tokens": r.total_tokens,
            "latency_ms": r.latency_ms,
            "status": r.status,
            "error": r.error[:200],
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
