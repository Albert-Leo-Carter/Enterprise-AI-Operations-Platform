"""FastAPI authentication, PG16 FORCE RLS DB binding, RBAC, and internal service auth dependencies."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from uuid import UUID

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import constant_time_equals
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.redis_store import (
    get_cached_user_token_version,
    is_jti_revoked,
    is_session_revoked,
)
from app.core.rls import IdentityContext, apply_async_rls_context, set_identity_context
from app.db.session import get_db_session
from app.domains.auth_service import _check_hq_switch_authority
from app.domains.catalog import GROUP_HQ_SUPERVISORY_PERMISSIONS
from app.domains.rbac_service import load_live_user_authz
from app.domains.signing_service import verify_access_token
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit
from app.models.platform import IAMTenant, IAMUser

_bearer = HTTPBearer(auto_error=False)


async def get_current_identity(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_db_session),
) -> IdentityContext:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Missing Bearer authentication token")

    payload = await verify_access_token(session, credentials.credentials, expected_audience="eaop_iam")
    jti = str(payload["jti"])
    sid = UUID(str(payload["sid"]))
    user_id = UUID(str(payload["sub"]))
    tenant_id = UUID(str(payload["tid"]))
    token_ver = int(payload["ver"])
    token_exp = int(payload["exp"])
    hq_tid_raw = payload.get("hq_tid")
    hq_tid = UUID(str(hq_tid_raw)) if hq_tid_raw else None

    if is_jti_revoked(jti) or is_session_revoked(sid):
        raise UnauthorizedError("Access token or session has been revoked", code="TOKEN_REVOKED_401")

    cached_ver = get_cached_user_token_version(user_id)
    if cached_ver is not None and token_ver < cached_ver:
        raise UnauthorizedError("Access token superseded by security state change", code="TOKEN_REVOKED_401")

    tenant = await session.scalar(
        select(IAMTenant).where(IAMTenant.id == tenant_id, IAMTenant.status == "ACTIVE")
    )
    if not tenant:
        raise UnauthorizedError("Tenant is inactive or not found")

    user = await session.scalar(
        select(IAMUser).where(IAMUser.id == user_id, IAMUser.status == "ACTIVE")
    )
    if not user:
        raise UnauthorizedError("User account is inactive or locked")
    if user.token_version != token_ver:
        raise UnauthorizedError("Access token superseded by security state change", code="TOKEN_REVOKED_401")

    await apply_async_rls_context(session, tenant.id, allow_switch=True)
    membership = await session.scalar(
        select(IAMTenantMembership).where(
            IAMTenantMembership.tenant_id == tenant.id,
            IAMTenantMembership.user_id == user.id,
            IAMTenantMembership.status == "ACTIVE",
        )
    )

    is_hq_supervisory = False
    validated_hq_tid: UUID | None = None
    if membership:
        roles_list, perms_list, _, _ = await load_live_user_authz(
            session, tenant_id=tenant.id, user_id=user.id, app_code=None, use_cache=False
        )
        if tenant.tenant_type == "GROUP_HQ" and "iam:group:switch_subsidiary" in perms_list:
            validated_hq_tid = tenant.id
        elif hq_tid and tenant.parent_tenant_id == hq_tid:
            if await _check_hq_switch_authority(session, hq_tenant_id=hq_tid, user_id=user.id):
                validated_hq_tid = hq_tid
            await apply_async_rls_context(session, tenant.id, allow_switch=True)
    elif hq_tid and tenant.tenant_type == "SUBSIDIARY" and tenant.parent_tenant_id == hq_tid:
        # Live re-verify HQ switch authority so demotion/suspension revokes supervisory tokens instantly
        if not await _check_hq_switch_authority(session, hq_tenant_id=hq_tid, user_id=user.id):
            raise UnauthorizedError("Group HQ supervisory authorization revoked", code="TOKEN_REVOKED_401")
        await apply_async_rls_context(session, tenant.id, allow_switch=True)
        is_hq_supervisory = True
        validated_hq_tid = hq_tid
        roles_list = ["GROUP_HQ_SUPERVISORY_VIEW"]
        perms_list = sorted(GROUP_HQ_SUPERVISORY_PERMISSIONS)
    else:
        raise UnauthorizedError("Tenant membership is inactive or revoked", code="TOKEN_REVOKED_401")

    primary_org_id = await session.scalar(
        select(IAMOrgUnit.id)
        .join(IAMUserOrgUnit, IAMUserOrgUnit.org_unit_id == IAMOrgUnit.id)
        .where(
            IAMUserOrgUnit.tenant_id == tenant.id,
            IAMUserOrgUnit.user_id == user.id,
            IAMUserOrgUnit.is_primary.is_(True),
        )
    )

    perms_frozen = frozenset(perms_list)
    ctx = IdentityContext(
        tenant_id=tenant.id,
        tenant_code=tenant.tenant_code,
        tenant_type=tenant.tenant_type,
        user_id=user.id,
        session_id=sid,
        token_jti=jti,
        token_exp=token_exp,
        token_version=token_ver,
        primary_org_id=primary_org_id,
        hq_tenant_id=validated_hq_tid,
        is_hq_supervisory_session=is_hq_supervisory,
        roles=tuple(roles_list),
        permissions=perms_frozen,
        is_platform_admin=("iam:platform:manage_tenants" in perms_frozen),
        trace_id=getattr(request.state, "trace_id", ""),
        client_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
    )
    set_identity_context(ctx)
    return ctx


async def get_tenant_db(
    ctx: IdentityContext = Depends(get_current_identity),
    session: AsyncSession = Depends(get_db_session),
) -> AsyncGenerator[AsyncSession, None]:
    await apply_async_rls_context(session, ctx.tenant_id, allow_switch=True)
    yield session


def require_perm(permission: str) -> Callable[[IdentityContext], IdentityContext]:
    async def _checker(ctx: IdentityContext = Depends(get_current_identity)) -> IdentityContext:
        if permission not in ctx.permissions:
            raise ForbiddenError(f"Missing required permission: {permission}")
        return ctx

    return _checker


def require_internal_service(
    app_code: str | None = Header(default=None, alias="X-IAM-App-Code"),
    service_key: str | None = Header(default=None, alias="X-IAM-Service-Key"),
) -> str:
    """Authenticate internal EAOP service-to-service AuthZ requests with constant-time secret comparison."""
    if not app_code or not service_key:
        raise UnauthorizedError("Missing internal service authentication headers")
    norm_app = app_code.strip().lower()
    keys_map = get_settings().internal_service_keys_map
    expected = keys_map.get(norm_app)
    if not expected or not constant_time_equals(service_key.strip(), expected):
        raise UnauthorizedError("Invalid internal service credentials")
    return norm_app
