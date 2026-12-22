"""Request identity context and PostgreSQL 16 FORCE RLS session binding."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class IdentityContext:
    tenant_id: UUID
    tenant_code: str
    tenant_type: str
    user_id: UUID
    session_id: UUID
    token_jti: str
    token_exp: int
    token_version: int
    primary_org_id: UUID | None = None
    hq_tenant_id: UUID | None = None
    is_hq_supervisory_session: bool = False
    roles: tuple[str, ...] = ()
    permissions: frozenset[str] = frozenset()
    is_platform_admin: bool = False
    trace_id: str = ""
    client_ip: str | None = None
    user_agent: str | None = None


_identity_ctx_var: ContextVar[IdentityContext | None] = ContextVar("eaop_iam_identity_ctx", default=None)


def set_identity_context(ctx: IdentityContext | None) -> None:
    _identity_ctx_var.set(ctx)


def get_identity_context() -> IdentityContext | None:
    return _identity_ctx_var.get()


def bind_session_tenant(session: Session | AsyncSession, tenant_id: UUID, *, allow_switch: bool = False) -> None:
    """Bind tenant_id to SQLAlchemy session so every transaction auto-applies PG16 RLS."""
    sync_sess = session.sync_session if isinstance(session, AsyncSession) else session
    existing = sync_sess.info.get("iam_tenant_id")
    if existing is not None and existing != tenant_id and not allow_switch:
        raise RuntimeError("IAM DB session already bound to a different tenant_id")
    sync_sess.info["iam_tenant_id"] = tenant_id


@event.listens_for(Session, "after_begin")
def _reapply_iam_rls_on_begin(session: Session, _transaction, connection) -> None:
    tenant_id = session.info.get("iam_tenant_id")
    if tenant_id is None:
        return
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
    session.info["iam_rls_apply_count"] = session.info.get("iam_rls_apply_count", 0) + 1


async def apply_async_rls_context(
    session: AsyncSession, tenant_id: UUID, *, allow_switch: bool = False
) -> None:
    prev_tid = session.sync_session.info.get("iam_tenant_id")
    if prev_tid is not None and prev_tid != tenant_id and allow_switch:
        # Flush pending ORM mutations under the current tenant's PG16 FORCE RLS before switching
        await session.flush()
    bind_session_tenant(session, tenant_id, allow_switch=allow_switch)
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )


def apply_sync_rls_context(session: Session, tenant_id: UUID, *, allow_switch: bool = False) -> None:
    bind_session_tenant(session, tenant_id, allow_switch=allow_switch)
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
