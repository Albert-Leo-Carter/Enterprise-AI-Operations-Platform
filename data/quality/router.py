"""FastAPI router for `data/quality/` (`/api/v1/data/quality/*`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import DataIdentity, require_permission
from quality import service
from quality.schemas import QualityProfileExecuteRequest, QualityRuleCreateRequest

router = APIRouter(prefix="/api/v1/data/quality", tags=["Data Quality"])


@router.post("/rules")
async def create_quality_rule(
    req: QualityRuleCreateRequest,
    identity: DataIdentity = Depends(require_permission("data:quality:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.create_quality_rule(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/rules")
async def list_quality_rules(
    asset_qualified_name: str | None = Query(default=None),
    identity: DataIdentity = Depends(require_permission("data:quality:read")),
    session: AsyncSession = Depends(get_db_session),
):
    items = await service.list_quality_rules(session, identity, asset_qualified_name=asset_qualified_name)
    return {"code": "OK", "data": [i.model_dump(mode="json") for i in items], "trace_id": identity.trace_id}


@router.post("/evaluate")
async def execute_quality_profile(
    req: QualityProfileExecuteRequest,
    identity: DataIdentity = Depends(require_permission("data:quality:execute")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.execute_quality_profile(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/runs")
async def list_quality_runs(
    asset_qualified_name: str | None = Query(default=None),
    identity: DataIdentity = Depends(require_permission("data:quality:read")),
    session: AsyncSession = Depends(get_db_session),
):
    items = await service.list_quality_runs(session, identity, asset_qualified_name=asset_qualified_name)
    return {"code": "OK", "data": [i.model_dump(mode="json") for i in items], "trace_id": identity.trace_id}
