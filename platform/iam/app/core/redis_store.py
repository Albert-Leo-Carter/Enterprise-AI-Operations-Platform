"""Redis 7 shared security state (JTI/SID revocation, token_version, AuthZ snapshot cache, login rate limit)."""

from __future__ import annotations

from collections import defaultdict, deque
import hashlib
import json
import threading
import time
from typing import Any
from uuid import UUID

import redis as redis_lib

from app.core.config import get_settings
from app.core.exceptions import RateLimitError, ServiceUnavailableError

_PREFIX_JTI = "eaop:iam:revoked:jti:"
_PREFIX_SID = "eaop:iam:revoked:sid:"
_PREFIX_UVER = "eaop:iam:uver:"
_PREFIX_AUTHZ = "eaop:iam:authz:"
_PREFIX_RATELIMIT = "eaop:iam:ratelimit:"

_redis_lock = threading.Lock()
_redis_client: Any = None
_redis_retry_after: float = 0.0

_mem_lock = threading.Lock()
_mem_revoked_jtis: dict[str, int] = {}
_mem_revoked_sids: dict[str, int] = {}
_mem_user_versions: dict[str, int] = {}
_mem_authz_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _get_redis_client():
    global _redis_client, _redis_retry_after
    now = time.monotonic()
    with _redis_lock:
        if now < _redis_retry_after:
            return None
        if _redis_client is not None:
            return _redis_client
        try:
            url = get_settings().REDIS_URL
            if not url or not url.startswith(("redis://", "rediss://")):
                _redis_retry_after = now + 60.0
                return None
            client = redis_lib.Redis.from_url(
                url,
                socket_connect_timeout=0.05,
                socket_timeout=0.1,
                decode_responses=True,
            )
            client.ping()
            _redis_client = client
            return _redis_client
        except Exception:
            _redis_client = None
            _redis_retry_after = now + 60.0
            return None


def _reset_redis_circuit() -> None:
    global _redis_client, _redis_retry_after
    with _redis_lock:
        _redis_client = None
        _redis_retry_after = time.monotonic() + 60.0


def reset_redis_client_for_tests() -> None:
    """Reset cached Redis connection & circuit timer cleanly for tests."""
    global _redis_client, _redis_retry_after
    with _redis_lock:
        if _redis_client is not None:
            try:
                _redis_client.close()
            except Exception:
                pass
        _redis_client = None
        _redis_retry_after = 0.0


def _should_fail_closed_on_redis() -> bool:
    settings = get_settings()
    url = (settings.REDIS_URL or "").strip()
    if not url.startswith(("redis://", "rediss://")):
        return False
    if settings.REDIS_FAIL_CLOSED is not None:
        return bool(settings.REDIS_FAIL_CLOSED)
    return settings.APP_ENV.lower() not in ("development", "testing")


def _raise_if_fail_closed(reason: str) -> None:
    if _should_fail_closed_on_redis():
        raise ServiceUnavailableError(reason, code="REVOCATION_STORE_UNAVAILABLE_503")


def check_redis_health() -> bool:
    url = get_settings().REDIS_URL
    if not url or not url.startswith(("redis://", "rediss://")):
        return False
    try:
        client = redis_lib.Redis.from_url(
            url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
            decode_responses=True,
        )
        return bool(client.ping())
    except Exception:
        return False


def _prune_map(store: dict[str, int], now_ts: int) -> None:
    expired = [k for k, exp in store.items() if exp <= now_ts]
    for k in expired:
        del store[k]


def revoke_jti(jti: str, exp_epoch: int) -> None:
    now_ts = int(time.time())
    ttl = max(int(exp_epoch) - now_ts, 1)
    r = _get_redis_client()
    if r is not None:
        try:
            r.setex(f"{_PREFIX_JTI}{jti}", ttl, "1")
        except Exception:
            _reset_redis_circuit()
    with _mem_lock:
        _prune_map(_mem_revoked_jtis, now_ts)
        _mem_revoked_jtis[jti] = exp_epoch


def is_jti_revoked(jti: str | None) -> bool:
    if not jti:
        return False
    r = _get_redis_client()
    if r is None:
        _raise_if_fail_closed("Token revocation store unavailable (fail-closed)")
    else:
        try:
            if r.exists(f"{_PREFIX_JTI}{jti}"):
                return True
        except Exception:
            _reset_redis_circuit()
            _raise_if_fail_closed("Token revocation store check failed (fail-closed)")
    now_ts = int(time.time())
    with _mem_lock:
        _prune_map(_mem_revoked_jtis, now_ts)
        return jti in _mem_revoked_jtis


def revoke_session_id(sid: str | UUID, ttl_seconds: int = 3600) -> None:
    sid_str = str(sid)
    ttl = max(int(ttl_seconds), 60)
    exp_epoch = int(time.time()) + ttl
    r = _get_redis_client()
    if r is not None:
        try:
            r.setex(f"{_PREFIX_SID}{sid_str}", ttl, "1")
        except Exception:
            _reset_redis_circuit()
    with _mem_lock:
        _prune_map(_mem_revoked_sids, int(time.time()))
        _mem_revoked_sids[sid_str] = exp_epoch


def is_session_revoked(sid: str | UUID | None) -> bool:
    if not sid:
        return False
    sid_str = str(sid)
    r = _get_redis_client()
    if r is None:
        _raise_if_fail_closed("Session revocation store unavailable (fail-closed)")
    else:
        try:
            if r.exists(f"{_PREFIX_SID}{sid_str}"):
                return True
        except Exception:
            _reset_redis_circuit()
            _raise_if_fail_closed("Session revocation store check failed (fail-closed)")
    now_ts = int(time.time())
    with _mem_lock:
        _prune_map(_mem_revoked_sids, now_ts)
        return sid_str in _mem_revoked_sids


def publish_user_token_version(user_id: str | UUID, token_version: int) -> None:
    uid = str(user_id)
    r = _get_redis_client()
    if r is not None:
        try:
            r.set(f"{_PREFIX_UVER}{uid}", str(int(token_version)))
        except Exception:
            _reset_redis_circuit()
    with _mem_lock:
        _mem_user_versions[uid] = int(token_version)


def get_cached_user_token_version(user_id: str | UUID) -> int | None:
    uid = str(user_id)
    r = _get_redis_client()
    if r is None:
        _raise_if_fail_closed("Token version store unavailable (fail-closed)")
    else:
        try:
            raw = r.get(f"{_PREFIX_UVER}{uid}")
            if raw is not None:
                return int(raw)
        except Exception:
            _reset_redis_circuit()
            _raise_if_fail_closed("Token version store check failed (fail-closed)")
    with _mem_lock:
        return _mem_user_versions.get(uid)


def _authz_cache_key(tenant_id: str | UUID, user_id: str | UUID, app_code: str) -> str:
    return f"{_PREFIX_AUTHZ}{tenant_id}:{user_id}:{app_code.lower()}"


def set_authz_snapshot(
    tenant_id: str | UUID,
    user_id: str | UUID,
    app_code: str,
    snapshot: dict[str, Any],
    *,
    ttl_seconds: int | None = None,
) -> None:
    ttl = max(int(ttl_seconds or get_settings().AUTHZ_CACHE_TTL_SECONDS), 5)
    key = _authz_cache_key(tenant_id, user_id, app_code)
    r = _get_redis_client()
    if r is not None:
        try:
            r.setex(key, ttl, json.dumps(snapshot, ensure_ascii=False))
        except Exception:
            _reset_redis_circuit()
    with _mem_lock:
        _mem_authz_cache[key] = (time.monotonic() + ttl, snapshot)


def get_authz_snapshot(
    tenant_id: str | UUID,
    user_id: str | UUID,
    app_code: str,
) -> dict[str, Any] | None:
    key = _authz_cache_key(tenant_id, user_id, app_code)
    r = _get_redis_client()
    if r is not None:
        try:
            raw = r.get(key)
            if raw:
                return json.loads(raw)
        except Exception:
            _reset_redis_circuit()
    now = time.monotonic()
    with _mem_lock:
        entry = _mem_authz_cache.get(key)
        if entry is not None and entry[0] > now:
            return entry[1]
        _mem_authz_cache.pop(key, None)
    return None


def invalidate_tenant_authz_cache(tenant_id: str | UUID, user_id: str | UUID | None = None) -> None:
    prefix = f"{_PREFIX_AUTHZ}{tenant_id}:" + (f"{user_id}:" if user_id is not None else "")
    r = _get_redis_client()
    if r is not None:
        try:
            keys = list(r.scan_iter(match=f"{prefix}*"))
            if keys:
                r.delete(*keys)
        except Exception:
            _reset_redis_circuit()
    with _mem_lock:
        to_del = [k for k in _mem_authz_cache if k.startswith(prefix)]
        for k in to_del:
            del _mem_authz_cache[k]


class LoginRateLimiter:
    """Sliding-window rate limiter shared via Redis 7 with thread-safe in-memory fallback."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _redis_key(self, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return f"{_PREFIX_RATELIMIT}{digest}"

    def _prune(self, dq: deque[float], cutoff: float) -> None:
        while dq and dq[0] < cutoff:
            dq.popleft()

    def check_allowed(self, key: str, *, max_attempts: int | None = None, window_seconds: int | None = None) -> None:
        settings = get_settings()
        limit = max_attempts or settings.LOGIN_MAX_ATTEMPTS
        window = window_seconds or settings.LOGIN_WINDOW_SECONDS
        r = _get_redis_client()
        if r is not None:
            try:
                raw = r.get(self._redis_key(key))
                if raw is not None and int(raw) >= limit:
                    raise RateLimitError("Too many failed login attempts; please try again later")
                return
            except RateLimitError:
                raise
            except Exception:
                _reset_redis_circuit()

        now = time.monotonic()
        cutoff = now - window
        with self._lock:
            dq = self._failures[key]
            self._prune(dq, cutoff)
            if len(dq) >= limit:
                raise RateLimitError("Too many failed login attempts; please try again later")

    def record_failure(self, key: str, *, window_seconds: int | None = None) -> int:
        window = window_seconds or get_settings().LOGIN_WINDOW_SECONDS
        r = _get_redis_client()
        if r is not None:
            try:
                rk = self._redis_key(key)
                pipe = r.pipeline()
                pipe.incr(rk)
                pipe.expire(rk, window)
                res = pipe.execute()
                return int(res[0])
            except Exception:
                _reset_redis_circuit()

        now = time.monotonic()
        cutoff = now - window
        with self._lock:
            dq = self._failures[key]
            self._prune(dq, cutoff)
            dq.append(now)
            return len(dq)

    def reset(self, key: str) -> None:
        r = _get_redis_client()
        if r is not None:
            try:
                r.delete(self._redis_key(key))
            except Exception:
                _reset_redis_circuit()
        with self._lock:
            self._failures.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._failures.clear()
        r = _get_redis_client()
        if r is not None:
            try:
                keys = list(r.scan_iter(match=f"{_PREFIX_RATELIMIT}*"))
                if keys:
                    r.delete(*keys)
            except Exception:
                _reset_redis_circuit()


login_rate_limiter = LoginRateLimiter()


def clear_all_security_state() -> None:
    """Clear in-memory & Redis IAM keys strictly for automated tests."""
    with _mem_lock:
        _mem_revoked_jtis.clear()
        _mem_revoked_sids.clear()
        _mem_user_versions.clear()
        _mem_authz_cache.clear()
    login_rate_limiter.clear_all()
    r = _get_redis_client()
    if r is not None:
        try:
            for pfx in (_PREFIX_JTI, _PREFIX_SID, _PREFIX_UVER, _PREFIX_AUTHZ):
                keys = list(r.scan_iter(match=f"{pfx}*"))
                if keys:
                    r.delete(*keys)
        except Exception:
            _reset_redis_circuit()
