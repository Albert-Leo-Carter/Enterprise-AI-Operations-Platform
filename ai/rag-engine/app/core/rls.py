"""PostgreSQL 16 FORCE RLS context binding delegating to `shared/platform_core`."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import attach_monorepo_packages

attach_monorepo_packages()

from eaop_platform_core.rls import apply_async_rls_context, register_after_begin_rls_listener  # noqa: E402

register_after_begin_rls_listener(Session)


async def bind_rls_tenant(session: AsyncSession, tenant_id: UUID | str) -> None:
    """Bind `app.current_tenant_id` for PG16 FORCE RLS with cross-tenant auto-flush."""
    target = str(UUID(str(tenant_id)))
    prev = session.sync_session.info.get("eaop_rls_tenant_id")
    if prev is not None and prev != target:
        await session.flush()
    session.sync_session.info["eaop_rls_tenant_id"] = target
    await apply_async_rls_context(session, target)
