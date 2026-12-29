"""Distributed run lock, monotonic fencing token, concurrency control, heartbeat & cancel coordinator.

Redis safety guarantees:
- Strict key prefix `eaop:ai:agent:`.
- Every lock/signal has a bounded TTL (NEVER permanent locks!).
- Safe Lua compare-and-delete release matching `owner_token` (NEVER blindly deletes another worker's lock).
- Atomic `INCR` fencing token guarantees expired lease holders cannot commit stale results.
- NEVER calls FLUSHDB or FLUSHALL.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from redis.exceptions import AuthenticationError, NoPermissionError

from app.core.config import get_settings
from app.core.errors import AgentErrorCode, AgentEngineError, ConflictError

_LUA_SAFE_RELEASE = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""

_LUA_SAFE_RENEW = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("expire", KEYS[1], tonumber(ARGV[2]))
else
    return 0
end
"""

_LUA_FENCING_NEXT = """
local cur = tonumber(redis.call("get", KEYS[1]) or "0")
local floor = tonumber(ARGV[1] or "0")
if cur < floor then
    cur = floor
end
local next_val = cur + 1
redis.call("set", KEYS[1], next_val, "EX", tonumber(ARGV[2]))
return next_val
"""

_LUA_SAFE_DECR = """
local cur = tonumber(redis.call("get", KEYS[1]) or "0")
if cur <= 1 then
    redis.call("set", KEYS[1], 0, "EX", tonumber(ARGV[1]))
    return 0
else
    return redis.call("decr", KEYS[1])
end
"""


@dataclass(frozen=True)
class RunLease:
    run_id: str
    lock_key: str
    owner_token: str
    fencing_token: int
    ttl_seconds: int
    concurrency_keys: tuple[str, ...]


class RunCoordinator:
    def __init__(
        self,
        *,
        redis_url: str | None = None,
        key_prefix: str | None = None,
        fail_closed_on_redis_error: bool | None = None,
    ) -> None:
        settings = get_settings()
        self.redis_url = (redis_url if redis_url is not None else settings.REDIS_URL).strip()
        self.key_prefix = key_prefix or settings.REDIS_KEY_PREFIX
        if not self.key_prefix.endswith(":"):
            self.key_prefix += ":"
        self.fail_closed_on_redis_error = (
            bool(fail_closed_on_redis_error)
            if fail_closed_on_redis_error is not None
            else bool(settings.COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR)
        )
        self._redis: Any = None
        self._last_backend: str = "in_memory_fallback"
        self._lock = asyncio.Lock()
        # In-memory fallback for zero-external-dep local testing
        self._mem_locks: dict[str, tuple[str, float]] = {}
        self._mem_fencing: dict[str, int] = defaultdict(int)
        self._mem_conc: dict[str, int] = defaultdict(int)
        self._mem_cancel: dict[str, float] = {}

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
        """Drop stale/broken Redis connection pool safely without closing a newer healthy pool."""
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

    def make_key(self, kind: str, suffix: str) -> str:
        return f"{self.key_prefix}{kind}:{suffix}"

    async def acquire_run_lease(
        self,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        run_id: UUID,
        worker_id: str,
        ttl_seconds: int | None = None,
        max_tenant_concurrency: int | None = None,
        max_agent_concurrency: int | None = None,
        min_fencing_token: int = 0,
    ) -> RunLease:
        settings = get_settings()
        ttl = max(5, int(ttl_seconds or settings.DEFAULT_LEASE_TTL_SECONDS))
        t_cap = max_tenant_concurrency or settings.DEFAULT_MAX_CONCURRENT_RUNS_PER_TENANT
        a_cap = max_agent_concurrency or settings.DEFAULT_MAX_CONCURRENT_RUNS_PER_AGENT
        fence_floor = max(0, int(min_fencing_token or 0))

        owner_token = f"{worker_id}:{uuid4().hex[:12]}"
        lock_key = self.make_key("lock", str(run_id))
        fence_key = self.make_key("fence", str(run_id))
        t_conc_key = self.make_key("conc:tenant", str(tenant_id))
        a_conc_key = self.make_key("conc:agent", f"{tenant_id}:{agent_id}")

        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            lock_acquired = False
            t_incremented = False
            a_incremented = False
            try:
                acquired = await r.set(lock_key, owner_token, nx=True, ex=ttl)
                if not acquired:
                    raise ConflictError(
                        f"Agent run '{run_id}' is already leased by another active worker",
                        code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                    )
                lock_acquired = True
                cur_t = await r.incr(t_conc_key)
                t_incremented = True
                await r.expire(t_conc_key, max(ttl * 3, 300))
                if cur_t > t_cap:
                    await r.eval(_LUA_SAFE_DECR, 1, t_conc_key, "60")
                    await r.eval(_LUA_SAFE_RELEASE, 1, lock_key, owner_token)
                    raise ConflictError(
                        f"Tenant concurrency limit exceeded ({cur_t - 1}/{t_cap})",
                        code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                    )
                cur_a = await r.incr(a_conc_key)
                a_incremented = True
                await r.expire(a_conc_key, max(ttl * 3, 300))
                if cur_a > a_cap:
                    await r.eval(_LUA_SAFE_DECR, 1, a_conc_key, "60")
                    await r.eval(_LUA_SAFE_DECR, 1, t_conc_key, "60")
                    await r.eval(_LUA_SAFE_RELEASE, 1, lock_key, owner_token)
                    raise ConflictError(
                        f"Agent concurrency limit exceeded ({cur_a - 1}/{a_cap})",
                        code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                    )
                if fence_floor > 0:
                    fencing_token = int(
                        await r.eval(_LUA_FENCING_NEXT, 1, fence_key, str(fence_floor), str(86400 * 7))
                    )
                else:
                    fencing_token = int(await r.incr(fence_key))
                    await r.expire(fence_key, 86400 * 7)
                self._last_backend = "redis"
                return RunLease(
                    run_id=str(run_id),
                    lock_key=lock_key,
                    owner_token=owner_token,
                    fencing_token=fencing_token,
                    ttl_seconds=ttl,
                    concurrency_keys=(t_conc_key, a_conc_key),
                )
            except ConflictError:
                raise
            except (AuthenticationError, NoPermissionError) as exc:
                if self.redis_url:
                    await self.reset_connection(expected_client=r)
                    if self.fail_closed_on_redis_error:
                        raise AgentEngineError(
                            "Redis coordinator authentication failed; failing closed to prevent split-brain",
                            code=AgentErrorCode.UPSTREAM_UNAVAILABLE,
                            status_code=503,
                        ) from exc
                break
            except Exception as exc:
                if self.redis_url:
                    await self.reset_connection(expected_client=r)
                    if lock_acquired or t_incremented or a_incremented:
                        try:
                            fresh = self._get_redis()
                            if fresh is not None:
                                if a_incremented:
                                    await fresh.eval(_LUA_SAFE_DECR, 1, a_conc_key, "60")
                                if t_incremented:
                                    await fresh.eval(_LUA_SAFE_DECR, 1, t_conc_key, "60")
                                if lock_acquired:
                                    await fresh.eval(_LUA_SAFE_RELEASE, 1, lock_key, owner_token)
                        except Exception:
                            await self.reset_connection()
                    if attempt == 0:
                        continue
                    if self.fail_closed_on_redis_error:
                        raise AgentEngineError(
                            "Redis coordinator unavailable; failing closed to prevent split-brain",
                            code=AgentErrorCode.UPSTREAM_UNAVAILABLE,
                            status_code=503,
                        ) from exc
                break

        self._last_backend = "memory_fallback"
        async with self._lock:
            now = time.monotonic()
            existing = self._mem_locks.get(lock_key)
            if existing is not None and existing[1] > now:
                raise ConflictError(
                    f"Agent run '{run_id}' is already leased by another active worker",
                    code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                )
            if self._mem_conc[t_conc_key] >= t_cap:
                raise ConflictError(
                    f"Tenant concurrency limit exceeded ({self._mem_conc[t_conc_key]}/{t_cap})",
                    code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                )
            if self._mem_conc[a_conc_key] >= a_cap:
                raise ConflictError(
                    f"Agent concurrency limit exceeded ({self._mem_conc[a_conc_key]}/{a_cap})",
                    code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                )
            self._mem_locks[lock_key] = (owner_token, now + ttl)
            self._mem_conc[t_conc_key] += 1
            self._mem_conc[a_conc_key] += 1
            base_fence = max(self._mem_fencing[fence_key], fence_floor)
            self._mem_fencing[fence_key] = base_fence + 1
            return RunLease(
                run_id=str(run_id),
                lock_key=lock_key,
                owner_token=owner_token,
                fencing_token=self._mem_fencing[fence_key],
                ttl_seconds=ttl,
                concurrency_keys=(t_conc_key, a_conc_key),
            )

    async def heartbeat_lease(self, lease: RunLease) -> bool:
        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            try:
                res = await r.eval(_LUA_SAFE_RENEW, 1, lease.lock_key, lease.owner_token, str(lease.ttl_seconds))
                self._last_backend = "redis"
                return int(res or 0) == 1
            except Exception:
                if self.redis_url:
                    await self.reset_connection()
                    if attempt == 0:
                        continue
                break
        async with self._lock:
            existing = self._mem_locks.get(lease.lock_key)
            if existing is not None and existing[0] == lease.owner_token:
                self._mem_locks[lease.lock_key] = (lease.owner_token, time.monotonic() + lease.ttl_seconds)
                return True
            return False

    async def release_run_lease(self, lease: RunLease) -> bool:
        """Atomically release lock ONLY if owner_token matches, then safely decrement concurrency counters."""
        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            try:
                released = int(await r.eval(_LUA_SAFE_RELEASE, 1, lease.lock_key, lease.owner_token) or 0)
                if released == 1:
                    for ck in lease.concurrency_keys:
                        await r.eval(_LUA_SAFE_DECR, 1, ck, "60")
                self._last_backend = "redis"
                return released == 1
            except Exception:
                if self.redis_url:
                    await self.reset_connection()
                    if attempt == 0:
                        continue
                break
        async with self._lock:
            existing = self._mem_locks.get(lease.lock_key)
            if existing is not None and existing[0] == lease.owner_token:
                del self._mem_locks[lease.lock_key]
                for ck in lease.concurrency_keys:
                    self._mem_conc[ck] = max(0, self._mem_conc[ck] - 1)
                return True
            return False

    async def signal_cancel(self, run_id: UUID | str, *, ttl_seconds: int = 3600) -> None:
        key = self.make_key("cancel", str(run_id))
        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            try:
                await r.set(key, "1", ex=ttl_seconds)
                self._last_backend = "redis"
                return
            except Exception:
                if self.redis_url:
                    await self.reset_connection()
                    if attempt == 0:
                        continue
                break
        async with self._lock:
            self._mem_cancel[key] = time.monotonic() + ttl_seconds

    async def is_cancel_signalled(self, run_id: UUID | str) -> bool:
        key = self.make_key("cancel", str(run_id))
        max_attempts = 2 if self.redis_url else 1
        for attempt in range(max_attempts):
            r = self._get_redis()
            if r is None:
                break
            try:
                res = bool(await r.exists(key))
                self._last_backend = "redis"
                return res
            except Exception:
                if self.redis_url:
                    await self.reset_connection()
                    if attempt == 0:
                        continue
                break
        async with self._lock:
            exp = self._mem_cancel.get(key)
            return exp is not None and exp > time.monotonic()

    def reset_memory_for_tests(self) -> None:
        self._mem_locks.clear()
        self._mem_fencing.clear()
        self._mem_conc.clear()
        self._mem_cancel.clear()


_coordinator_singleton: RunCoordinator | None = None


def get_run_coordinator() -> RunCoordinator:
    global _coordinator_singleton
    if _coordinator_singleton is None:
        _coordinator_singleton = RunCoordinator()
    return _coordinator_singleton


def reset_run_coordinator_for_tests(coordinator: RunCoordinator | None = None) -> None:
    global _coordinator_singleton
    _coordinator_singleton = coordinator
