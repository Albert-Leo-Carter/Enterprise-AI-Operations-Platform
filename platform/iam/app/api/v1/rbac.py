from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.rls import IdentityContext
from app.domains import rbac_service
from app.schemas.common import ApiResponse
from app.schemas.iam import (
    CreateRoleRequest,
    CreateSodPolicyRequest,
    PermissionSummary,
    ReplaceRolePermissionsRequest,
    RoleSummary,
    SodPolicySummary,
    UpdateRoleRequest,
)

router = APIRouter(tags=["RBAC & SoD"])


@router.get("/permissions", response_model=ApiResponse[list[PermissionSummary]])
async def list_permissions_endpoint(
    request: Request,
    app_code: str | None = Query(default=None),
    ctx: IdentityContext = Depends(require_perm("iam:role:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[PermissionSummary]]:
    data = await rbac_service.list_available_permissions(
        session, tenant_id=ctx.tenant_id, tenant_type=ctx.tenant_type, app_code=app_code
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/roles", response_model=ApiResponse[list[RoleSummary]])
async def list_roles_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(require_perm("iam:role:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[RoleSummary]]:
    data = await rbac_service.list_roles(session, tenant_id=ctx.tenant_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/roles", response_model=ApiResponse[RoleSummary])
async def create_role_endpoint(
    request: Request,
    payload: CreateRoleRequest,
    ctx: IdentityContext = Depends(require_perm("iam:role:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[RoleSummary]:
    data = await rbac_service.create_role(
        session,
        tenant_id=ctx.tenant_id,
        tenant_type=ctx.tenant_type,
        actor_permissions=ctx.permissions,
        payload=payload,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.patch("/roles/{role_id}", response_model=ApiResponse[RoleSummary])
async def update_role_endpoint(
    request: Request,
    role_id: UUID,
    payload: UpdateRoleRequest,
    ctx: IdentityContext = Depends(require_perm("iam:role:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[RoleSummary]:
    data = await rbac_service.update_role(
        session, tenant_id=ctx.tenant_id, role_id=role_id, payload=payload
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.delete("/roles/{role_id}", response_model=ApiResponse[dict[str, bool]])
async def delete_role_endpoint(
    request: Request,
    role_id: UUID,
    ctx: IdentityContext = Depends(require_perm("iam:role:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, bool]]:
    data = await rbac_service.delete_role(session, tenant_id=ctx.tenant_id, role_id=role_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.put("/roles/{role_id}/permissions", response_model=ApiResponse[RoleSummary])
async def replace_role_permissions_endpoint(
    request: Request,
    role_id: UUID,
    payload: ReplaceRolePermissionsRequest,
    ctx: IdentityContext = Depends(require_perm("iam:role:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[RoleSummary]:
    data = await rbac_service.replace_role_permissions(
        session,
        tenant_id=ctx.tenant_id,
        tenant_type=ctx.tenant_type,
        role_id=role_id,
        actor_permissions=ctx.permissions,
        payload=payload,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/sod-policies", response_model=ApiResponse[list[SodPolicySummary]])
async def list_sod_policies_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(require_perm("iam:role:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[SodPolicySummary]]:
    data = await rbac_service.list_sod_policies(session, tenant_id=ctx.tenant_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/sod-policies", response_model=ApiResponse[SodPolicySummary])
async def create_sod_policy_endpoint(
    request: Request,
    payload: CreateSodPolicyRequest,
    ctx: IdentityContext = Depends(require_perm("iam:sod:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[SodPolicySummary]:
    data = await rbac_service.create_sod_policy(session, tenant_id=ctx.tenant_id, payload=payload)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.delete("/sod-policies/{policy_id}", response_model=ApiResponse[dict[str, bool]])
async def delete_sod_policy_endpoint(
    request: Request,
    policy_id: UUID,
    ctx: IdentityContext = Depends(require_perm("iam:sod:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, bool]]:
    data = await rbac_service.delete_sod_policy(session, tenant_id=ctx.tenant_id, policy_id=policy_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)
