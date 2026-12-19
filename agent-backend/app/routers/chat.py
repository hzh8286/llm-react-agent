"""流式问答与会话历史接口。"""
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..chat_service import answer_events
from ..config import settings
from ..db import get_db
from ..infra import rate_limit
from ..models import Conversation, Message, User
from ..observability import get_trace_id
from ..schemas import ChatRequest, ConversationOut, MessageOut
from ..security import can_access_kb, get_current_user
from ..models import KnowledgeBase

router = APIRouter(prefix="/api", tags=["问答"])


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    allowed, wait = await rate_limit(user.id, settings.RATE_LIMIT_PER_MINUTE)
    if not allowed:
        raise HTTPException(status_code=429, detail=f"请求过于频繁，请 {wait} 秒后再试")

    kb = await db.get(KnowledgeBase, body.kb_id)
    if kb is None:
        raise HTTPException(status_code=404, detail="知识库不存在")
    if not can_access_kb(user, kb.allowed_dept):
        raise HTTPException(status_code=403, detail="无权访问该知识库")

    async def event_generator():
        try:
            async for event in answer_events(
                user.id, body.kb_id, body.message, body.conversation_id
            ):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception:  # noqa: BLE001
            yield (
                "data: "
                + json.dumps(
                    {"type": "error", "message": "服务异常，请凭 trace_id 排查",
                     "trace_id": get_trace_id()},
                    ensure_ascii=False,
                )
                + "\n\n"
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    kb_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    if kb_id:
        stmt = stmt.where(Conversation.kb_id == kb_id)
    rows = (await db.execute(stmt.order_by(Conversation.id.desc()).limit(100))).scalars().all()
    return rows


@router.get("/conversations/{conv_id}/messages", response_model=list[MessageOut])
async def list_messages(
    conv_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    conv = await db.get(Conversation, conv_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="会话不存在")
    rows = (
        await db.execute(
            select(Message).where(Message.conv_id == conv_id).order_by(Message.id)
        )
    ).scalars().all()
    return rows


@router.delete("/conversations/{conv_id}", status_code=204)
async def delete_conversation(
    conv_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    conv = await db.get(Conversation, conv_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="会话不存在")
    await db.execute(delete(Message).where(Message.conv_id == conv_id))
    await db.delete(conv)
    await db.commit()
