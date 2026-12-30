"""Domain 4 API routes: AI Financial Risk Assessment & Compliance Report (`/api/v1/finx/ai-assessments`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import FINXIdentity, require_permission
from app.schemas.ai_assessments import AIAssessmentCreateRequest
from app.services.ai_assessment_service import create_ai_assessment, list_ai_assessments

router = APIRouter(prefix="/api/v1/finx/ai-assessments", tags=["AI Risk Assessments"])


@router.post("", status_code=201)
async def api_create_ai_assessment(
    payload: AIAssessmentCreateRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:ai:analyze")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await create_ai_assessment(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("")
async def api_list_ai_assessments(
    request: Request,
    target_type: str | None = Query(default=None),
    compliance_status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: FINXIdentity = Depends(require_permission("finx:ai:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await list_ai_assessments(
        session, identity, target_type=target_type, compliance_status=compliance_status, limit=limit
    )
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}
