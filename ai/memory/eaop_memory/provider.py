"""M4 LongTermMemoryInterface implementation backed by M6 5-Layer Memory Engine."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import UUID


class LongTermMemoryInterface(Protocol):
    """Exact forward-compatible contract defined in M4 `ai/agent-engine/app/runtime/context_manager.py`."""

    async def retrieve_relevant(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        agent_id: UUID,
        query: str,
        limit: int = 5,
    ) -> list[str]:
        ...


RetrieverFn = Callable[[UUID, UUID, UUID, str, int], Awaitable[list[str]]]


class M6LongTermMemoryProvider:
    """Concrete implementation of M4 `LongTermMemoryInterface` for Phase 3 M6."""

    def __init__(self, retriever: RetrieverFn) -> None:
        self._retriever = retriever

    async def retrieve_relevant(
        self,
        *,
        tenant_id: UUID,
        user_id: UUID,
        agent_id: UUID,
        query: str,
        limit: int = 5,
    ) -> list[str]:
        safe_limit = max(1, min(int(limit), 20))
        return await self._retriever(tenant_id, user_id, agent_id, query, safe_limit)
