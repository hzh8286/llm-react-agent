"""对话编排：历史裁剪 -> 追问改写 -> 混合检索 -> 阈值兜底 -> 流式生成 -> 落库与计费日志。"""
import time

from loguru import logger
from sqlalchemy import select

from .config import settings
from .db import SessionLocal
from .docproc import token_estimate
from .llm import LLMError, chat_once, stream_chat
from .models import Conversation, LLMLog, Message, PromptTemplate
from .observability import get_trace_id
from .prompts import DEFAULT_PROMPTS, FALLBACK_NO_CONTEXT, render
from .retrieval import hybrid_retrieve


async def _load_history(db, conv_id: int) -> list[dict]:
    rows = (
        await db.execute(
            select(Message)
            .where(Message.conv_id == conv_id)
            .order_by(Message.id.desc())
            .limit(settings.HISTORY_TURNS * 2)
        )
    ).scalars().all()
    rows = list(reversed(rows))

    kept: list[Message] = []
    used = 0
    for msg in reversed(rows):
        cost = token_estimate(msg.content)
        if kept and used + cost > settings.HISTORY_TOKEN_BUDGET:
            break
        kept.insert(0, msg)
        used += cost
    return [{"role": m.role, "content": m.content} for m in kept]


def _history_text(history: list[dict]) -> str:
    if not history:
        return "（无）"
    lines = []
    for m in history:
        speaker = "员工" if m["role"] == "user" else "助手"
        lines.append(f"{speaker}：{m['content']}")
    return "\n".join(lines)


async def _get_prompt(db, code: str) -> str:
    tpl = await db.scalar(
        select(PromptTemplate)
        .where(PromptTemplate.code == code, PromptTemplate.is_active.is_(True))
        .order_by(PromptTemplate.version.desc())
    )
    if tpl:
        return tpl.template
    return DEFAULT_PROMPTS[code][1]


def _to_citations(chunks: list[dict]) -> list[dict]:
    return [
        {
            "document_id": c.get("doc_id"),
            "filename": c.get("filename", ""),
            "chunk_index": c.get("chunk_index", 0),
            # 启用 Rerank 后优先展示交叉编码器相关性分，否则用融合分
            "score": c.get("rerank_score", c.get("score", 0)),
            "snippet": c["content"][:180],
        }
        for c in chunks
    ]


async def answer_events(
    user_id: int, kb_id: int, message: str, conversation_id: int | None
):
    """异步生成器，产出 SSE 事件 dict。路由层负责序列化。"""
    trace_id = get_trace_id()
    start = time.perf_counter()

    async with SessionLocal() as db:
        from .models import KnowledgeBase

        kb = await db.get(KnowledgeBase, kb_id)
        if kb is None:
            yield {"type": "error", "message": "知识库不存在"}
            return

        conv = None
        if conversation_id:
            conv = await db.get(Conversation, conversation_id)
            if conv is None or conv.user_id != user_id or conv.kb_id != kb_id:
                yield {"type": "error", "message": "会话不存在或无权访问"}
                return

        # 先取历史，再写入本轮用户消息
        if conv is not None:
            history = await _load_history(db, conv.id)
            conv_id = conv.id
        else:
            history = []
            conv = Conversation(
                user_id=user_id, kb_id=kb_id, title=message[:24] or "新会话"
            )
            db.add(conv)
            await db.commit()
            await db.refresh(conv)
            conv_id = conv.id

        db.add(Message(conv_id=conv_id, role="user", content=message))
        await db.commit()
        yield {"type": "meta", "conversation_id": conv_id}

        # 1) 多轮追问改写（失败则用原问题，不阻断）
        retrieval_query = message
        if history:
            try:
                rewrite_tpl = await _get_prompt(db, "rewrite")
                rewritten, usage = await chat_once(
                    [
                        {
                            "role": "user",
                            "content": render(
                                rewrite_tpl,
                                history=_history_text(history),
                                question=message,
                            ),
                        }
                    ]
                )
                if rewritten and len(rewritten) <= 500:
                    retrieval_query = rewritten
                db.add(
                    LLMLog(
                        trace_id=trace_id,
                        user_id=user_id,
                        kind="rewrite",
                        model=settings.MODEL_NAME,
                        prompt_tokens=usage.get("prompt_tokens", 0),
                        completion_tokens=usage.get("completion_tokens", 0),
                        total_tokens=usage.get("total_tokens", 0),
                        status="success",
                    )
                )
            except LLMError as e:
                logger.warning("追问改写失败，使用原问题：{}", e)

        # 2) 混合检索 + 阈值兜底
        try:
            chunks = await hybrid_retrieve(
                db, kb_id, kb.allowed_dept, retrieval_query
            )
        except Exception as e:  # noqa: BLE001
            logger.exception("检索异常")
            db.add(
                LLMLog(
                    trace_id=trace_id, user_id=user_id, kind="retrieval",
                    model="", status="failed", error=str(e)[:1000],
                )
            )
            await db.commit()
            yield {"type": "error", "message": "检索服务异常，请稍后重试"}
            return

        citations = _to_citations(chunks)
        yield {"type": "citations", "items": citations}

        # 3) 资料不足：不调用生成模型，直接兜底，避免幻觉与无效 token 花费
        if not chunks:
            latency = int((time.perf_counter() - start) * 1000)
            db.add(
                Message(
                    conv_id=conv_id, role="assistant", content=FALLBACK_NO_CONTEXT,
                    citations=[], latency_ms=latency,
                )
            )
            db.add(
                LLMLog(
                    trace_id=trace_id, user_id=user_id, kind="chat_abstain",
                    model=settings.MODEL_NAME, latency_ms=latency, status="abstain",
                )
            )
            await db.commit()
            yield {"type": "delta", "text": FALLBACK_NO_CONTEXT}
            yield {
                "type": "done",
                "conversation_id": conv_id,
                "usage": {},
                "latency_ms": latency,
                "abstained": True,
            }
            return

        # 4) 组装 Prompt 并流式生成
        system_tpl = await _get_prompt(db, "rag_system")
        user_tpl = await _get_prompt(db, "rag_user")
        context_blocks = []
        for i, c in enumerate(chunks, 1):
            context_blocks.append(
                f"[{i}]（来源：{c.get('filename', '未知文档')} 第{c.get('chunk_index', 0) + 1}段）\n{c['content']}"
            )
        messages = [
            {"role": "system", "content": render(system_tpl, company=kb.name)},
            {
                "role": "user",
                "content": render(
                    user_tpl,
                    context="\n\n".join(context_blocks),
                    history=_history_text(history),
                    question=message,
                ),
            },
        ]

        answer = ""
        usage: dict = {}
        status = "success"
        error_msg = ""
        try:
            async for kind, payload in stream_chat(messages):
                if kind == "delta":
                    answer += payload
                    yield {"type": "delta", "text": payload}
                elif kind == "usage":
                    usage = payload or {}
        except LLMError as e:
            status = "failed"
            error_msg = str(e)[:1000]
            logger.error("生成失败：{}", e)
            notice = "模型服务暂时不可用，请稍后重试。"
            if answer:
                yield {"type": "delta", "text": "\n\n[连接中断，以上为已生成的部分内容]"}
            else:
                answer = notice
                yield {"type": "delta", "text": notice}

        latency = int((time.perf_counter() - start) * 1000)
        assistant_msg = Message(
            conv_id=conv_id,
            role="assistant",
            content=answer,
            citations=citations,
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            latency_ms=latency,
        )
        db.add(assistant_msg)
        db.add(
            LLMLog(
                trace_id=trace_id,
                user_id=user_id,
                kind="chat",
                model=settings.MODEL_NAME,
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
                total_tokens=usage.get("total_tokens", 0),
                latency_ms=latency,
                status=status,
                error=error_msg,
            )
        )
        await db.commit()
        await db.refresh(assistant_msg)

        yield {
            "type": "done",
            "conversation_id": conv_id,
            "message_id": assistant_msg.id,
            "usage": usage,
            "latency_ms": latency,
            "abstained": False,
        }
