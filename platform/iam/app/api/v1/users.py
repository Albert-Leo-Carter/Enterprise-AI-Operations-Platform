from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.rls import IdentityContext
from app.domains import auth_service
from app.schemas.common import ApiResponse, PaginatedData
from app.schemas.iam import (
    CreateUserRequest,
    ReplaceUserOrgsRequest,
    ReplaceUserRolesRequest,
    ResetPasswordRequest,
    UpdateUserRequest,
    UserSummary,
)

router = APIRouter(prefix="/users", tags=["Tenant Users"])


@router.get("", response_model=ApiResponse[PaginatedData[UserSummary]])
async def list_users_endpoint(
    request: Request,
    keyword: str | None = Query(default=None),
    org_unit_id: UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: IdentityContext = Depends(require_perm("iam:user:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[UserSummary]]:
    data = await auth_service.list_tenant_users(
        session,
        tenant_id=ctx.tenant_id,
        keyword=keyword,
        org_unit_id=org_unit_id,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("", response_model=ApiResponse[UserSummary])
async def create_user_endpoint(
    request: Request,
    payload: CreateUserRequest,
    ctx: IdentityContext = Depends(require_perm("iam:user:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[UserSummary]:
    data = await auth_service.create_tenant_user(session, ctx=ctx, payload=payload)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/{user_id}", response_model=ApiResponse[UserSummary])
async def get_user_endpoint(
    request: Request,
    user_id: UUID,
    ctx: IdentityContext = Depends(require_perm("iam:user:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[UserSummary]:
    data = await auth_service.get_tenant_user(session, tenant_id=ctx.tenant_id, target_user_id=user_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.patch("/{user_id}", response_model=ApiResponse[UserSummary])
async def update_user_endpoint(
    request: Request,
    user_id: UUID,
    payload: UpdateUserRequest,
    ctx: IdentityContext = Depends(require_perm("iam:user:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[UserSummary]:
    data = await auth_service.update_tenant_user(
        session, ctx=ctx, target_user_id=user_id, payload=payload
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.put("/{user_id}/orgs", response_model=ApiResponse[UserSummary])
async def replace_user_orgs_endpoint(
    request: Request,
    user_id: UUID,
    payload: ReplaceUserOrgsRequest,
    ctx: IdentityContext = Depends(require_perm("iam:user:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[UserSummary]:
    data = await auth_service.replace_user_orgs(
        session, ctx=ctx, target_user_id=user_id, payload=payload
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.put("/{user_id}/roles", response_model=ApiResponse[UserSummary])
async def replace_user_roles_endpoint(
    request: Request,
    user_id: UUID,
    payload: ReplaceUserRolesRequest,
    ctx: IdentityContext = Depends(require_perm("iam:user:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[UserSummary]:
    data = await auth_service.replace_user_roles(
        session, ctx=ctx, target_user_id=user_id, payload=payload
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/{user_id}/reset-password", response_model=ApiResponse[dict[str, bool]])
async def reset_password_endpoint(
    request: Request,
    user_id: UUID,
    payload: ResetPasswordRequest,
    ctx: IdentityContext = Depends(require_perm("iam:user:reset_password")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, bool]]:
    data = await auth_service.admin_reset_user_password(
        session, ctx=ctx, target_user_id=user_id, payload=payload
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/{user_id}/revoke-sessions", response_model=ApiResponse[dict[str, int]])
async def revoke_user_sessions_endpoint(
    request: Request,
    user_id: UUID,
    ctx: IdentityContext = Depends(require_perm("iam:user:revoke_session")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, int]]:
    data = await auth_service.admin_revoke_user_sessions(session, ctx=ctx, target_user_id=user_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)
