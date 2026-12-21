from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.tenant import TenantContext
from app.schemas.common import ApiResponse, PaginatedData
from app.schemas.connector import (
    ConnectorRunResponse,
    ConnectorTestResponse,
    ConnectorTriggerRequest,
    DataConnectorCreate,
    DataConnectorResponse,
    DataConnectorUpdate,
)
from app.services import connector_service

router = APIRouter(prefix="/connectors", tags=["Automated Data Connectors"])


@router.get("", response_model=ApiResponse[list[DataConnectorResponse]])
async def list_connectors_endpoint(
    request: Request,
    include_inactive: bool = Query(default=False),
    ctx: TenantContext = Depends(require_perm("datasource:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[DataConnectorResponse]]:
    items = await connector_service.list_connectors(
        session, tenant_id=ctx.tenant_id, include_inactive=include_inactive
    )
    return ApiResponse(data=items, trace_id=request.state.trace_id)


@router.post("", response_model=ApiResponse[DataConnectorResponse])
async def create_connector_endpoint(
    request: Request,
    payload: DataConnectorCreate,
    ctx: TenantContext = Depends(require_perm("datasource:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[DataConnectorResponse]:
    conn = await connector_service.create_connector(
        session, tenant_id=ctx.tenant_id, user_id=ctx.user_id, payload=payload
    )
    return ApiResponse(data=conn, trace_id=request.state.trace_id)


@router.patch("/{connector_id}", response_model=ApiResponse[DataConnectorResponse])
async def update_connector_endpoint(
    request: Request,
    connector_id: UUID,
    payload: DataConnectorUpdate,
    ctx: TenantContext = Depends(require_perm("datasource:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[DataConnectorResponse]:
    conn = await connector_service.update_connector(
        session, tenant_id=ctx.tenant_id, connector_id=connector_id, payload=payload
    )
    return ApiResponse(data=conn, trace_id=request.state.trace_id)


@router.post("/{connector_id}/test", response_model=ApiResponse[ConnectorTestResponse])
async def test_connector_endpoint(
    request: Request,
    connector_id: UUID,
    ctx: TenantContext = Depends(require_perm("datasource:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ConnectorTestResponse]:
    res = await connector_service.test_connector(
        session, tenant_id=ctx.tenant_id, connector_id=connector_id
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.post("/{connector_id}/trigger", response_model=ApiResponse[ConnectorRunResponse])
async def trigger_connector_endpoint(
    request: Request,
    connector_id: UUID,
    payload: ConnectorTriggerRequest | None = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: TenantContext = Depends(require_perm("import:execute")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ConnectorRunResponse]:
    idem = (idempotency_key or "").strip() or f"manual-{uuid4().hex}"
    run = await connector_service.trigger_connector_run(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        connector_id=connector_id,
        payload=payload or ConnectorTriggerRequest(),
        idempotency_key=idem,
    )
    return ApiResponse(data=run, trace_id=request.state.trace_id)


@router.get("/{connector_id}/runs", response_model=ApiResponse[PaginatedData[ConnectorRunResponse]])
async def list_connector_runs_endpoint(
    request: Request,
    connector_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    ctx: TenantContext = Depends(require_perm("import:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[ConnectorRunResponse]]:
    items, total = await connector_service.list_connector_runs(
        session,
        tenant_id=ctx.tenant_id,
        connector_id=connector_id,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(
        data=PaginatedData(items=items, total=total, page=page, page_size=page_size),
        trace_id=request.state.trace_id,
    )
