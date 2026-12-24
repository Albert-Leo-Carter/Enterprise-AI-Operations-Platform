"""PostgreSQL 16 FORCE RLS session context binder with cross-tenant auto-flush."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def apply_async_agent_rls_context(session: AsyncSession, tenant_id: UUID | str) -> None:
    """Bind `app.current_tenant_id` for PG16 FORCE RLS; auto-flush if switching tenant mid-session."""
    target = str(tenant_id)
    prev = session.info.get("eaop_rls_tenant_id")
    if prev is not None and prev != target:
        await session.flush()
    session.info["eaop_rls_tenant_id"] = target

    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": target})
