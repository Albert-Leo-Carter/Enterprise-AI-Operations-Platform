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

from app.core.config import get_settings
from app.core.errors import AgentErrorCode, ConflictError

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


@dataclass(frozen=True)
class RunLease:
    run_id: str
    lock_key: str
    owner_token: str
    fencing_token: int
    ttl_seconds: int
    concurrency_keys: tuple[str, ...]


class RunCoordinator:
    def __init__(self, *, redis_url: str | None = None, key_prefix: str | None = None) -> None:
        settings = get_settings()
        self.redis_url = (redis_url if redis_url is not None else settings.REDIS_URL).strip()
        self.key_prefix = key_prefix or settings.REDIS_KEY_PREFIX
        if not self.key_prefix.endswith(":"):
            self.key_prefix += ":"
        self._redis: Any = None
        self._lock = asyncio.Lock()
        # In-memory fallback for zero-external-dep local testing
        self._mem_locks: dict[str, tuple[str, float]] = {}
        self._mem_fencing: dict[str, int] = defaultdict(int)
        self._mem_conc: dict[str, int] = defaultdict(int)
        self._mem_cancel: dict[str, float] = {}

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

    async def reset_redis_connection(self) -> None:
        client = self._redis
        self._redis = None
        if client is not None:
            try:
                await client.aclose()
            except Exception:
                try:
                    await client.close()
                except Exception:
                    pass

    async def check_health(self, *, timeout_seconds: float = 2.0) -> tuple[str, str | None]:
        """Execute a real bounded Redis PING without ever exposing credentials."""
        if not self.redis_url or not self.redis_url.startswith(("redis://", "rediss://")):
            return ("in_memory_fallback", None)
        client = self._get_redis()
        if client is None:
            return ("in_memory_fallback", None)
        try:
            pong = await asyncio.wait_for(client.ping(), timeout=timeout_seconds)
            if pong:
                return ("ok", None)
            await self.reset_redis_connection()
            return ("error", "unexpected_ping_response")
        except asyncio.TimeoutError:
            await self.reset_redis_connection()
            return ("error", "timeout")
        except Exception as exc:
            await self.reset_redis_connection()
            cls_name = type(exc).__name__.lower()
            if "auth" in cls_name or "noperm" in cls_name or "permission" in cls_name:
                return ("error", "auth_error")
            return ("error", "connection_error")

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
    ) -> RunLease:
        settings = get_settings()
        ttl = max(5, int(ttl_seconds or settings.DEFAULT_LEASE_TTL_SECONDS))
        t_cap = max_tenant_concurrency or settings.DEFAULT_MAX_CONCURRENT_RUNS_PER_TENANT
        a_cap = max_agent_concurrency or settings.DEFAULT_MAX_CONCURRENT_RUNS_PER_AGENT

        owner_token = f"{worker_id}:{uuid4().hex[:12]}"
        lock_key = self.make_key("lock", str(run_id))
        fence_key = self.make_key("fence", str(run_id))
        t_conc_key = self.make_key("conc:tenant", str(tenant_id))
        a_conc_key = self.make_key("conc:agent", f"{tenant_id}:{agent_id}")

        r = self._get_redis()
        if r is not None:
            try:
                acquired = await r.set(lock_key, owner_token, nx=True, ex=ttl)
                if not acquired:
                    raise ConflictError(
                        f"Agent run '{run_id}' is already leased by another active worker",
                        code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                    )
                cur_t = await r.incr(t_conc_key)
                await r.expire(t_conc_key, max(ttl * 3, 300))
                if cur_t > t_cap:
                    await r.decr(t_conc_key)
                    await r.eval(_LUA_SAFE_RELEASE, 1, lock_key, owner_token)
                    raise ConflictError(
                        f"Tenant concurrency limit exceeded ({cur_t - 1}/{t_cap})",
                        code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                    )
                cur_a = await r.incr(a_conc_key)
                await r.expire(a_conc_key, max(ttl * 3, 300))
                if cur_a > a_cap:
                    await r.decr(a_conc_key)
                    await r.decr(t_conc_key)
                    await r.eval(_LUA_SAFE_RELEASE, 1, lock_key, owner_token)
                    raise ConflictError(
                        f"Agent concurrency limit exceeded ({cur_a - 1}/{a_cap})",
                        code=AgentErrorCode.CONCURRENCY_LIMIT_EXCEEDED,
                    )
                fencing_token = int(await r.incr(fence_key))
                await r.expire(fence_key, 86400 * 7)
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
            except Exception:
                # Fall through gracefully to local coordinator if Redis drops during dev
                pass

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
            self._mem_fencing[fence_key] += 1
            return RunLease(
                run_id=str(run_id),
                lock_key=lock_key,
                owner_token=owner_token,
                fencing_token=self._mem_fencing[fence_key],
                ttl_seconds=ttl,
                concurrency_keys=(t_conc_key, a_conc_key),
            )

    async def heartbeat_lease(self, lease: RunLease) -> bool:
        r = self._get_redis()
        if r is not None:
            try:
                res = await r.eval(_LUA_SAFE_RENEW, 1, lease.lock_key, lease.owner_token, str(lease.ttl_seconds))
                return int(res or 0) == 1
            except Exception:
                pass
        async with self._lock:
            existing = self._mem_locks.get(lease.lock_key)
            if existing is not None and existing[0] == lease.owner_token:
                self._mem_locks[lease.lock_key] = (lease.owner_token, time.monotonic() + lease.ttl_seconds)
                return True
            return False

    async def release_run_lease(self, lease: RunLease) -> None:
        r = self._get_redis()
        if r is not None:
            try:
                await r.eval(_LUA_SAFE_RELEASE, 1, lease.lock_key, lease.owner_token)
                for ck in lease.concurrency_keys:
                    val = await r.decr(ck)
                    if val < 0:
                        await r.set(ck, 0, ex=60)
                return
            except Exception:
                pass
        async with self._lock:
            existing = self._mem_locks.get(lease.lock_key)
            if existing is not None and existing[0] == lease.owner_token:
                del self._mem_locks[lease.lock_key]
            for ck in lease.concurrency_keys:
                self._mem_conc[ck] = max(0, self._mem_conc[ck] - 1)

    async def signal_cancel(self, run_id: UUID | str, *, ttl_seconds: int = 3600) -> None:
        key = self.make_key("cancel", str(run_id))
        r = self._get_redis()
        if r is not None:
            try:
                await r.set(key, "1", ex=ttl_seconds)
                return
            except Exception:
                pass
        async with self._lock:
            self._mem_cancel[key] = time.monotonic() + ttl_seconds

    async def is_cancel_signalled(self, run_id: UUID | str) -> bool:
        key = self.make_key("cancel", str(run_id))
        r = self._get_redis()
        if r is not None:
            try:
                return bool(await r.exists(key))
            except Exception:
                pass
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
