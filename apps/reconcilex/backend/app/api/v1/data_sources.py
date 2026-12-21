from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.tenant import TenantContext
from app.schemas.common import ApiResponse
from app.schemas.data_source import DataSourceCreate, DataSourceResponse, DataSourceUpdate
from app.services import data_source_service

router = APIRouter(prefix="/data-sources", tags=["Data Sources"])


@router.post("", response_model=ApiResponse[DataSourceResponse])
async def create_data_source_endpoint(
    request: Request,
    payload: DataSourceCreate,
    ctx: TenantContext = Depends(require_perm("datasource:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[DataSourceResponse]:
    ds = await data_source_service.create_data_source(session, tenant_id=ctx.tenant_id, payload=payload)
    return ApiResponse(data=DataSourceResponse.model_validate(ds), trace_id=request.state.trace_id)


@router.get("", response_model=ApiResponse[list[DataSourceResponse]])
async def list_data_sources_endpoint(
    request: Request,
    include_inactive: bool = Query(default=False),
    ctx: TenantContext = Depends(require_perm("datasource:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[DataSourceResponse]]:
    items = await data_source_service.list_data_sources(
        session, tenant_id=ctx.tenant_id, include_inactive=include_inactive
    )
    return ApiResponse(
        data=[DataSourceResponse.model_validate(i) for i in items],
        trace_id=request.state.trace_id,
    )


@router.patch("/{source_id}", response_model=ApiResponse[DataSourceResponse])
async def update_data_source_endpoint(
    request: Request,
    source_id: UUID,
    payload: DataSourceUpdate,
    ctx: TenantContext = Depends(require_perm("datasource:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[DataSourceResponse]:
    ds = await data_source_service.update_data_source(
        session, tenant_id=ctx.tenant_id, source_id=source_id, payload=payload
    )
    return ApiResponse(data=DataSourceResponse.model_validate(ds), trace_id=request.state.trace_id)
