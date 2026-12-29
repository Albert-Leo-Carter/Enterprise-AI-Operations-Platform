"""Redis 7 Fail-Closed sliding-window rate limiter with mandatory `eaop:ai:m6:` prefix."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

REDIS_KEY_PREFIX = "eaop:ai:m6:"

_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, '-inf', now_ms - window_ms)
local current = redis.call('ZCARD', key)
if current >= limit then
    return {0, current}
end
redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms + 1000)
return {1, current + 1}
"""


class RateLimiterUnavailableError(RuntimeError):
    """Raised when Redis is unavailable under Fail-Closed policy."""


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    current_count: int
    limit: int
    window_seconds: int


class ToolRateLimiter:
    """Sliding-window rate limiter for Tool Registry invocations.

    - Strictly uses `eaop:ai:m6:rl:tool:{tenant_id}:{tool_id}:{user_id}` Redis keys.
    - Defaults to Fail-Closed when Redis is unavailable or errors.
    """

    def __init__(
        self,
        *,
        redis_client_getter: Any = None,
        fail_closed: bool = True,
        allow_in_memory: bool = False,
    ) -> None:
        self._redis_client_getter = redis_client_getter
        self._fail_closed = fail_closed
        self._allow_in_memory = allow_in_memory
        self._mem_lock = threading.Lock()
        self._mem_windows: dict[str, list[float]] = {}

    @staticmethod
    def build_key(tenant_id: str, tool_id: str, user_id: str) -> str:
        return f"{REDIS_KEY_PREFIX}rl:tool:{tenant_id}:{tool_id}:{user_id}"

    async def check_and_consume(
        self,
        *,
        tenant_id: str,
        tool_id: str,
        user_id: str,
        limit_rpm: int,
        window_seconds: int = 60,
    ) -> RateLimitResult:
        limit = max(1, int(limit_rpm))
        win_sec = max(1, int(window_seconds))
        key = self.build_key(tenant_id, tool_id, user_id)

        client = self._redis_client_getter() if self._redis_client_getter else None
        if client is not None:
            now_ms = int(time.time() * 1000)
            member = f"{now_ms}:{time.monotonic_ns()}"
            try:
                res = await client.eval(_SLIDING_WINDOW_LUA, 1, key, now_ms, win_sec * 1000, limit, member)
                allowed = int(res[0]) == 1
                count = int(res[1])
                return RateLimitResult(allowed=allowed, current_count=count, limit=limit, window_seconds=win_sec)
            except Exception as exc:
                if self._fail_closed:
                    raise RateLimiterUnavailableError(
                        f"Redis rate limiter unavailable (Fail-Closed): {exc.__class__.__name__}"
                    ) from exc
                return RateLimitResult(allowed=True, current_count=0, limit=limit, window_seconds=win_sec)

        if not self._allow_in_memory:
            raise RateLimiterUnavailableError("Redis rate limiter not configured (Fail-Closed)")

        now = time.monotonic()
        cutoff = now - win_sec
        with self._mem_lock:
            bucket = [ts for ts in self._mem_windows.get(key, []) if ts > cutoff]
            if len(bucket) >= limit:
                self._mem_windows[key] = bucket
                return RateLimitResult(allowed=False, current_count=len(bucket), limit=limit, window_seconds=win_sec)
            bucket.append(now)
            self._mem_windows[key] = bucket
            return RateLimitResult(allowed=True, current_count=len(bucket), limit=limit, window_seconds=win_sec)

    def reset_in_memory(self) -> None:
        with self._mem_lock:
            self._mem_windows.clear()
