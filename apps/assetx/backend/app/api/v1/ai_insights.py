"""API v1 Router: AI Asset Utilization & Residual Value Insights (`/api/v1/assetx/ai-insights`)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import AssetXIdentity, require_permission
from app.schemas.ai_insights import AIInsightCreateRequest
from app.services import ai_insight_service

router = APIRouter(prefix="/api/v1/assetx/ai-insights", tags=["AI Insights"])


@router.post("", status_code=201)
async def create_ai_insight(
    payload: AIInsightCreateRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:ai:analyze")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await ai_insight_service.create_ai_insight(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("")
async def list_ai_insights(
    target_type: str | None = Query(default=None),
    utilization_rating: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: AssetXIdentity = Depends(require_permission("assetx:ai:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await ai_insight_service.list_ai_insights(
        session,
        identity,
        target_type=target_type,
        utilization_rating=utilization_rating,
        limit=limit,
    )
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
