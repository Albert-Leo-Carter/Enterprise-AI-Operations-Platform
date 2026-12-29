"""Domain 3 API routes: Risk Cases, Alerts, Receipt Verification & Group Approval (`/api/v1/finx/cases`, `/alerts`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import FINXIdentity, require_permission
from app.schemas.cases import (
    CaseApprovalDecisionRequest,
    CaseAttachReceiptRequest,
    CaseCloseRequest,
    CaseReleaseRequest,
)
from app.services.case_service import (
    acknowledge_alert,
    attach_case_receipt,
    close_case,
    decide_case_approval,
    get_case,
    list_alerts,
    list_cases,
    request_case_release_approval,
)

router = APIRouter(prefix="/api/v1/finx", tags=["Risk Cases & Alerts"])


@router.get("/alerts")
async def api_list_alerts(
    request: Request,
    status: str | None = Query(default=None),
    identity: FINXIdentity = Depends(require_permission("finx:alert:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await list_alerts(session, identity, status=status)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/alerts/{alert_id}/acknowledge")
async def api_acknowledge_alert(
    alert_id: UUID,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:alert:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await acknowledge_alert(session, identity, alert_id)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("/cases")
async def api_list_cases(
    request: Request,
    status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    identity: FINXIdentity = Depends(require_permission("finx:case:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await list_cases(session, identity, status=status, severity=severity)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("/cases/{case_id}")
async def api_get_case(
    case_id: UUID,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:case:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await get_case(session, identity, case_id)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/cases/{case_id}/attach-receipt")
async def api_attach_case_receipt(
    case_id: UUID,
    payload: CaseAttachReceiptRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:case:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await attach_case_receipt(session, identity, case_id, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/cases/{case_id}/request-release")
async def api_request_case_release(
    case_id: UUID,
    payload: CaseReleaseRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:case:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await request_case_release_approval(session, identity, case_id, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/cases/{case_id}/approval-decision")
async def api_decide_case_approval(
    case_id: UUID,
    payload: CaseApprovalDecisionRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:case:approve")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await decide_case_approval(session, identity, case_id, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/cases/{case_id}/close")
async def api_close_case(
    case_id: UUID,
    payload: CaseCloseRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:case:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await close_case(session, identity, case_id, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}
