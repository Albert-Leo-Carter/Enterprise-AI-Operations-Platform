"""Redis 7 Fail-Closed distributed lease & sync idempotency coordinator (`eaop:data:` prefix).

Safety guarantees:
- Dedicated prefix `eaop:data:` enforced on every key.
- Bounded TTLs on every lock.
- Lua compare-and-delete safe release matching `owner_token`.
- Fail-Closed by default on Redis errors when `REDIS_URL` is configured.
- NEVER calls FLUSHDB or FLUSHALL.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time
from typing import Any
from uuid import UUID, uuid4

from redis.exceptions import AuthenticationError, NoPermissionError

from app.core.config import get_settings
from app.core.errors import ConflictError, ServiceUnavailableError

_LUA_SAFE_RELEASE = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


@dataclass(frozen=True)
class SyncLease:
    lock_key: str
    owner_token: str
    ttl_seconds: int


class DataRedisCoordinator:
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
        if not self.key_prefix.startswith("eaop:data:"):
            raise ValueError(f"Data platform Redis key prefix must start with 'eaop:data:', got '{self.key_prefix}'")
        self.fail_closed_on_redis_error = (
            bool(fail_closed_on_redis_error)
            if fail_closed_on_redis_error is not None
            else bool(settings.COORDINATOR_FAIL_CLOSED_ON_REDIS_ERROR)
        )
        self._redis: Any = None
        self._last_backend: str = "in_memory_fallback"
        self._lock = asyncio.Lock()
        self._mem_locks: dict[str, tuple[str, float]] = {}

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

    async def reset_connection(self) -> None:
        if self._redis is not None:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None

    def _key(self, *parts: str) -> str:
        return f"{self.key_prefix}{':'.join(parts)}"

    def _handle_redis_error(self, op_name: str, exc: Exception) -> None:
        if isinstance(exc, (AuthenticationError, NoPermissionError)):
            raise ServiceUnavailableError(f"Redis ACL/authentication rejected during {op_name}") from exc
        if self.fail_closed_on_redis_error:
            raise ServiceUnavailableError(f"Redis coordinator unavailable during {op_name} (fail-closed)") from exc

    async def acquire_sync_lease(
        self,
        *,
        tenant_id: UUID,
        connector_id: UUID,
        ttl_seconds: int = 60,
    ) -> SyncLease:
        lock_key = self._key("sync", "lease", str(tenant_id), str(connector_id))
        owner_token = f"data-{uuid4().hex}"
        ttl = max(5, int(ttl_seconds))
        r = self._get_redis()
        if r is not None:
            try:
                acquired = await r.set(lock_key, owner_token, nx=True, ex=ttl)
                self._last_backend = "redis"
                if not acquired:
                    raise ConflictError(f"Sync job already running for connector {connector_id}")
                return SyncLease(lock_key=lock_key, owner_token=owner_token, ttl_seconds=ttl)
            except ConflictError:
                raise
            except Exception as exc:
                self._handle_redis_error("acquire_sync_lease", exc)

        # In-memory fallback (only when REDIS_URL is unconfigured or fail_closed=False)
        async with self._lock:
            now = time.monotonic()
            existing = self._mem_locks.get(lock_key)
            if existing is not None and existing[1] > now:
                raise ConflictError(f"Sync job already running for connector {connector_id}")
            self._mem_locks[lock_key] = (owner_token, now + ttl)
            self._last_backend = "in_memory_fallback"
            return SyncLease(lock_key=lock_key, owner_token=owner_token, ttl_seconds=ttl)

    async def release_sync_lease(self, lease: SyncLease) -> bool:
        r = self._get_redis()
        if r is not None:
            try:
                res = await r.eval(_LUA_SAFE_RELEASE, 1, lease.lock_key, lease.owner_token)
                self._last_backend = "redis"
                return bool(res)
            except Exception as exc:
                self._handle_redis_error("release_sync_lease", exc)

        async with self._lock:
            existing = self._mem_locks.get(lease.lock_key)
            if existing is not None and existing[0] == lease.owner_token:
                del self._mem_locks[lease.lock_key]
                return True
            return False

    async def probe_health(self, *, timeout_seconds: float = 2.0) -> tuple[str, str | None]:
        r = self._get_redis()
        if r is None:
            return "in_memory_fallback", None
        try:
            pong = await asyncio.wait_for(r.ping(), timeout=timeout_seconds)
            if pong:
                return "ok", None
            return "error", "ping_false"
        except asyncio.TimeoutError:
            return "error", "timeout"
        except (AuthenticationError, NoPermissionError):
            return "error", "auth_error"
        except Exception:
            return "error", "connection_error"


_coordinator_singleton: DataRedisCoordinator | None = None


def get_data_coordinator() -> DataRedisCoordinator:
    global _coordinator_singleton
    if _coordinator_singleton is None:
        _coordinator_singleton = DataRedisCoordinator()
    return _coordinator_singleton


def set_data_coordinator_for_tests(coord: DataRedisCoordinator | None) -> None:
    global _coordinator_singleton
    _coordinator_singleton = coord
