"""Async Redis 7 client manager with mandatory `eaop:ai:obs:` prefix and Fail-Closed semantics."""

from __future__ import annotations

import asyncio
import threading
import time

from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.errors import ObsErrorCode, ServiceUnavailableError


class ObsRedisStore:
    """Manages Redis 7 state for M7 alert cooldown deduplication and live counters.

    Enforces Fail-Closed by default: when Redis is unreachable or unconfigured
    (outside explicit unit test opt-in), raises `ServiceUnavailableError(503)`.
    """

    def __init__(self, redis_url: str | None = None) -> None:
        settings = get_settings()
        self.redis_url = (redis_url if redis_url is not None else settings.REDIS_URL).strip()
        self._client: Redis | None = None
        self._mem_lock = threading.Lock()
        self._mem_kv: dict[str, tuple[float, str]] = {}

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
            self._mem_kv.clear()

    def _validate_prefix(self, key: str) -> None:
        prefix = get_settings().REDIS_KEY_PREFIX
        if not key.startswith(prefix):
            raise ValueError(f"All M7 Observability Redis keys must start with '{prefix}'")

    def _allow_memory_fallback(self) -> bool:
        settings = get_settings()
        return bool(settings.ALLOW_IN_MEMORY_REDIS_FOR_TESTS and not self.redis_url)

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

    async def acquire_alert_cooldown(self, key: str, *, ttl_seconds: int) -> bool:
        """Atomically acquire an alert cooldown lock (SET NX EX).

        Returns True if the alert should fire, False if suppressed by active cooldown.
        Fail-Closed: raises 503 if Redis is unavailable.
        """
        self._validate_prefix(key)
        ttl = max(1, int(ttl_seconds))
        client = self.get_client()
        if client is not None:
            try:
                acquired = await client.set(key, "1", ex=ttl, nx=True)
                return bool(acquired)
            except Exception as exc:
                raise ServiceUnavailableError(
                    f"Redis alert cooldown unavailable (Fail-Closed): {exc.__class__.__name__}",
                    code=ObsErrorCode.REDIS_UNAVAILABLE,
                ) from exc

        if not self._allow_memory_fallback():
            raise ServiceUnavailableError(
                "Redis alert cooldown not configured (Fail-Closed)",
                code=ObsErrorCode.REDIS_UNAVAILABLE,
            )

        now = time.monotonic()
        with self._mem_lock:
            hit = self._mem_kv.get(key)
            if hit is not None and hit[0] > now:
                return False
            self._mem_kv[key] = (now + ttl, "1")
            return True

    async def increment_window_counter(self, key: str, *, amount: int = 1, ttl_seconds: int = 3600) -> int:
        """Increment a sliding-window telemetry counter under `eaop:ai:obs:` (Fail-Closed)."""
        self._validate_prefix(key)
        ttl = max(1, int(ttl_seconds))
        client = self.get_client()
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incrby(key, int(amount))
                pipe.expire(key, ttl)
                res = await pipe.execute()
                return int(res[0])
            except Exception as exc:
                raise ServiceUnavailableError(
                    f"Redis telemetry counter unavailable (Fail-Closed): {exc.__class__.__name__}",
                    code=ObsErrorCode.REDIS_UNAVAILABLE,
                ) from exc

        if not self._allow_memory_fallback():
            raise ServiceUnavailableError(
                "Redis telemetry counter not configured (Fail-Closed)",
                code=ObsErrorCode.REDIS_UNAVAILABLE,
            )

        now = time.monotonic()
        with self._mem_lock:
            hit = self._mem_kv.get(key)
            cur = int(hit[1]) if (hit is not None and hit[0] > now) else 0
            nxt = cur + int(amount)
            self._mem_kv[key] = (now + ttl, str(nxt))
            return nxt


_redis_store: ObsRedisStore | None = None


def get_redis_store() -> ObsRedisStore:
    global _redis_store
    if _redis_store is None:
        _redis_store = ObsRedisStore()
    return _redis_store


def set_redis_store_for_tests(store: ObsRedisStore | None) -> None:
    global _redis_store
    _redis_store = store
