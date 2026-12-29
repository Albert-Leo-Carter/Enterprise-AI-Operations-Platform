"""FastAPI router for `data/lineage/` (`/api/v1/data/lineage/*`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import DataIdentity, require_permission
from lineage import service
from lineage.schemas import LineageEdgeCreateRequest, LineageNodeCreateRequest

router = APIRouter(prefix="/api/v1/data/lineage", tags=["Data Lineage"])


@router.post("/nodes")
async def register_node(
    req: LineageNodeCreateRequest,
    identity: DataIdentity = Depends(require_permission("data:lineage:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.register_node(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.post("/edges")
async def register_edge(
    req: LineageEdgeCreateRequest,
    identity: DataIdentity = Depends(require_permission("data:lineage:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.register_edge(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/nodes/{node_id}/impact")
async def query_impact_analysis(
    node_id: UUID,
    max_depth: int = Query(default=10, ge=1, le=32),
    identity: DataIdentity = Depends(require_permission("data:lineage:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.analyze_lineage(session, identity, node_id=node_id, direction="downstream", max_depth=max_depth)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/nodes/{node_id}/provenance")
async def query_provenance(
    node_id: UUID,
    max_depth: int = Query(default=10, ge=1, le=32),
    identity: DataIdentity = Depends(require_permission("data:lineage:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.analyze_lineage(session, identity, node_id=node_id, direction="upstream", max_depth=max_depth)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}
