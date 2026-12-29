"""PostgreSQL 16 FORCE RLS session context binder with `Session.after_begin` re-application.

Directly reuses `shared/platform_core` (`eaop_platform_core.rls`) and adds cross-tenant
auto-flush protection so mid-session tenant switches never leak buffered ORM writes.
"""

from __future__ import annotations

import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

_parents = Path(__file__).resolve().parents
for _candidate in (
    Path("/shared/platform_core"),
    *([_parents[4] / "shared" / "platform_core"] if len(_parents) > 4 else []),
):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from eaop_platform_core.rls import register_after_begin_rls_listener  # noqa: E402

register_after_begin_rls_listener(Session, setting_name="app.current_tenant_id")


def bind_orch_session_tenant(session: Session | AsyncSession, tenant_id: UUID | str) -> None:
    sync_sess = session.sync_session if isinstance(session, AsyncSession) else session
    sync_sess.info["eaop_rls_tenant_id"] = str(UUID(str(tenant_id)))


async def apply_async_orch_rls_context(session: AsyncSession, tenant_id: UUID | str) -> None:
    """Bind `app.current_tenant_id` for PG16 FORCE RLS; auto-flush if switching tenant mid-session."""
    target = str(UUID(str(tenant_id)))
    prev = session.sync_session.info.get("eaop_rls_tenant_id")
    if prev is not None and prev != target:
        await session.flush()
    bind_orch_session_tenant(session, target)

    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": target})
