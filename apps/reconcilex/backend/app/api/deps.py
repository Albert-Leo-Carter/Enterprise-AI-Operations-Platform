"""FastAPI authentication, multi-tenant RLS DB session, and RBAC dependencies."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from uuid import UUID

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import VALID_AUTH_MODES, get_settings
from app.core.exceptions import ReconcileXError, UnauthorizedError
from app.core.iam_bridge import is_iam_rs256_token, resolve_iam_tenant_context
from app.core.security import decode_access_token, is_token_revoked, require_permission
from app.core.tenant import TenantContext, apply_async_rls_context, set_tenant_context
from app.db.session import get_db_session
from app.models.tenant import Role, Tenant, User, UserRole

_bearer = HTTPBearer(auto_error=False)


async def get_current_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_db_session),
) -> TenantContext:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Missing Bearer authentication token")

    auth_mode = (get_settings().AUTH_MODE or "").strip().lower()
    if auth_mode not in VALID_AUTH_MODES:
        raise UnauthorizedError("Authentication service misconfigured (invalid AUTH_MODE)")
    raw_token = credentials.credentials
    if auth_mode == "iam":
        if not is_iam_rs256_token(raw_token):
            raise UnauthorizedError("EAOP IAM RS256 access token required in 'iam' auth mode")
        return await resolve_iam_tenant_context(session=session, raw_token=raw_token, request=request)
    if auth_mode == "hybrid" and is_iam_rs256_token(raw_token):
        return await resolve_iam_tenant_context(session=session, raw_token=raw_token, request=request)
    if auth_mode == "local" and is_iam_rs256_token(raw_token):
        raise UnauthorizedError("EAOP IAM RS256 tokens are not accepted in 'local' auth mode")

    payload = decode_access_token(raw_token)
    jti = payload.get("jti")
    if is_token_revoked(jti):
        raise UnauthorizedError("Access token has been revoked")

    tenant_id = UUID(payload["tenant_id"])
    user_id = UUID(payload["sub"])

    tenant = await session.scalar(
        select(Tenant).where(Tenant.id == tenant_id, Tenant.status == "ACTIVE")
    )
    if not tenant:
        raise UnauthorizedError("Tenant is inactive or not found")

    await apply_async_rls_context(session, tenant_id)

    user = await session.scalar(
        select(User).where(
            User.id == user_id,
            User.tenant_id == tenant_id,
            User.is_active.is_(True),
        )
    )
    if not user:
        raise UnauthorizedError("User is inactive or not found")

    # Reload live roles & permissions so revocations/role changes take effect immediately
    rows = (
        await session.execute(
            select(Role.code, Role.permissions)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.tenant_id == tenant_id, UserRole.user_id == user_id)
        )
    ).all()
    live_roles: set[str] = set()
    live_perms: set[str] = set()
    for role_code, role_perms in rows:
        live_roles.add(role_code)
        live_perms.update(role_perms or [])

    ctx = TenantContext(
        tenant_id=tenant_id,
        user_id=user_id,
        email=user.email,
        roles=tuple(sorted(live_roles)),
        permissions=frozenset(live_perms),
        trace_id=getattr(request.state, "trace_id", ""),
        client_ip=request.client.host if request.client else None,
        token_jti=jti,
        token_exp=int(payload["exp"]) if payload.get("exp") is not None else None,
    )
    set_tenant_context(ctx)
    return ctx


async def get_tenant_db(
    ctx: TenantContext = Depends(get_current_context),
    session: AsyncSession = Depends(get_db_session),
) -> AsyncGenerator[AsyncSession, None]:
    """Yield DB session with PostgreSQL RLS tenant_id already bound for current & future txns."""
    await apply_async_rls_context(session, ctx.tenant_id)
    yield session


def require_perm(permission: str) -> Callable[[TenantContext], TenantContext]:
    async def _checker(ctx: TenantContext = Depends(get_current_context)) -> TenantContext:
        require_permission(set(ctx.permissions), permission)
        return ctx

    return _checker


def require_idempotency_key(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> str:
    if not idempotency_key or not idempotency_key.strip():
        raise ReconcileXError("IDEMPOTENCY_KEY_REQUIRED_400", "Missing required header: Idempotency-Key", 400)
    return idempotency_key.strip()
