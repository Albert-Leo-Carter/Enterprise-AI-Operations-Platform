"""PostgreSQL 16 FORCE RLS session context binder with `after_begin` re-application and cross-tenant auto-flush."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session


def bind_agent_session_tenant(session: Session | AsyncSession, tenant_id: UUID | str) -> None:
    sync_sess = session.sync_session if isinstance(session, AsyncSession) else session
    sync_sess.info["eaop_rls_tenant_id"] = str(tenant_id)


@event.listens_for(Session, "after_begin")
def _reapply_agent_rls_on_begin(session: Session, _transaction, connection) -> None:
    tenant_id = session.info.get("eaop_rls_tenant_id")
    if not tenant_id:
        return
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
    session.info["agent_rls_apply_count"] = session.info.get("agent_rls_apply_count", 0) + 1


async def apply_async_agent_rls_context(session: AsyncSession, tenant_id: UUID | str) -> None:
    """Bind `app.current_tenant_id` for PG16 FORCE RLS; auto-flush if switching tenant mid-session."""
    target = str(tenant_id)
    prev = session.sync_session.info.get("eaop_rls_tenant_id")
    if prev is not None and prev != target:
        await session.flush()
    bind_agent_session_tenant(session, target)

    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": target})
