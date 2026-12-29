"""FastAPI router for `data/integration/` (`/api/v1/data/integrations/*`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import DataIdentity, require_permission
from integration import service
from integration.schemas import ConnectorCreateRequest, SyncExecuteRequest

router = APIRouter(prefix="/api/v1/data/integrations", tags=["Data Integration"])


@router.post("/connectors")
async def create_connector(
    req: ConnectorCreateRequest,
    identity: DataIdentity = Depends(require_permission("data:integration:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.register_connector(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/connectors")
async def list_connectors(
    connector_type: str | None = Query(default=None),
    identity: DataIdentity = Depends(require_permission("data:integration:read")),
    session: AsyncSession = Depends(get_db_session),
):
    items = await service.list_connectors(session, identity, connector_type=connector_type)
    return {"code": "OK", "data": [i.model_dump(mode="json") for i in items], "trace_id": identity.trace_id}


@router.get("/connectors/{connector_id}")
async def get_connector(
    connector_id: UUID,
    identity: DataIdentity = Depends(require_permission("data:integration:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.get_connector(session, identity, connector_id)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.post("/connectors/{connector_id}/sync")
async def trigger_sync(
    connector_id: UUID,
    req: SyncExecuteRequest,
    identity: DataIdentity = Depends(require_permission("data:integration:execute")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.execute_sync_job(session, identity, connector_id, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/sync-runs")
async def list_sync_runs(
    connector_id: UUID | None = Query(default=None),
    identity: DataIdentity = Depends(require_permission("data:integration:read")),
    session: AsyncSession = Depends(get_db_session),
):
    items = await service.list_sync_runs(session, identity, connector_id=connector_id)
    return {"code": "OK", "data": [i.model_dump(mode="json") for i in items], "trace_id": identity.trace_id}
