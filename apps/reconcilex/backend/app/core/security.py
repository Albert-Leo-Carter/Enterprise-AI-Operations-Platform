"""Security, JWT, Argon2id password hashing, RBAC, Risk Policy and SoD enforcement."""

from __future__ import annotations

from collections import defaultdict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import threading
import time
from typing import Any
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
import redis as redis_lib

from app.core.config import get_settings
from app.core.decimal_utils import parse_money
from app.core.exceptions import ForbiddenError, ReconcileXError, SodViolationError, UnauthorizedError

_ph = PasswordHasher()

# Canonical RBAC role-permission matrix (PRD Section 2.2)
ROLE_PERMISSIONS: dict[str, list[str]] = {
    "TENANT_ADMIN": [
        "datasource:read",
        "datasource:manage",
        "import:read",
        "import:execute",
        "rule:manage",
        "recon_job:run",
        "exception:read",
        "exception:ai_analyze",
        "audit_log:read",
        "tenant:manage_users",
    ],
    "RECON_OPERATOR": [
        "datasource:read",
        "import:read",
        "import:execute",
        "recon_job:run",
        "exception:read",
        "exception:ai_analyze",
        "resolution:propose",
    ],
    "FINANCE_APPROVER": [
        "datasource:read",
        "import:read",
        "rule:manage",
        "recon_job:run",
        "exception:read",
        "exception:ai_analyze",
        "resolution:propose",
        "approval:approve_l1",
        "audit_log:read",
    ],
    "SENIOR_APPROVER": [
        "datasource:read",
        "import:read",
        "exception:read",
        "exception:ai_analyze",
        "approval:approve_l1",
        "approval:approve_l2",
        "audit_log:read",
    ],
    "OPS_VIEWER": [
        "exception:read",
        "resolution:comment",
    ],
    "AUDITOR": [
        "datasource:read",
        "import:read",
        "exception:read",
        "audit_log:read",
    ],
    # AI Agent virtual identity: strictly read-only evidence & draft suggestions
    "SYSTEM_AI_AGENT": [
        "exception:read_single",
        "ai_draft:write",
    ],
}

HIGH_RISK_ACTION_TYPES = frozenset({"TRIGGER_ERP_SYNC", "FORCE_WRITE_OFF_UNILATERAL"})


def hash_password(plain_password: str) -> str:
    return _ph.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False


_DUMMY_PASSWORD_HASH = hash_password("reconcilex-dummy-constant-time-check")


def verify_dummy_password(plain_password: str) -> None:
    """Perform a constant-time dummy password verification to mitigate user enumeration."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)


# Multi-worker shared Redis security state (JWT revocation & rate limiter) with circuit-breaker in-memory fallback
_revoked_lock = threading.Lock()
_revoked_jtis: dict[str, int] = {}
_redis_lock = threading.Lock()
_redis_client: Any = None
_redis_retry_after: float = 0.0
_REVOKED_KEY_PREFIX = "rx:revoked:"
_RATELIMIT_KEY_PREFIX = "rx:ratelimit:"
_DIST_LOCK_PREFIX = "rx:lock:"
_RELEASE_LOCK_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else
    return 0
end
"""
_local_locks_guard = threading.Lock()
_local_locks: dict[str, tuple[str, float]] = {}


def _get_redis_client():
    """Return a healthy Redis client if reachable, or None when offline (test/dev SQLite mode)."""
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


def check_redis_health() -> bool:
    """Directly verify Redis connectivity for readiness probes without stale cache."""
    settings = get_settings()
    url = settings.REDIS_URL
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


@contextmanager
def acquire_distributed_lock(lock_key: str, *, ttl_seconds: int = 120):
    """Non-blocking distributed lock backed by Redis SET NX EX (with thread-safe local fallback).

    Yields True if lock acquired, False if already held by another worker.
    """
    token = str(uuid4())
    full_key = f"{_DIST_LOCK_PREFIX}{lock_key}"
    r = _get_redis_client()
    if r is not None:
        acquired = False
        try:
            acquired = bool(r.set(full_key, token, nx=True, ex=max(int(ttl_seconds), 5)))
        except Exception:
            _reset_redis_circuit()
            r = None
        if r is not None:
            try:
                yield acquired
            finally:
                if acquired:
                    try:
                        r.eval(_RELEASE_LOCK_LUA, 1, full_key, token)
                    except Exception:
                        _reset_redis_circuit()
            return

    # Local in-process fallback (dev/SQLite or offline Redis)
    now = time.monotonic()
    acquired = False
    with _local_locks_guard:
        existing = _local_locks.get(full_key)
        if existing is None or existing[1] <= now:
            _local_locks[full_key] = (token, now + max(int(ttl_seconds), 5))
            acquired = True
    try:
        yield acquired
    finally:
        if acquired:
            with _local_locks_guard:
                current = _local_locks.get(full_key)
                if current is not None and current[0] == token:
                    _local_locks.pop(full_key, None)


def _prune_revoked_locked(now_ts: int) -> None:
    expired = [jti for jti, exp in _revoked_jtis.items() if exp <= now_ts]
    for jti in expired:
        del _revoked_jtis[jti]


def revoke_token_jti(jti: str, exp: int) -> None:
    now_ts = int(time.time())
    ttl = max(int(exp) - now_ts, 1)
    r = _get_redis_client()
    if r is not None:
        try:
            r.setex(f"{_REVOKED_KEY_PREFIX}{jti}", ttl, "1")
        except Exception:
            _reset_redis_circuit()
    with _revoked_lock:
        _prune_revoked_locked(now_ts)
        _revoked_jtis[jti] = exp


def is_token_revoked(jti: str | None) -> bool:
    if not jti:
        return False
    r = _get_redis_client()
    if r is not None:
        try:
            if r.exists(f"{_REVOKED_KEY_PREFIX}{jti}"):
                return True
        except Exception:
            _reset_redis_circuit()
    now_ts = int(time.time())
    with _revoked_lock:
        _prune_revoked_locked(now_ts)
        return jti in _revoked_jtis


def clear_revoked_tokens() -> None:
    with _revoked_lock:
        _revoked_jtis.clear()
    r = _get_redis_client()
    if r is not None:
        try:
            keys = list(r.scan_iter(match=f"{_REVOKED_KEY_PREFIX}*"))
            if keys:
                r.delete(*keys)
        except Exception:
            _reset_redis_circuit()


class LoginRateLimiter:
    """Sliding-window login failure rate limiter shared across workers via Redis when available."""

    def __init__(self, *, max_attempts: int = 5, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _redis_key(self, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return f"{_RATELIMIT_KEY_PREFIX}{digest}"

    def _prune(self, dq: deque[float], cutoff: float) -> None:
        while dq and dq[0] < cutoff:
            dq.popleft()

    def check_allowed(self, key: str) -> None:
        r = _get_redis_client()
        if r is not None:
            try:
                count_raw = r.get(self._redis_key(key))
                if count_raw is not None and int(count_raw) >= self.max_attempts:
                    raise ReconcileXError(
                        "RATE_LIMIT_429",
                        "Too many failed login attempts; please try again later",
                        status_code=429,
                    )
                return
            except ReconcileXError:
                raise
            except Exception:
                _reset_redis_circuit()

        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            dq = self._failures[key]
            self._prune(dq, cutoff)
            if len(dq) >= self.max_attempts:
                raise ReconcileXError(
                    "RATE_LIMIT_429",
                    "Too many failed login attempts; please try again later",
                    status_code=429,
                )

    def record_failure(self, key: str) -> None:
        r = _get_redis_client()
        if r is not None:
            try:
                rk = self._redis_key(key)
                pipe = r.pipeline()
                pipe.incr(rk)
                pipe.expire(rk, self.window_seconds)
                pipe.execute()
                return
            except Exception:
                _reset_redis_circuit()

        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            dq = self._failures[key]
            self._prune(dq, cutoff)
            dq.append(now)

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
                keys = list(r.scan_iter(match=f"{_RATELIMIT_KEY_PREFIX}*"))
                if keys:
                    r.delete(*keys)
            except Exception:
                _reset_redis_circuit()


login_rate_limiter = LoginRateLimiter(max_attempts=5, window_seconds=300)


def create_access_token(
    *,
    user_id: UUID,
    tenant_id: UUID,
    email: str,
    roles: list[str],
    permissions: list[str],
) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "email": email,
        "roles": roles,
        "permissions": sorted(set(permissions)),
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid or expired access token") from exc

    if not payload.get("sub") or not payload.get("tenant_id"):
        raise UnauthorizedError("Malformed token claims")
    return payload


@dataclass(frozen=True)
class ApprovalRequirement:
    risk_level: str  # LOW | MEDIUM | HIGH
    required_approval_levels: int  # 1 or 2
    requires_voucher: bool


def evaluate_approval_requirements(
    *,
    action_type: str,
    abs_diff_amount: Decimal,
    tenant_policy: dict[str, Any] | None = None,
) -> ApprovalRequirement:
    """Deterministic approval risk classifier (never decided by LLM).

    Default confirmed policy:
    - Low risk (L1 single approval): <= 10,000.0000
    - Medium risk (L1 + mandatory voucher): 10,000.0001 ~ 50,000.0000
    - High risk (L1 + L2 dual approval): > 50,000.0000 or high-risk action types
    """
    settings = get_settings()
    policy = tenant_policy or {}
    low_limit = parse_money(policy.get("low_risk_threshold", settings.DEFAULT_LOW_RISK_THRESHOLD))
    high_limit = parse_money(policy.get("high_risk_threshold", settings.DEFAULT_HIGH_RISK_THRESHOLD))
    amount = abs(parse_money(abs_diff_amount))

    if action_type in HIGH_RISK_ACTION_TYPES or amount > high_limit:
        return ApprovalRequirement(risk_level="HIGH", required_approval_levels=2, requires_voucher=True)
    if amount > low_limit:
        return ApprovalRequirement(risk_level="MEDIUM", required_approval_levels=1, requires_voucher=True)
    return ApprovalRequirement(risk_level="LOW", required_approval_levels=1, requires_voucher=False)


def enforce_sod(*, proposer_id: UUID, approver_id: UUID, existing_approver_ids: list[UUID] | None = None) -> None:
    """Enforce Separation of Duties (SoD) and dual-control distinctness."""
    if proposer_id == approver_id:
        raise SodViolationError("Proposer cannot approve their own exception resolution")
    if existing_approver_ids and approver_id in existing_approver_ids:
        raise SodViolationError("Dual approval requires two distinct approvers")


def require_permission(user_permissions: set[str], permission: str) -> None:
    if permission not in user_permissions:
        raise ForbiddenError(f"Missing required permission: {permission}")
