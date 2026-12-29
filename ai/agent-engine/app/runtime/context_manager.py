"""Scoped Agent Context & Memory Manager (execution, short-term session, business task, M6 long-term stub)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.rls import apply_async_agent_rls_context
from app.core.security import redact_sensitive_structure, redact_sensitive_text
from app.models.agent import AgentSessionMemory


class LongTermMemoryInterface(Protocol):
    """Forward-compatible contract for Phase 3 M6 Memory & RAG module (not implemented in M4)."""

    async def retrieve_relevant(
        self, *, tenant_id: UUID, user_id: UUID, agent_id: UUID, query: str, limit: int = 5
    ) -> list[str]:
        ...


class NullLongTermMemoryProvider:
    """Default M4 no-op long-term memory provider until M6 vector memory lands."""

    async def retrieve_relevant(
        self, *, tenant_id: UUID, user_id: UUID, agent_id: UUID, query: str, limit: int = 5
    ) -> list[str]:
        return []


def estimate_message_tokens(messages: list[dict[str, Any]]) -> int:
    return sum(max(4, (len(str(m.get("content") or "")) + 3) // 4) for m in messages)


def trim_messages_to_budget(
    messages: list[dict[str, Any]],
    *,
    max_messages: int,
    max_token_budget: int,
) -> list[dict[str, Any]]:
    """Preserve system prompt & latest turns within strict message-count and token budgets."""
    if not messages:
        return []
    settings = get_settings()
    sys_msgs = [m for m in messages if m.get("role") == "system"][:2]
    non_sys = [m for m in messages if m.get("role") != "system"]
    kept = non_sys[-max(1, max_messages - len(sys_msgs)) :]

    while len(kept) > 1 and estimate_message_tokens(sys_msgs + kept) > max_token_budget:
        kept.pop(0)

    # Enforce hard character cap per message to prevent runaway tool dumps from flooding prompt
    max_single = max(1000, settings.MAX_PROMPT_CHARS // 4)
    sanitized: list[dict[str, Any]] = []
    for m in sys_msgs + kept:
        content = redact_sensitive_text(str(m.get("content") or ""))
        if len(content) > max_single:
            content = content[:max_single] + "... [TRUNCATED_TO_BUDGET]"
        sanitized.append({**m, "content": content})
    return sanitized


def summarize_tool_result(tool_name: str, result: Any, *, max_chars: int = 1200) -> str:
    """Redact and bound tool results before injecting back into model context."""
    clean = redact_sensitive_structure(result)
    text = str(clean)
    if len(text) > max_chars:
        text = text[:max_chars] + "... [TOOL_OUTPUT_SUMMARIZED]"
    return f"[tool:{tool_name}] {text}"


async def load_short_term_session_context(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    agent_id: UUID,
    session_id: str | None,
    memory_enabled: bool = True,
) -> str:
    if not memory_enabled or not session_id:
        return ""
    await apply_async_agent_rls_context(session, tenant_id)
    now = datetime.now(timezone.utc)
    rows = (
        await session.scalars(
            select(AgentSessionMemory)
            .where(
                AgentSessionMemory.tenant_id == tenant_id,
                AgentSessionMemory.user_id == user_id,
                AgentSessionMemory.agent_id == agent_id,
                AgentSessionMemory.memory_scope == "SHORT_TERM_SESSION",
                AgentSessionMemory.scope_key == session_id,
            )
            .order_by(desc(AgentSessionMemory.updated_at))
            .limit(3)
        )
    ).all()
    valid = [r.summary_text for r in rows if r.expires_at is None or r.expires_at.replace(tzinfo=timezone.utc) > now]
    return "\n".join(valid)[:1500]


async def save_short_term_session_summary(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    agent_id: UUID,
    session_id: str | None,
    summary_text: str,
    business_context: dict[str, Any] | None = None,
    ttl_hours: int = 24,
) -> None:
    if not session_id or not summary_text:
        return
    await apply_async_agent_rls_context(session, tenant_id)
    session.add(
        AgentSessionMemory(
            tenant_id=tenant_id,
            user_id=user_id,
            agent_id=agent_id,
            memory_scope="SHORT_TERM_SESSION",
            scope_key=session_id,
            summary_text=redact_sensitive_text(summary_text)[:1200],
            structured_context=redact_sensitive_structure(business_context or {}),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=ttl_hours),
        )
    )
    await session.flush()
