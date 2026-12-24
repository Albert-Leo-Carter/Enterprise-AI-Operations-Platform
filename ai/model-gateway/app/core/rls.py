"""PostgreSQL 16 FORCE RLS session tenant binding for `eaop_ai`."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session


def bind_ai_session_tenant(session: Session | AsyncSession, tenant_id: UUID, *, allow_switch: bool = False) -> None:
    sync_sess = session.sync_session if isinstance(session, AsyncSession) else session
    existing = sync_sess.info.get("ai_tenant_id")
    if existing is not None and existing != tenant_id and not allow_switch:
        raise RuntimeError("AI DB session already bound to a different tenant_id")
    sync_sess.info["ai_tenant_id"] = tenant_id


@event.listens_for(Session, "after_begin")
def _reapply_ai_rls_on_begin(session: Session, _transaction, connection) -> None:
    tenant_id = session.info.get("ai_tenant_id")
    if tenant_id is None:
        return
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
    session.info["ai_rls_apply_count"] = session.info.get("ai_rls_apply_count", 0) + 1


async def apply_async_ai_rls_context(
    session: AsyncSession, tenant_id: UUID, *, allow_switch: bool = False
) -> None:
    prev_tid = session.sync_session.info.get("ai_tenant_id")
    if prev_tid is not None and prev_tid != tenant_id and allow_switch:
        await session.flush()
    bind_ai_session_tenant(session, tenant_id, allow_switch=allow_switch)
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
