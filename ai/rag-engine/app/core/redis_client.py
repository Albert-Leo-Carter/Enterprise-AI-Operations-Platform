"""Async Redis 7 client manager with mandatory `eaop:ai:m6:` prefix and Fail-Closed semantics."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.errors import RagMemoryErrorCode, ServiceUnavailableError


class M6RedisStore:
    """Manages Redis 7 connection for M6 short-term memory & tool rate limiting.

    Enforces Fail-Closed by default: if Redis is configured (or fail-closed is enabled)
    and unreachable, operations raise `ServiceUnavailableError(503)` instead of degrading silently.
    """

    def __init__(self, redis_url: str | None = None) -> None:
        settings = get_settings()
        self.redis_url = (redis_url if redis_url is not None else settings.REDIS_URL).strip()
        self._client: Redis | None = None
        self._mem_lock = threading.Lock()
        self._mem_lists: dict[str, tuple[float, list[str]]] = {}

    def get_client(self) -> Redis | None:
        if not self.redis_url.startswith(("redis://", "rediss://")):
            return None
        if self._client is None:
            self._client = Redis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:
                pass
            self._client = None

    def reset_in_memory(self) -> None:
        with self._mem_lock:
            self._mem_lists.clear()

    async def probe_health(self, *, timeout_seconds: float = 2.0) -> tuple[str, str | None]:
        client = self.get_client()
        if client is None:
            return "not_configured", "not_configured"
        try:
            pong = await asyncio.wait_for(client.ping(), timeout=timeout_seconds)
            return ("ok", None) if pong else ("error", "ping_failed")
        except asyncio.TimeoutError:
            return "error", "timeout"
        except Exception:
            return "error", "connection_error"

    def _allow_memory_fallback(self) -> bool:
        settings = get_settings()
        return bool(settings.ALLOW_IN_MEMORY_REDIS_FOR_TESTS and not self.redis_url)

    async def append_session_item(self, key: str, item: dict[str, Any], *, ttl_seconds: int, max_items: int = 50) -> None:
        if not key.startswith("eaop:ai:m6:"):
            raise ValueError("All M6 Redis keys must start with 'eaop:ai:m6:'")
        payload = json.dumps(item, ensure_ascii=False)
        client = self.get_client()
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.rpush(key, payload)
                pipe.ltrim(key, -max_items, -1)
                pipe.expire(key, ttl_seconds)
                await pipe.execute()
                return
            except Exception as exc:
                raise ServiceUnavailableError(
                    f"Redis short-term memory unavailable (Fail-Closed): {exc.__class__.__name__}",
                    code=RagMemoryErrorCode.REDIS_UNAVAILABLE,
                ) from exc

        if not self._allow_memory_fallback():
            raise ServiceUnavailableError(
                "Redis short-term memory not configured (Fail-Closed)",
                code=RagMemoryErrorCode.REDIS_UNAVAILABLE,
            )

        now = time.monotonic()
        with self._mem_lock:
            exp, items = self._mem_lists.get(key, (now + ttl_seconds, []))
            if exp <= now:
                items = []
            items.append(payload)
            self._mem_lists[key] = (now + ttl_seconds, items[-max_items:])

    async def list_session_items(self, key: str, *, ttl_seconds: int | None = None) -> list[dict[str, Any]]:
        if not key.startswith("eaop:ai:m6:"):
            raise ValueError("All M6 Redis keys must start with 'eaop:ai:m6:'")
        client = self.get_client()
        if client is not None:
            try:
                raw_items = await client.lrange(key, 0, -1)
                if raw_items and ttl_seconds:
                    await client.expire(key, ttl_seconds)
                return [json.loads(x) for x in raw_items]
            except Exception as exc:
                raise ServiceUnavailableError(
                    f"Redis short-term memory unavailable (Fail-Closed): {exc.__class__.__name__}",
                    code=RagMemoryErrorCode.REDIS_UNAVAILABLE,
                ) from exc

        if not self._allow_memory_fallback():
            raise ServiceUnavailableError(
                "Redis short-term memory not configured (Fail-Closed)",
                code=RagMemoryErrorCode.REDIS_UNAVAILABLE,
            )

        now = time.monotonic()
        with self._mem_lock:
            hit = self._mem_lists.get(key)
            if not hit or hit[0] <= now:
                self._mem_lists.pop(key, None)
                return []
            if ttl_seconds:
                self._mem_lists[key] = (now + ttl_seconds, hit[1])
            return [json.loads(x) for x in hit[1]]

    async def delete_by_prefix(self, prefix: str) -> int:
        if not prefix.startswith("eaop:ai:m6:"):
            raise ValueError("All M6 Redis keys must start with 'eaop:ai:m6:'")
        client = self.get_client()
        if client is not None:
            try:
                deleted = 0
                cursor = 0
                pattern = f"{prefix}*"
                while True:
                    cursor, keys = await client.scan(cursor=cursor, match=pattern, count=200)
                    if keys:
                        deleted += int(await client.delete(*keys))
                    if cursor == 0:
                        break
                return deleted
            except Exception as exc:
                raise ServiceUnavailableError(
                    f"Redis cleanup unavailable (Fail-Closed): {exc.__class__.__name__}",
                    code=RagMemoryErrorCode.REDIS_UNAVAILABLE,
                ) from exc

        if not self._allow_memory_fallback():
            raise ServiceUnavailableError(
                "Redis cleanup not configured (Fail-Closed)",
                code=RagMemoryErrorCode.REDIS_UNAVAILABLE,
            )

        with self._mem_lock:
            matched = [k for k in self._mem_lists if k.startswith(prefix)]
            for k in matched:
                self._mem_lists.pop(k, None)
            return len(matched)


_redis_store: M6RedisStore | None = None


def get_redis_store() -> M6RedisStore:
    global _redis_store
    if _redis_store is None:
        _redis_store = M6RedisStore()
    return _redis_store


def set_redis_store_for_tests(store: M6RedisStore | None) -> None:
    global _redis_store
    _redis_store = store
