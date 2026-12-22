from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.exceptions import ForbiddenError
from app.core.rls import IdentityContext
from app.domains import signing_service, tenant_service
from app.domains.audit_service import record_audit_log
from app.schemas.common import ApiResponse, PaginatedData
from app.schemas.iam import (
    ApplicationSummary,
    CreateApplicationRequest,
    CreateTenantRequest,
    SubsidiaryOverviewItem,
    SyncPermissionsRequest,
    TenantSummary,
    ToggleTenantAppRequest,
    UpdateTenantSelfRequest,
    UpdateTenantStatusRequest,
)

router = APIRouter(tags=["Tenants & Applications"])


@router.get("/tenants", response_model=ApiResponse[PaginatedData[TenantSummary]])
async def list_tenants_endpoint(
    request: Request,
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: IdentityContext = Depends(require_perm("iam:platform:manage_tenants")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[TenantSummary]]:
    data = await tenant_service.list_tenants(session, status=status, page=page, page_size=page_size)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/tenants", response_model=ApiResponse[TenantSummary])
async def create_tenant_endpoint(
    request: Request,
    payload: CreateTenantRequest,
    ctx: IdentityContext = Depends(require_perm("iam:platform:manage_tenants")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[TenantSummary]:
    data = await tenant_service.create_tenant(session, payload=payload, actor_user_id=ctx.user_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/tenants/subsidiaries", response_model=ApiResponse[list[SubsidiaryOverviewItem]])
async def list_hq_subsidiaries_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(require_perm("iam:group:switch_subsidiary")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[SubsidiaryOverviewItem]]:
    hq_tid = ctx.hq_tenant_id or (ctx.tenant_id if ctx.tenant_type == "GROUP_HQ" else None)
    if not hq_tid:
        raise ForbiddenError("Subsidiary overview is strictly restricted to authorized GROUP_HQ personnel")
    data = await tenant_service.list_hq_subsidiaries(session, hq_tenant_id=hq_tid)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/tenants/me", response_model=ApiResponse[TenantSummary])
async def get_current_tenant_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(require_perm("iam:tenant:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[TenantSummary]:
    data = await tenant_service.get_tenant_summary(session, ctx.tenant_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.patch("/tenants/me", response_model=ApiResponse[TenantSummary])
async def update_current_tenant_endpoint(
    request: Request,
    payload: UpdateTenantSelfRequest,
    ctx: IdentityContext = Depends(require_perm("iam:tenant:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[TenantSummary]:
    data = await tenant_service.update_current_tenant(session, tenant_id=ctx.tenant_id, payload=payload)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.patch("/tenants/{tenant_id}/status", response_model=ApiResponse[TenantSummary])
async def update_tenant_status_endpoint(
    request: Request,
    tenant_id: UUID,
    payload: UpdateTenantStatusRequest,
    ctx: IdentityContext = Depends(require_perm("iam:platform:manage_tenants")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[TenantSummary]:
    data = await tenant_service.update_tenant_status(
        session, target_tenant_id=tenant_id, payload=payload, audit_tenant_id=ctx.tenant_id
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.put("/tenants/{tenant_id}/applications/{app_code}", response_model=ApiResponse[TenantSummary])
async def toggle_tenant_app_endpoint(
    request: Request,
    tenant_id: UUID,
    app_code: str,
    payload: ToggleTenantAppRequest,
    ctx: IdentityContext = Depends(require_perm("iam:platform:manage_tenants")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[TenantSummary]:
    data = await tenant_service.toggle_tenant_application(
        session,
        target_tenant_id=tenant_id,
        app_code=app_code,
        payload=payload,
        audit_tenant_id=ctx.tenant_id,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/applications", response_model=ApiResponse[list[ApplicationSummary]])
async def list_applications_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(require_perm("iam:platform:manage_apps")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[ApplicationSummary]]:
    data = await tenant_service.list_applications(session)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/applications", response_model=ApiResponse[ApplicationSummary])
async def create_application_endpoint(
    request: Request,
    payload: CreateApplicationRequest,
    ctx: IdentityContext = Depends(require_perm("iam:platform:manage_apps")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ApplicationSummary]:
    data = await tenant_service.create_application(session, payload=payload, audit_tenant_id=ctx.tenant_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/applications/{app_code}/permissions/sync", response_model=ApiResponse[dict[str, int]])
async def sync_app_permissions_endpoint(
    request: Request,
    app_code: str,
    payload: SyncPermissionsRequest,
    ctx: IdentityContext = Depends(require_perm("iam:platform:manage_apps")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, int]]:
    data = await tenant_service.sync_application_permissions(
        session, app_code=app_code, payload=payload, audit_tenant_id=ctx.tenant_id
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/signing-keys/rotate", response_model=ApiResponse[dict[str, str]])
async def rotate_signing_key_endpoint(
    request: Request,
    grace_minutes: int = Query(default=120, ge=15, le=1440),
    ctx: IdentityContext = Depends(require_perm("iam:platform:manage_apps")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, str]]:
    new_key = await signing_service.rotate_signing_key(session, grace_minutes=grace_minutes)
    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="SIGNING_KEY_ROTATED",
        resource_type="signing_key",
        resource_id=new_key.id,
        after_state={"kid": new_key.kid, "algorithm": new_key.algorithm},
    )
    await session.commit()
    return ApiResponse(data={"active_kid": new_key.kid, "algorithm": new_key.algorithm}, trace_id=request.state.trace_id)
