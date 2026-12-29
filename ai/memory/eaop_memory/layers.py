"""5-layer enterprise memory taxonomy, TTL policies, and Redis key contracts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import StrEnum
from uuid import UUID


class MemoryLayer(StrEnum):
    SHORT_TERM_SESSION = "SHORT_TERM_SESSION"
    LONG_TERM_USER = "LONG_TERM_USER"
    AGENT_RUN = "AGENT_RUN"
    BUSINESS_TASK = "BUSINESS_TASK"
    ENTERPRISE_KNOWLEDGE = "ENTERPRISE_KNOWLEDGE"


MEMORY_LAYERS = frozenset(m.value for m in MemoryLayer)
MEMORY_CATEGORIES = frozenset({"EPISODIC", "SEMANTIC", "ENTITY", "PREFERENCE", "SOP"})
MEMORY_SOURCE_TYPES = frozenset({"USER_EXPLICIT", "AGENT_SUMMARY", "APPROVED_CASE"})

# Strict default TTL per layer (EAOP-RAG-MEMORY-DESIGN.md Section 3)
DEFAULT_TTL_SECONDS: dict[str, int | None] = {
    MemoryLayer.SHORT_TERM_SESSION.value: 2 * 3600,          # 2 hours sliding
    MemoryLayer.LONG_TERM_USER.value: 90 * 24 * 3600,        # 90 days
    MemoryLayer.AGENT_RUN.value: 30 * 24 * 3600,             # 30 days
    MemoryLayer.BUSINESS_TASK.value: 180 * 24 * 3600,        # 180 days
    MemoryLayer.ENTERPRISE_KNOWLEDGE.value: None,            # Governed by KB lifecycle
}

REDIS_KEY_PREFIX = "eaop:ai:m6:"


def build_short_term_redis_key(tenant_id: UUID | str, user_id: UUID | str, session_id: str) -> str:
    """Build strictly isolated Redis key for Layer 1 Short-Term Session Memory."""
    safe_session = "".join(ch for ch in (session_id or "default") if ch.isalnum() or ch in {"-", "_", ":"})[:96]
    return f"{REDIS_KEY_PREFIX}mem:short:{tenant_id}:{user_id}:{safe_session}"


def compute_expires_at(
    memory_type: str,
    *,
    ttl_seconds: int | None = None,
    now: datetime | None = None,
) -> datetime | None:
    """Compute UTC expiration timestamp from explicit or layer-default TTL."""
    ref = now or datetime.now(timezone.utc)
    if ttl_seconds is not None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        return ref + timedelta(seconds=int(ttl_seconds))
    default_ttl = DEFAULT_TTL_SECONDS.get(memory_type)
    if default_ttl is None:
        return None
    return ref + timedelta(seconds=default_ttl)
