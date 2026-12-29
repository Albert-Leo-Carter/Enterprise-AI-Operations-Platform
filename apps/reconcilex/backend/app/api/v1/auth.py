from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_context, get_tenant_db, require_perm
from app.core.audit import write_audit_log
from app.core.config import VALID_AUTH_MODES, get_settings
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import revoke_token_jti
from app.core.tenant import TenantContext
from app.db.session import get_db_session
from app.schemas.auth import (
    BootstrapTenantRequest,
    CreateUserRequest,
    LoginRequest,
    RuntimeModeResponse,
    TenantUserSummary,
    TokenResponse,
    UpdateUserRequest,
    UserProfile,
)
from app.schemas.common import ApiResponse
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["Authentication & Tenant Users"])


@router.get("/runtime-mode", response_model=ApiResponse[RuntimeModeResponse])
async def runtime_mode_endpoint(request: Request) -> ApiResponse[RuntimeModeResponse]:
    settings = get_settings()
    allow_dev = settings.APP_ENV.lower() == "development" and settings.ALLOW_DEV_TENANT_BOOTSTRAP
    return ApiResponse(
        data=RuntimeModeResponse(
            allow_dev_bootstrap=allow_dev,
            allow_self_registration=bool(settings.ALLOW_SELF_SERVICE_TENANT_REGISTRATION),
        ),
        trace_id=request.state.trace_id,
    )


@router.post("/bootstrap-tenant", response_model=ApiResponse[TokenResponse])
async def bootstrap_tenant_endpoint(
    request: Request,
    payload: BootstrapTenantRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[TokenResponse]:
    settings = get_settings()
    if settings.APP_ENV.lower() != "development" or not settings.ALLOW_DEV_TENANT_BOOTSTRAP:
        raise ForbiddenError(
            "Tenant bootstrap endpoint is disabled outside development; use CLI init_tenant instead",
            code="BOOTSTRAP_DISABLED_403",
        )
    data = await auth_service.bootstrap_tenant(session, payload)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/login", response_model=ApiResponse[TokenResponse])
async def login_endpoint(
    request: Request,
    payload: LoginRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[TokenResponse]:
    auth_mode = (get_settings().AUTH_MODE or "").strip().lower()
    if auth_mode not in VALID_AUTH_MODES:
        raise UnauthorizedError("Authentication service misconfigured (invalid AUTH_MODE)")
    if auth_mode == "iam":
        raise ForbiddenError(
            "Local password login is disabled when AUTH_MODE=iam; authenticate via EAOP Group IAM",
            code="LOCAL_LOGIN_DISABLED_403",
        )
    client_ip = request.client.host if request.client else None
    data = await auth_service.authenticate_user(session, payload, client_ip=client_ip)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/logout", response_model=ApiResponse[dict[str, bool]])
async def logout_endpoint(
    request: Request,
    ctx: TenantContext = Depends(get_current_context),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, bool]]:
    if ctx.token_jti and ctx.token_exp is not None:
        revoke_token_jti(ctx.token_jti, ctx.token_exp)
    await write_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        actor_type="USER",
        actor_id=str(ctx.user_id),
        action="USER_LOGOUT",
        resource_type="user",
        resource_id=ctx.user_id,
    )
    await session.commit()
    return ApiResponse(data={"logged_out": True}, trace_id=request.state.trace_id)


@router.get("/me", response_model=ApiResponse[UserProfile])
async def me_endpoint(
    request: Request,
    ctx: TenantContext = Depends(get_current_context),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[UserProfile]:
    profile = await auth_service.get_user_profile(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        override_roles=list(ctx.roles) if ctx.roles else None,
        override_permissions=sorted(ctx.permissions) if ctx.permissions else None,
    )
    return ApiResponse(data=profile, trace_id=request.state.trace_id)


@router.get("/users", response_model=ApiResponse[list[TenantUserSummary]])
async def list_users_endpoint(
    request: Request,
    ctx: TenantContext = Depends(require_perm("tenant:manage_users")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[TenantUserSummary]]:
    users = await auth_service.list_tenant_users(session, tenant_id=ctx.tenant_id)
    return ApiResponse(data=users, trace_id=request.state.trace_id)


@router.post("/users", response_model=ApiResponse[TenantUserSummary])
async def create_user_endpoint(
    request: Request,
    payload: CreateUserRequest,
    ctx: TenantContext = Depends(require_perm("tenant:manage_users")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[TenantUserSummary]:
    user = await auth_service.create_tenant_user(session, tenant_id=ctx.tenant_id, payload=payload)
    return ApiResponse(data=user, trace_id=request.state.trace_id)


@router.patch("/users/{user_id}", response_model=ApiResponse[TenantUserSummary])
async def update_user_endpoint(
    request: Request,
    user_id: UUID,
    payload: UpdateUserRequest,
    ctx: TenantContext = Depends(require_perm("tenant:manage_users")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[TenantUserSummary]:
    user = await auth_service.update_tenant_user(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        target_user_id=user_id,
        payload=payload,
    )
    return ApiResponse(data=user, trace_id=request.state.trace_id)
