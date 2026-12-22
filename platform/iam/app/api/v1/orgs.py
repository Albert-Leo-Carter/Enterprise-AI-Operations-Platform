from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.rls import IdentityContext
from app.domains import org_service
from app.schemas.common import ApiResponse
from app.schemas.iam import CreateOrgUnitRequest, OrgUnitNode, UpdateOrgUnitRequest

router = APIRouter(prefix="/orgs", tags=["Organization Hierarchy"])


@router.get("/tree", response_model=ApiResponse[list[OrgUnitNode]])
async def get_org_tree_endpoint(
    request: Request,
    include_archived: bool = Query(default=False),
    ctx: IdentityContext = Depends(require_perm("iam:org:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[OrgUnitNode]]:
    data = await org_service.get_org_tree(
        session, tenant_id=ctx.tenant_id, include_archived=include_archived
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("", response_model=ApiResponse[OrgUnitNode])
async def create_org_endpoint(
    request: Request,
    payload: CreateOrgUnitRequest,
    ctx: IdentityContext = Depends(require_perm("iam:org:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[OrgUnitNode]:
    data = await org_service.create_org_unit(session, tenant_id=ctx.tenant_id, payload=payload)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.patch("/{org_id}", response_model=ApiResponse[OrgUnitNode])
async def update_org_endpoint(
    request: Request,
    org_id: UUID,
    payload: UpdateOrgUnitRequest,
    ctx: IdentityContext = Depends(require_perm("iam:org:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[OrgUnitNode]:
    data = await org_service.update_org_unit(
        session, tenant_id=ctx.tenant_id, org_id=org_id, payload=payload
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.delete("/{org_id}", response_model=ApiResponse[dict[str, bool]])
async def archive_org_endpoint(
    request: Request,
    org_id: UUID,
    ctx: IdentityContext = Depends(require_perm("iam:org:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, bool]]:
    data = await org_service.archive_org_unit(session, tenant_id=ctx.tenant_id, org_id=org_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/{org_id}/members", response_model=ApiResponse[list[dict]])
async def list_org_members_endpoint(
    request: Request,
    org_id: UUID,
    include_children: bool = Query(default=True),
    ctx: IdentityContext = Depends(require_perm("iam:org:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[dict]]:
    data = await org_service.list_org_members(
        session, tenant_id=ctx.tenant_id, org_id=org_id, include_children=include_children
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)
