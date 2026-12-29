"""FastAPI router for `/api/v1/approvals/*` endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import WFIdentity, require_permission

from approval_engine import service as approval_service
from approval_engine.schemas import (
    ApprDecisionRequest,
    ApprDelegateRequest,
    ApprRequestCreateRequest,
    ApprTemplateCreateRequest,
)

router = APIRouter(prefix="/api/v1/approvals", tags=["Multi-Level Approval Center"])


def _envelope(request: Request, data):
    return {"code": "OK", "message": "success", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/templates", status_code=201)
async def create_approval_template(
    request: Request,
    payload: ApprTemplateCreateRequest,
    identity: WFIdentity = Depends(require_permission("appr:template:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await approval_service.create_template(session, identity, payload)
    return _envelope(request, data)


@router.get("/templates")
async def list_approval_templates(
    request: Request,
    source_app: str | None = Query(default=None),
    identity: WFIdentity = Depends(require_permission("appr:template:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await approval_service.list_templates(session, identity, source_app=source_app)
    return _envelope(request, data)


@router.post("/requests", status_code=201)
async def create_approval_request(
    request: Request,
    payload: ApprRequestCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: WFIdentity = Depends(require_permission("appr:request:create")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await approval_service.create_approval_request(
        session, identity, payload, idempotency_key_header=idempotency_key
    )
    return _envelope(request, data)


@router.get("/requests")
async def list_approval_requests(
    request: Request,
    status: str | None = Query(default=None),
    source_app: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    identity: WFIdentity = Depends(require_permission("appr:request:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await approval_service.list_approval_requests(
        session, identity, status=status, source_app=source_app, limit=limit
    )
    return _envelope(request, data)


@router.get("/requests/{request_id}")
async def get_approval_request(
    request: Request,
    request_id: UUID,
    identity: WFIdentity = Depends(require_permission("appr:request:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await approval_service.get_approval_request_detail(session, identity, request_id)
    return _envelope(request, data)


@router.post("/requests/{request_id}/decisions")
async def decide_approval_request(
    request: Request,
    request_id: UUID,
    payload: ApprDecisionRequest,
    identity: WFIdentity = Depends(require_permission("appr:request:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await approval_service.decide_approval_request(session, identity, request_id, payload)
    return _envelope(request, data)


@router.post("/requests/{request_id}/delegate")
async def delegate_approval_request(
    request: Request,
    request_id: UUID,
    payload: ApprDelegateRequest,
    identity: WFIdentity = Depends(require_permission("appr:request:delegate")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await approval_service.delegate_approval_task(session, identity, request_id, payload)
    return _envelope(request, data)
