"""PostgreSQL 16 FORCE RLS context helpers for M7 Observability (tenant + HQ read-only supervisory scope)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages

attach_monorepo_packages()

from eaop_platform_core.rls import apply_async_rls_context, register_after_begin_rls_listener  # noqa: E402

_HQ_SCOPE_INFO_KEY = "eaop_rls_hq_supervisory_scope"


def register_obs_rls_listeners(session_cls: Any) -> None:
    """Register `Session.after_begin` listeners for both tenant_id and HQ read-only supervisory scope."""
    register_after_begin_rls_listener(session_cls)

    marker = "_eaop_obs_hq_scope_listener"
    if getattr(session_cls, marker, False):
        return

    @event.listens_for(session_cls, "after_begin")
    def _reapply_hq_scope_after_begin(session: Any, transaction: Any, connection: Any) -> None:
        hq_scope = session.info.get(_HQ_SCOPE_INFO_KEY)
        if hq_scope is not None and connection.dialect.name == "postgresql":
            connection.execute(
                text("SELECT set_config('app.hq_supervisory_scope', :val, true)"),
                {"val": "true" if hq_scope else "false"},
            )

    setattr(session_cls, marker, True)


async def bind_rls_context(
    session: AsyncSession,
    tenant_id: UUID | str,
    *,
    is_hq_supervisory: bool = False,
) -> None:
    """Bind transaction-local PG16 FORCE RLS tenant context (and optional HQ read-only scope)."""
    await apply_async_rls_context(session, tenant_id)
    session.info[_HQ_SCOPE_INFO_KEY] = bool(is_hq_supervisory)
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.hq_supervisory_scope', :val, true)"),
            {"val": "true" if is_hq_supervisory else "false"},
        )
