"""Group-wide PostgreSQL 16 FORCE RLS session & transaction context helpers (QSR W1)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

_RLS_TENANT_INFO_KEY = "eaop_rls_tenant_id"


def register_after_begin_rls_listener(session_cls: Any, *, setting_name: str = "app.current_tenant_id") -> None:
    """Re-apply transaction-local PG16 RLS tenant context automatically on Session.after_begin.

    Prevents post-commit session.refresh() / subsequent queries from losing `set_config(..., true)`.
    Idempotent: calling multiple times for the same session class is safe.
    """
    from sqlalchemy import event, text

    marker = f"_eaop_rls_listener_{setting_name}"
    if getattr(session_cls, marker, False):
        return

    @event.listens_for(session_cls, "after_begin")
    def _reapply_rls_after_begin(session: Any, transaction: Any, connection: Any) -> None:
        tid = session.info.get(_RLS_TENANT_INFO_KEY)
        if tid and connection.dialect.name == "postgresql":
            connection.execute(
                text("SELECT set_config(:key, :tid, true)"),
                {"key": setting_name, "tid": str(tid)},
            )

    setattr(session_cls, marker, True)


async def apply_async_rls_context(
    session: Any,
    tenant_id: UUID | str,
    *,
    setting_name: str = "app.current_tenant_id",
) -> None:
    """Bind transaction-local PG16 FORCE RLS tenant context on an AsyncSession."""
    from sqlalchemy import text

    tid_str = str(UUID(str(tenant_id)))
    session.info[_RLS_TENANT_INFO_KEY] = tid_str
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(
            text("SELECT set_config(:key, :tid, true)"),
            {"key": setting_name, "tid": tid_str},
        )


def apply_sync_rls_context(
    session_or_conn: Any,
    tenant_id: UUID | str,
    *,
    setting_name: str = "app.current_tenant_id",
) -> None:
    """Bind transaction-local PG16 FORCE RLS tenant context on a sync Session or Connection."""
    from sqlalchemy import text

    tid_str = str(UUID(str(tenant_id)))
    if hasattr(session_or_conn, "info"):
        session_or_conn.info[_RLS_TENANT_INFO_KEY] = tid_str
    bind = session_or_conn.get_bind() if hasattr(session_or_conn, "get_bind") else session_or_conn
    if bind is not None and getattr(bind, "dialect", None) is not None and bind.dialect.name == "postgresql":
        session_or_conn.execute(
            text("SELECT set_config(:key, :tid, true)"),
            {"key": setting_name, "tid": tid_str},
        )
