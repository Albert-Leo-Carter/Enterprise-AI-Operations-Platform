"""Router for Domain 4: Supply Chain Risk & AI Attribution Analysis (`/api/v1/scx/risk-assessments`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import SCXIdentity, require_permission
from app.schemas.risk import RiskAssessmentCreateRequest
from app.services import risk_service

router = APIRouter(prefix="/api/v1/scx/risk-assessments", tags=["SupplyChainX Risk & AI Analysis"])


def _envelope(request: Request, data):
    return {"code": "OK", "message": "success", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("", status_code=201)
async def create_risk_assessment(
    request: Request,
    payload: RiskAssessmentCreateRequest,
    identity: SCXIdentity = Depends(require_permission("scx:risk:analyze")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await risk_service.create_risk_assessment(session, identity, payload)
    return _envelope(request, data)


@router.get("")
async def list_risk_assessments(
    request: Request,
    target_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: SCXIdentity = Depends(require_permission("scx:risk:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await risk_service.list_risk_assessments(
        session, identity, target_type=target_type, severity=severity, limit=limit
    )
    return _envelope(request, data)
