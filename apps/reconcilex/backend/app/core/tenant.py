"""Multi-tenant context management, PostgreSQL RLS session injection, and Redis/Storage isolation helpers."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
from uuid import UUID

from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import get_settings


@dataclass(frozen=True)
class TenantContext:
    tenant_id: UUID
    user_id: UUID | None = None
    email: str | None = None
    roles: tuple[str, ...] = ()
    permissions: frozenset[str] = frozenset()
    trace_id: str = ""
    client_ip: str | None = None
    token_jti: str | None = None
    token_exp: int | None = None


_tenant_ctx_var: ContextVar[TenantContext | None] = ContextVar("reconcilex_tenant_ctx", default=None)


def set_tenant_context(ctx: TenantContext | None) -> None:
    _tenant_ctx_var.set(ctx)


def get_tenant_context() -> TenantContext | None:
    return _tenant_ctx_var.get()


def build_tenant_redis_key(tenant_id: UUID | str, domain: str, key: str) -> str:
    """Enforce uniform tenant-prefixed Redis key namespace: rx:{tenant_id}:{domain}:{key}."""
    tid = str(UUID(str(tenant_id)))
    return f"rx:{tid}:{domain}:{key}"


def get_tenant_storage_dir(tenant_id: UUID | str, *subpaths: str) -> Path:
    """Return isolated filesystem storage path strictly scoped under /{tenant_id}/."""
    tid = str(UUID(str(tenant_id)))
    base = get_settings().storage_path / tid
    target = base.joinpath(*subpaths).resolve()
    if base.resolve() not in target.parents and target != base.resolve():
        raise ValueError("Path traversal outside tenant storage boundary is forbidden")
    target.mkdir(parents=True, exist_ok=True)
    return target


def bind_session_tenant(session: Session | AsyncSession, tenant_id: UUID) -> None:
    """Bind a session permanently to a single tenant_id so after_begin re-applies RLS on every txn."""
    sync_sess = session.sync_session if isinstance(session, AsyncSession) else session
    existing = sync_sess.info.get("tenant_id")
    if existing is not None and existing != tenant_id:
        raise RuntimeError("Session already bound to a different tenant_id")
    sync_sess.info["tenant_id"] = tenant_id


@event.listens_for(Session, "after_begin")
def _reapply_rls_on_begin(session: Session, _transaction, connection) -> None:
    """Automatically re-inject transaction-local PostgreSQL RLS context on every new transaction."""
    tenant_id = session.info.get("tenant_id")
    if tenant_id is None:
        return
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
    session.info["rls_apply_count"] = session.info.get("rls_apply_count", 0) + 1


async def apply_async_rls_context(session: AsyncSession, tenant_id: UUID) -> None:
    """Bind tenant_id to session and apply PostgreSQL RLS context for current & future transactions."""
    bind_session_tenant(session, tenant_id)
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )


def apply_sync_rls_context(session: Session, tenant_id: UUID) -> None:
    """Bind tenant_id to sync session and apply PostgreSQL RLS context for current & future transactions."""
    bind_session_tenant(session, tenant_id)
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )


def require_valid_tenant_id(raw_tenant_id: UUID | str | None) -> UUID:
    """Fail-closed validation ensuring every background task carries an explicit valid tenant UUID."""
    if raw_tenant_id is None:
        raise ValueError("Missing tenant_id for tenant-scoped execution (fail-closed)")
    if isinstance(raw_tenant_id, UUID):
        return raw_tenant_id
    cleaned = str(raw_tenant_id).strip()
    if not cleaned:
        raise ValueError("Empty tenant_id for tenant-scoped execution (fail-closed)")
    try:
        return UUID(cleaned)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid tenant_id format {raw_tenant_id!r} (fail-closed)") from exc


def clear_session_rls_context(session: Session | AsyncSession) -> None:
    """Clear bound tenant metadata on session close/teardown to prevent cross-tenant leakage."""
    sync_sess = session.sync_session if isinstance(session, AsyncSession) else session
    sync_sess.info.pop("tenant_id", None)
    bind = sync_sess.get_bind()
    if bind is not None and bind.dialect.name == "postgresql" and not isinstance(session, AsyncSession):
        try:
            sync_sess.execute(text("SELECT set_config('app.current_tenant_id', '', true)"))
        except Exception:
            pass


@contextmanager
def tenant_sync_session(
    tenant_id_raw: UUID | str | None,
    *,
    trace_id: str = "",
    verify_active: bool = True,
) -> Iterator[Session]:
    """Fail-closed sync DB session for Celery workers with PG16 FORCE RLS bind and guaranteed cleanup.

    Guarantees:
    1. Rejects missing/invalid tenant_id immediately before touching tenant-scoped tables.
    2. Optionally verifies the target tenant exists and is ACTIVE.
    3. Binds transaction-local PG16 RLS context (`app.current_tenant_id`) and ContextVar.
    4. Always rolls back uncommitted state, clears RLS session info, and resets ContextVar on exit.
    """
    from app.db.session import SyncSessionLocal
    from app.models.tenant import Tenant

    tenant_id = require_valid_tenant_id(tenant_id_raw)
    set_tenant_context(TenantContext(tenant_id=tenant_id, trace_id=trace_id))
    session = SyncSessionLocal()
    try:
        if verify_active:
            status = session.scalar(select(Tenant.status).where(Tenant.id == tenant_id))
            if status != "ACTIVE":
                raise PermissionError(f"Tenant {tenant_id} is not ACTIVE (status={status!r}); aborting task")
        apply_sync_rls_context(session, tenant_id)
        yield session
    except Exception:
        try:
            session.rollback()
        except Exception:
            pass
        raise
    finally:
        try:
            if session.in_transaction():
                session.rollback()
        except Exception:
            pass
        clear_session_rls_context(session)
        try:
            session.close()
        finally:
            set_tenant_context(None)


def apply_for_update_if_supported(stmt, session: Session | AsyncSession):
    """Apply SELECT ... FOR UPDATE on PostgreSQL while staying compatible with SQLite unit tests."""
    sync_sess = session.sync_session if isinstance(session, AsyncSession) else session
    bind = sync_sess.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        return stmt.with_for_update()
    return stmt
