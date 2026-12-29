"""Redis-backed & offline sliding-window RPM/TPM and atomic concurrency rate limiter.

Redis safety guarantees:
- Strict key prefix `eaop:ai:gateway:` (designed for dedicated Redis ACL user).
- Every key has bounded TTL expiry.
- NEVER calls FLUSHDB or FLUSHALL.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from redis.exceptions import AuthenticationError, NoPermissionError

from app.core.config import get_settings
from app.core.errors import RateLimitExceededError

# Two-phase atomic multi-scope RPM/TPM/Concurrency acquire Lua script (MGW-03).
# KEYS layout: for each scope i (1..scope_count):
#   KEYS[(i-1)*3 + 1] = rpm_key
#   KEYS[(i-1)*3 + 2] = tpm_key
#   KEYS[(i-1)*3 + 3] = conc_key
# ARGV layout:
#   ARGV[1] = now_ms
#   ARGV[2] = window_start_ms
#   ARGV[3] = ttl_ms
#   ARGV[4] = conc_ttl_seconds
#   ARGV[5] = request_id
#   ARGV[6] = estimated_tokens
#   ARGV[7] = scope_count
#   For each scope i (1..scope_count):
#     ARGV[7 + (i-1)*3 + 1] = rpm_limit
#     ARGV[7 + (i-1)*3 + 2] = tpm_limit
#     ARGV[7 + (i-1)*3 + 3] = max_concurrency
_LUA_ATOMIC_ACQUIRE = """
local now_ms = tonumber(ARGV[1])
local window_start_ms = tonumber(ARGV[2])
local ttl_ms = tonumber(ARGV[3])
local conc_ttl_sec = tonumber(ARGV[4])
local request_id = ARGV[5]
local est_tokens = tonumber(ARGV[6])
local scope_count = tonumber(ARGV[7])

-- Phase 1: Validate ALL scopes before mutating any state (zero partial writes on rejection)
for i = 1, scope_count do
    local kbase = (i - 1) * 3
    local abase = 7 + (i - 1) * 3
    local rpm_key = KEYS[kbase + 1]
    local tpm_key = KEYS[kbase + 2]
    local conc_key = KEYS[kbase + 3]
    local rpm_limit = tonumber(ARGV[abase + 1])
    local tpm_limit = tonumber(ARGV[abase + 2])
    local max_conc = tonumber(ARGV[abase + 3])

    redis.call("ZREMRANGEBYSCORE", rpm_key, "-inf", window_start_ms)
    local cur_rpm = tonumber(redis.call("ZCARD", rpm_key) or "0")
    if cur_rpm >= rpm_limit then
        return {"ERR", "RPM", i, cur_rpm, rpm_limit}
    end

    redis.call("ZREMRANGEBYSCORE", tpm_key, "-inf", window_start_ms)
    local members = redis.call("ZRANGE", tpm_key, 0, -1)
    local cur_tpm = 0
    for _, m in ipairs(members) do
        local weight = string.match(m, ":(%d+)$")
        if weight then
            cur_tpm = cur_tpm + tonumber(weight)
        end
    end
    if cur_tpm + est_tokens > tpm_limit then
        return {"ERR", "TPM", i, cur_tpm + est_tokens, tpm_limit}
    end

    local cur_conc = tonumber(redis.call("GET", conc_key) or "0")
    if cur_conc >= max_conc then
        return {"ERR", "CONC", i, cur_conc, max_conc}
    end
end

-- Phase 2: Commit ALL scopes atomically
local tpm_member = request_id .. ":" .. tostring(est_tokens)
for i = 1, scope_count do
    local kbase = (i - 1) * 3
    local rpm_key = KEYS[kbase + 1]
    local tpm_key = KEYS[kbase + 2]
    local conc_key = KEYS[kbase + 3]

    redis.call("INCR", conc_key)
    redis.call("EXPIRE", conc_key, conc_ttl_sec)
    redis.call("ZADD", rpm_key, now_ms, request_id)
    redis.call("PEXPIRE", rpm_key, ttl_ms)
    redis.call("ZADD", tpm_key, now_ms, tpm_member)
    redis.call("PEXPIRE", tpm_key, ttl_ms)
end

return {"OK"}
"""

# Atomic floor-at-zero concurrency release Lua script (MGW-03).
_LUA_ATOMIC_RELEASE = """
local floor_ttl = tonumber(ARGV[1])
for i = 1, #KEYS do
    local cur = tonumber(redis.call("GET", KEYS[i]) or "0")
    if cur <= 1 then
        redis.call("SET", KEYS[i], 0, "EX", floor_ttl)
    else
        redis.call("DECR", KEYS[i])
    end
end
return 1
"""


@dataclass(frozen=True)
class QuotaCheckSpec:
    scope_label: str
    scope_key: str
    rpm_limit: int
    tpm_limit: int
    max_concurrency: int


class GatewayRateLimiter:
    """Sliding-window RPM/TPM + concurrency limiter with Redis ZSET & in-memory test fallback."""

    WINDOW_SECONDS = 60

    def __init__(self, *, redis_url: str | None = None, key_prefix: str | None = None) -> None:
        settings = get_settings()
        self.redis_url = (redis_url if redis_url is not None else settings.REDIS_URL).strip()
        self.key_prefix = key_prefix or settings.REDIS_KEY_PREFIX
        if not self.key_prefix.endswith(":"):
            self.key_prefix += ":"
        self._redis: Any = None
        self._last_backend: str = "in_memory_fallback"
        self._lock = asyncio.Lock()
        # In-memory sliding window fallback: key -> list[(timestamp_ms, member_id, weight)]
        self._mem_windows: dict[str, list[tuple[float, str, int]]] = defaultdict(list)
        self._mem_concurrency: dict[str, int] = defaultdict(int)

    @property
    def last_backend(self) -> str:
        return self._last_backend

    def _get_redis(self) -> Any:
        if not self.redis_url or not self.redis_url.startswith(("redis://", "rediss://")):
            return None
        if self._redis is None:
            import redis.asyncio as aioredis

            self._redis = aioredis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
                socket_keepalive=True,
                health_check_interval=30,
                retry_on_timeout=True,
            )
        return self._redis

    async def reset_connection(self, expected_client: Any = None) -> None:
        """Drop a broken/stale Redis pool safely without closing a newer healthy pool."""
        if expected_client is not None and self._redis is not expected_client:
            return
        client = self._redis
        self._redis = None
        if client is not None:
            try:
                if hasattr(client, "aclose"):
                    await client.aclose()
                elif hasattr(client, "close"):
                    await client.close()
            except Exception:
                try:
                    if hasattr(client, "close"):
                        await client.close()
                except Exception:
                    pass

    async def reset_redis_connection(self, expected_client: Any = None) -> None:
        """Backward-compatible alias for C2R callers."""
        await self.reset_connection(expected_client=expected_client)

    async def probe_health(self, *, timeout_seconds: float = 2.0) -> tuple[str, str | None]:
        """Execute a bounded Redis PING without exposing credentials (C2R readiness contract)."""
        if not self.redis_url or not self.redis_url.startswith(("redis://", "rediss://")):
            return ("in_memory_fallback", None)
        client = self._get_redis()
        if client is None:
            return ("in_memory_fallback", None)
        try:
            pong = await asyncio.wait_for(client.ping(), timeout=timeout_seconds)
            if pong:
                self._last_backend = "redis"
                return ("ok", None)
            await self.reset_connection(expected_client=client)
            return ("error", "unexpected_ping_response")
        except asyncio.TimeoutError:
            await self.reset_connection(expected_client=client)
            return ("error", "timeout")
        except (AuthenticationError, NoPermissionError):
            await self.reset_connection(expected_client=client)
            return ("error", "auth_error")
        except Exception as exc:
            await self.reset_connection(expected_client=client)
            cls_name = type(exc).__name__.lower()
            if "auth" in cls_name or "noperm" in cls_name or "permission" in cls_name:
                return ("error", "auth_error")
            return ("error", "connection_error")

    async def check_health(self, *, timeout_seconds: float = 2.0) -> dict[str, Any]:
        """Probe real Redis connectivity with one transient reconnect retry (C1 contract)."""
        for attempt in range(2):
            status, reason = await self.probe_health(timeout_seconds=timeout_seconds)
            if status == "ok":
                return {"status": "ok", "connected": True}
            if status == "in_memory_fallback":
                return {"status": "in_memory_fallback", "connected": False}
            if reason == "auth_error":
                return {"status": "auth_error", "connected": False}
            if attempt == 0:
                continue
            return {"status": "degraded", "connected": False}
        return {"status": "degraded", "connected": False}

    def make_key(self, kind: str, scope_key: str) -> str:
        return f"{self.key_prefix}{kind}:{scope_key}"

    async def acquire(
        self,
        specs: list[QuotaCheckSpec],
        *,
        request_id: str,
        estimated_tokens: int,
        concurrency_ttl_seconds: int | None = None,
    ) -> list[str]:
        """Atomically check RPM, TPM, and acquire concurrency slots across all scopes (two-phase Lua)."""
        if not specs:
            return []
        est_tokens = max(1, int(estimated_tokens))
        now_ms = time.time() * 1000.0
        window_start_ms = now_ms - (self.WINDOW_SECONDS * 1000.0)
        ttl_ms = (self.WINDOW_SECONDS + 5) * 1000
        conc_ttl_sec = max(180, int(concurrency_ttl_seconds or 180))

        lua_keys: list[str] = []
        lua_args: list[str] = [
            f"{now_ms:.3f}",
            f"{window_start_ms:.3f}",
            str(ttl_ms),
            str(conc_ttl_sec),
            request_id,
            str(est_tokens),
            str(len(specs)),
        ]
        conc_keys: list[str] = []
        for spec in specs:
            rpm_key = self.make_key("rpm", spec.scope_key)
            tpm_key = self.make_key("tpm", spec.scope_key)
            conc_key = self.make_key("conc", spec.scope_key)
            lua_keys.extend((rpm_key, tpm_key, conc_key))
            lua_args.extend((str(spec.rpm_limit), str(spec.tpm_limit), str(spec.max_concurrency)))
            conc_keys.append(conc_key)

        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            try:
                res = await r.eval(_LUA_ATOMIC_ACQUIRE, len(lua_keys), *lua_keys, *lua_args)
                self._last_backend = "redis"
                if isinstance(res, (list, tuple)) and res and str(res[0]) == "OK":
                    return conc_keys
                if isinstance(res, (list, tuple)) and len(res) >= 5 and str(res[0]) == "ERR":
                    kind = str(res[1])
                    idx = max(0, int(res[2]) - 1)
                    cur_val = int(res[3])
                    lim_val = int(res[4])
                    scope_label = specs[idx].scope_label if idx < len(specs) else "unknown"
                    if kind == "RPM":
                        raise RateLimitExceededError(
                            f"RPM limit exceeded for {scope_label} ({cur_val}/{lim_val})",
                            retry_after_seconds=self.WINDOW_SECONDS,
                        )
                    if kind == "TPM":
                        raise RateLimitExceededError(
                            f"TPM limit exceeded for {scope_label} ({cur_val}/{lim_val})",
                            retry_after_seconds=self.WINDOW_SECONDS,
                        )
                    raise RateLimitExceededError(
                        f"Concurrency limit exceeded for {scope_label} ({cur_val}/{lim_val})",
                        retry_after_seconds=5,
                    )
                return conc_keys
            except RateLimitExceededError:
                raise
            except (AuthenticationError, NoPermissionError):
                if self.redis_url:
                    await self.reset_connection(expected_client=r)
                break
            except Exception:
                if self.redis_url:
                    await self.reset_connection(expected_client=r)
                    if attempt == 0:
                        continue
                break

        self._last_backend = "memory_fallback"

        async with self._lock:
            # Phase 1: check ALL scopes before mutating any in-memory counter/window
            for spec in specs:
                rpm_key = self.make_key("rpm", spec.scope_key)
                tpm_key = self.make_key("tpm", spec.scope_key)
                conc_key = self.make_key("conc", spec.scope_key)

                self._mem_windows[rpm_key] = [x for x in self._mem_windows[rpm_key] if x[0] > window_start_ms]
                if len(self._mem_windows[rpm_key]) >= spec.rpm_limit:
                    raise RateLimitExceededError(
                        f"RPM limit exceeded for {spec.scope_label} ({len(self._mem_windows[rpm_key])}/{spec.rpm_limit})",
                        retry_after_seconds=self.WINDOW_SECONDS,
                    )

                self._mem_windows[tpm_key] = [x for x in self._mem_windows[tpm_key] if x[0] > window_start_ms]
                cur_tpm = sum(x[2] for x in self._mem_windows[tpm_key])
                if cur_tpm + est_tokens > spec.tpm_limit:
                    raise RateLimitExceededError(
                        f"TPM limit exceeded for {spec.scope_label} ({cur_tpm + est_tokens}/{spec.tpm_limit})",
                        retry_after_seconds=self.WINDOW_SECONDS,
                    )

                if self._mem_concurrency[conc_key] >= spec.max_concurrency:
                    raise RateLimitExceededError(
                        f"Concurrency limit exceeded for {spec.scope_label} ({self._mem_concurrency[conc_key]}/{spec.max_concurrency})",
                        retry_after_seconds=5,
                    )

            # Phase 2: commit ALL scopes
            for spec in specs:
                rpm_key = self.make_key("rpm", spec.scope_key)
                tpm_key = self.make_key("tpm", spec.scope_key)
                conc_key = self.make_key("conc", spec.scope_key)
                self._mem_concurrency[conc_key] += 1
                self._mem_windows[rpm_key].append((now_ms, request_id, 1))
                self._mem_windows[tpm_key].append((now_ms, request_id, est_tokens))

        return conc_keys

    async def reconcile_actual_tokens(
        self, specs: list[QuotaCheckSpec], *, request_id: str, estimated_tokens: int, actual_tokens: int
    ) -> None:
        """Adjust sliding-window TPM ledger when actual tokens exceed initial estimate."""
        delta = actual_tokens - estimated_tokens
        if delta <= 0:
            return
        now_ms = time.time() * 1000.0
        ttl_ms = (self.WINDOW_SECONDS + 5) * 1000
        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            try:
                pipe = r.pipeline()
                for spec in specs:
                    tpm_key = self.make_key("tpm", spec.scope_key)
                    pipe.zadd(tpm_key, {f"{request_id}:adj:{delta}": now_ms})
                    pipe.pexpire(tpm_key, ttl_ms)
                await pipe.execute()
                self._last_backend = "redis"
                return
            except Exception:
                if self.redis_url:
                    await self.reset_connection()
                    if attempt == 0:
                        continue
                break
        self._last_backend = "memory_fallback"
        async with self._lock:
            for spec in specs:
                tpm_key = self.make_key("tpm", spec.scope_key)
                self._mem_windows[tpm_key].append((now_ms, f"{request_id}:adj", delta))

    async def release(self, concurrency_keys: list[str]) -> None:
        if not concurrency_keys:
            return
        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            try:
                await r.eval(_LUA_ATOMIC_RELEASE, len(concurrency_keys), *concurrency_keys, "60")
                return
            except Exception:
                if self.redis_url:
                    await self.reset_connection(expected_client=r)
                    if attempt == 0:
                        continue
                break
        async with self._lock:
            for key in concurrency_keys:
                self._mem_concurrency[key] = max(0, self._mem_concurrency[key] - 1)

    def reset_memory_for_tests(self) -> None:
        self._mem_windows.clear()
        self._mem_concurrency.clear()


_rate_limiter_singleton: GatewayRateLimiter | None = None


def get_rate_limiter() -> GatewayRateLimiter:
    global _rate_limiter_singleton
    if _rate_limiter_singleton is None:
        _rate_limiter_singleton = GatewayRateLimiter()
    return _rate_limiter_singleton


def reset_rate_limiter_for_tests(limiter: GatewayRateLimiter | None = None) -> None:
    global _rate_limiter_singleton
    _rate_limiter_singleton = limiter
