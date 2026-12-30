"""API routes for Domain 4: AI Industrial Fault Root-Cause Diagnostics (`/api/v1/indx/ai-diagnostics`)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import INDXIdentity, require_permission
from app.schemas.ai_diagnostics import AIDiagnosticCreateRequest
from app.services.ai_diagnostic_service import create_ai_diagnostic, list_ai_diagnostics

router = APIRouter(prefix="/api/v1/indx/ai-diagnostics", tags=["IndustrialX AI Diagnostics"])


@router.post("", status_code=201)
async def api_create_ai_diagnostic(
    payload: AIDiagnosticCreateRequest,
    identity: INDXIdentity = Depends(require_permission("indx:ai:diagnose")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await create_ai_diagnostic(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("")
async def api_list_ai_diagnostics(
    target_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: INDXIdentity = Depends(require_permission("indx:ai:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await list_ai_diagnostics(session, identity, target_type=target_type, severity=severity, limit=limit)
    return {"code": "OK", "data": {"items": items, "count": len(items)}, "trace_id": identity.trace_id}
