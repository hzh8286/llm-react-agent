"""缓存与限流：配置了可达 Redis 就用 Redis（多进程/容器共享），否则退回进程内实现。

进程内实现仅适合单实例开发演示；生产多 worker 必须使用 Redis。
"""
import json
import time
from typing import Any

from loguru import logger

from .config import settings

_redis = None
_redis_tried = False
_memory_store: dict[str, tuple[float, str]] = {}


async def get_redis():
    global _redis, _redis_tried
    if not settings.REDIS_URL or _redis_tried:
        return _redis
    _redis_tried = True
    try:
        import redis.asyncio as aioredis

        client = aioredis.from_url(settings.REDIS_URL, decode_responses=True, socket_timeout=2)
        await client.ping()
        _redis = client
        logger.info("已连接 Redis：{}", settings.REDIS_URL.split("@")[-1])
    except Exception as e:  # noqa: BLE001
        logger.warning("Redis 不可用，退回进程内缓存/限流：{}", e)
        _redis = None
    return _redis


async def cache_get(key: str) -> Any | None:
    r = await get_redis()
    try:
        if r is not None:
            raw = await r.get(key)
        else:
            item = _memory_store.get(key)
            if item is None:
                return None
            expire_at, raw = item
            if expire_at < time.time():
                _memory_store.pop(key, None)
                return None
        return json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001
        return None


async def cache_set(key: str, value: Any, ttl: int = 3600) -> None:
    raw = json.dumps(value, ensure_ascii=False)
    r = await get_redis()
    try:
        if r is not None:
            await r.set(key, raw, ex=ttl)
        else:
            _memory_store[key] = (time.time() + ttl, raw)
    except Exception:  # noqa: BLE001
        pass


async def rate_limit(user_id: int, limit_per_minute: int) -> tuple[bool, int]:
    """固定窗口计数。返回 (是否放行, 剩余秒数)。"""
    window = int(time.time() // 60)
    key = f"rl:{user_id}:{window}"
    r = await get_redis()
    try:
        if r is not None:
            count = await r.incr(key)
            if count == 1:
                await r.expire(key, 65)
        else:
            now = time.time()
            # 简单清理过期键
            expired = [k for k, (exp, _) in _memory_store.items() if exp < now]
            for k in expired:
                _memory_store.pop(k, None)
            expire_at = (window + 1) * 60
            _, raw = _memory_store.get(key, (expire_at, "0"))
            count = int(raw) + 1
            _memory_store[key] = (expire_at, str(count))
        if count > limit_per_minute:
            return False, 60 - int(time.time() % 60)
        return True, 0
    except Exception:  # noqa: BLE001  限流器故障不应阻断正常请求
        return True, 0
