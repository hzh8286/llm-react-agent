"""大模型 / Embedding / Rerank 统一封装。

- 对话：SSE 流式，区分可重试错误（429/5xx/超时/网络），指数退避重试。
- Embedding：默认硅基流动 bge-m3；无密钥时可退回本地哈希向量（仅用于跑通）。
- Rerank：可选硅基流动重排，失败不影响主链路。
"""
import asyncio
import hashlib
import math
import re
from collections.abc import AsyncIterator

import httpx
from loguru import logger

from .config import settings

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_WORD_RE = re.compile(r"[a-z0-9_]+")


class LLMError(Exception):
    pass


def _auth_headers() -> dict:
    return {
        "Authorization": f"Bearer {settings.API_KEY}",
        "Content-Type": "application/json",
    }


async def _post_json(url: str, payload: dict, headers: dict | None = None) -> dict:
    """非流式 POST，带超时与可重试错误退避。"""
    headers = headers or _auth_headers()
    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=settings.LLM_TIMEOUT) as client:
        for attempt in range(settings.LLM_MAX_RETRIES):
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_exc = LLMError(f"可重试状态 {resp.status_code}: {resp.text[:200]}")
                elif resp.status_code >= 400:
                    raise LLMError(f"模型接口错误 {resp.status_code}: {resp.text[:300]}")
                else:
                    return resp.json()
            except (httpx.TimeoutException, httpx.NetworkError) as e:
                last_exc = e
            await asyncio.sleep(0.8 * (2**attempt))
    raise LLMError(f"模型请求失败，已重试 {settings.LLM_MAX_RETRIES} 次：{last_exc}")


async def stream_chat(
    messages: list[dict], temperature: float = 0.3
) -> AsyncIterator[tuple[str, dict | str]]:
    """流式对话。yield ("delta", 文本片段)，最后 yield ("usage", usage字典)。"""
    payload = {
        "model": settings.MODEL_NAME,
        "messages": messages,
        "stream": True,
        "temperature": temperature,
        "stream_options": {"include_usage": True},
    }
    last_exc: Exception | None = None

    for attempt in range(settings.LLM_MAX_RETRIES):
        client = httpx.AsyncClient(timeout=settings.LLM_TIMEOUT)
        try:
            req = client.build_request(
                "POST", settings.BASE_URL, json=payload, headers=_auth_headers()
            )
            resp = await client.send(req, stream=True)
            if resp.status_code in (429, 500, 502, 503, 504):
                body = (await resp.aread()).decode("utf-8", "ignore")[:200]
                await resp.aclose()
                await client.aclose()
                last_exc = LLMError(f"可重试状态 {resp.status_code}: {body}")
                await asyncio.sleep(0.8 * (2**attempt))
                continue
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", "ignore")[:300]
                await resp.aclose()
                await client.aclose()
                raise LLMError(f"模型接口错误 {resp.status_code}: {body}")

            usage: dict = {}
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    import json

                    obj = json.loads(data)
                except ValueError:
                    continue
                if obj.get("usage"):
                    usage = obj["usage"]
                choices = obj.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        yield "delta", piece
            await resp.aclose()
            await client.aclose()
            yield "usage", usage
            return
        except (httpx.TimeoutException, httpx.NetworkError) as e:
            await client.aclose()
            last_exc = e
            await asyncio.sleep(0.8 * (2**attempt))
        except LLMError:
            await client.aclose()
            raise

    raise LLMError(f"流式对话失败，已重试：{last_exc}")


async def chat_once(messages: list[dict], temperature: float = 0.1) -> tuple[str, dict]:
    """非流式对话（用于追问改写等内部任务）。"""
    data = await _post_json(
        settings.BASE_URL,
        {
            "model": settings.MODEL_NAME,
            "messages": messages,
            "stream": False,
            "temperature": temperature,
        },
    )
    content = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    return content.strip(), data.get("usage", {})


def _hash_embed(text: str, dim: int) -> list[float]:
    """无外部模型的词法哈希向量（仅开发兜底，不代表语义向量效果）。"""
    lower = text.lower()
    features = _WORD_RE.findall(lower)
    han = _CJK_RE.findall(lower)
    features.extend(han)
    features.extend(han[i] + han[i + 1] for i in range(len(han) - 1))
    vec = [0.0] * dim
    for feat in features:
        digest = int(hashlib.md5(feat.encode("utf-8")).hexdigest()[:8], 16)
        vec[digest % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


async def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    use_remote = settings.EMBEDDING_PROVIDER == "siliconflow" or (
        settings.EMBEDDING_PROVIDER == "auto" and bool(settings.EMBEDDING_API_KEY)
    )

    if use_remote:
        headers = {
            "Authorization": f"Bearer {settings.EMBEDDING_API_KEY}",
            "Content-Type": "application/json",
        }
        vectors: list[list[float]] = []
        batch_size = 16
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            data = await _post_json(
                settings.EMBEDDING_BASE_URL,
                {"model": settings.EMBEDDING_MODEL, "input": batch},
                headers=headers,
            )
            items = sorted(data.get("data", []), key=lambda d: d.get("index", 0))
            vectors.extend([item["embedding"] for item in items])
        return vectors

    if settings.EMBEDDING_PROVIDER == "siliconflow":
        logger.warning("未配置 EMBEDDING_API_KEY，退回本地哈希向量，检索仅作词法匹配")
    return [_hash_embed(t, settings.EMBEDDING_DIM) for t in texts]


async def rerank(query: str, documents: list[str], top_n: int) -> list[tuple[int, float]] | None:
    """调用重排模型；未配置或失败时返回 None，由调用方沿用融合排序。

    RERANK_API_KEY 留空时复用 EMBEDDING_API_KEY（同一硅基流动账号密钥）。
    """
    api_key = settings.RERANK_API_KEY or settings.EMBEDDING_API_KEY
    if not api_key or not documents:
        return None
    try:
        data = await _post_json(
            settings.RERANK_BASE_URL,
            {
                "model": settings.RERANK_MODEL,
                "query": query,
                "documents": documents,
                "top_n": min(top_n, len(documents)),
                "return_documents": False,
            },
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
        return [(int(r["index"]), float(r["relevance_score"])) for r in data.get("results", [])]
    except Exception as e:  # noqa: BLE001
        logger.warning("Rerank 调用失败，跳过重排：{}", e)
        return None
