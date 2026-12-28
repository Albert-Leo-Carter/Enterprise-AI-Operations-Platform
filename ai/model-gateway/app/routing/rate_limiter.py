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
    ) -> list[str]:
        """Atomically check RPM, TPM, and acquire concurrency slots across all scopes."""
        acquired_conc_keys: list[str] = []
        now_ms = time.time() * 1000.0
        window_start_ms = now_ms - (self.WINDOW_SECONDS * 1000.0)
        ttl_ms = (self.WINDOW_SECONDS + 5) * 1000

        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            acquired_conc_keys.clear()
            try:
                for spec in specs:
                    rpm_key = self.make_key("rpm", spec.scope_key)
                    tpm_key = self.make_key("tpm", spec.scope_key)
                    conc_key = self.make_key("conc", spec.scope_key)

                    # 1. Sliding-window RPM check
                    pipe = r.pipeline()
                    pipe.zremrangebyscore(rpm_key, "-inf", window_start_ms)
                    pipe.zcard(rpm_key)
                    _, current_rpm = await pipe.execute()
                    if current_rpm >= spec.rpm_limit:
                        await self.release(acquired_conc_keys)
                        raise RateLimitExceededError(
                            f"RPM limit exceeded for {spec.scope_label} ({current_rpm}/{spec.rpm_limit})",
                            retry_after_seconds=self.WINDOW_SECONDS,
                        )

                    # 2. Sliding-window TPM check
                    await r.zremrangebyscore(tpm_key, "-inf", window_start_ms)
                    existing_members = await r.zrange(tpm_key, 0, -1)
                    current_tpm = sum(int(m.rsplit(":", 1)[-1]) for m in existing_members if ":" in m)
                    if current_tpm + estimated_tokens > spec.tpm_limit:
                        await self.release(acquired_conc_keys)
                        raise RateLimitExceededError(
                            f"TPM limit exceeded for {spec.scope_label} ({current_tpm + estimated_tokens}/{spec.tpm_limit})",
                            retry_after_seconds=self.WINDOW_SECONDS,
                        )

                    # 3. Atomic concurrency slot check
                    cur_conc = await r.incr(conc_key)
                    await r.expire(conc_key, 180)
                    if cur_conc > spec.max_concurrency:
                        await r.decr(conc_key)
                        await self.release(acquired_conc_keys)
                        raise RateLimitExceededError(
                            f"Concurrency limit exceeded for {spec.scope_label} ({cur_conc - 1}/{spec.max_concurrency})",
                            retry_after_seconds=5,
                        )
                    acquired_conc_keys.append(conc_key)

                    # Commit RPM + estimated TPM entries with bounded expiry
                    commit_pipe = r.pipeline()
                    commit_pipe.zadd(rpm_key, {request_id: now_ms})
                    commit_pipe.pexpire(rpm_key, ttl_ms)
                    commit_pipe.zadd(tpm_key, {f"{request_id}:{max(1, estimated_tokens)}": now_ms})
                    commit_pipe.pexpire(tpm_key, ttl_ms)
                    await commit_pipe.execute()
                self._last_backend = "redis"
                return acquired_conc_keys
            except RateLimitExceededError:
                raise
            except (AuthenticationError, NoPermissionError):
                acquired_conc_keys.clear()
                if self.redis_url:
                    await self.reset_connection()
                break
            except Exception:
                # Clear broken pool and retry once so post-restart / transient drops recover immediately
                had_partial = list(acquired_conc_keys)
                acquired_conc_keys.clear()
                if self.redis_url:
                    await self.reset_connection()
                    if had_partial:
                        # Best-effort release on fresh connection if failure happened mid-multi-scope acquire
                        try:
                            fresh = self._get_redis()
                            if fresh is not None:
                                for ck in had_partial:
                                    val = await fresh.decr(ck)
                                    if val < 0:
                                        await fresh.set(ck, 0, ex=60)
                        except Exception:
                            await self.reset_connection()
                    if attempt == 0:
                        continue
                break

        self._last_backend = "memory_fallback"

        async with self._lock:
            for spec in specs:
                rpm_key = self.make_key("rpm", spec.scope_key)
                tpm_key = self.make_key("tpm", spec.scope_key)
                conc_key = self.make_key("conc", spec.scope_key)

                self._mem_windows[rpm_key] = [x for x in self._mem_windows[rpm_key] if x[0] > window_start_ms]
                if len(self._mem_windows[rpm_key]) >= spec.rpm_limit:
                    for ck in acquired_conc_keys:
                        self._mem_concurrency[ck] = max(0, self._mem_concurrency[ck] - 1)
                    raise RateLimitExceededError(
                        f"RPM limit exceeded for {spec.scope_label} ({len(self._mem_windows[rpm_key])}/{spec.rpm_limit})",
                        retry_after_seconds=self.WINDOW_SECONDS,
                    )

                self._mem_windows[tpm_key] = [x for x in self._mem_windows[tpm_key] if x[0] > window_start_ms]
                cur_tpm = sum(x[2] for x in self._mem_windows[tpm_key])
                if cur_tpm + estimated_tokens > spec.tpm_limit:
                    for ck in acquired_conc_keys:
                        self._mem_concurrency[ck] = max(0, self._mem_concurrency[ck] - 1)
                    raise RateLimitExceededError(
                        f"TPM limit exceeded for {spec.scope_label} ({cur_tpm + estimated_tokens}/{spec.tpm_limit})",
                        retry_after_seconds=self.WINDOW_SECONDS,
                    )

                if self._mem_concurrency[conc_key] >= spec.max_concurrency:
                    for ck in acquired_conc_keys:
                        self._mem_concurrency[ck] = max(0, self._mem_concurrency[ck] - 1)
                    raise RateLimitExceededError(
                        f"Concurrency limit exceeded for {spec.scope_label} ({self._mem_concurrency[conc_key]}/{spec.max_concurrency})",
                        retry_after_seconds=5,
                    )
                self._mem_concurrency[conc_key] += 1
                acquired_conc_keys.append(conc_key)

            for spec in specs:
                rpm_key = self.make_key("rpm", spec.scope_key)
                tpm_key = self.make_key("tpm", spec.scope_key)
                self._mem_windows[rpm_key].append((now_ms, request_id, 1))
                self._mem_windows[tpm_key].append((now_ms, request_id, max(1, estimated_tokens)))

        return acquired_conc_keys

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
                for key in concurrency_keys:
                    val = await r.decr(key)
                    if val < 0:
                        await r.set(key, 0, ex=60)
                return
            except Exception:
                if self.redis_url:
                    await self.reset_connection()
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
