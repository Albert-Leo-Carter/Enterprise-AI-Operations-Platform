"""FastAPI router for `/api/v1/workflows/*` endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import WFIdentity, require_permission
from app.schemas.workflow import (
    WFCancelRequest,
    WFDefinitionCreateRequest,
    WFInstanceStartRequest,
    WFRecoverRequest,
)
from app.services import workflow_service

router = APIRouter(prefix="/api/v1/workflows", tags=["Workflow Engine"])


def _envelope(request: Request, data):
    return {"code": "OK", "message": "success", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/definitions", status_code=201)
async def create_workflow_definition(
    request: Request,
    payload: WFDefinitionCreateRequest,
    identity: WFIdentity = Depends(require_permission("wf:definition:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await workflow_service.create_definition(session, identity, payload)
    return _envelope(request, data)


@router.get("/definitions")
async def list_workflow_definitions(
    request: Request,
    workflow_code: str | None = Query(default=None),
    identity: WFIdentity = Depends(require_permission("wf:definition:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await workflow_service.list_definitions(session, identity, workflow_code=workflow_code)
    return _envelope(request, data)


@router.get("/definitions/{definition_id}")
async def get_workflow_definition(
    request: Request,
    definition_id: UUID,
    identity: WFIdentity = Depends(require_permission("wf:definition:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await workflow_service.get_definition(session, identity, definition_id)
    return _envelope(request, data)


@router.post("/instances", status_code=201)
async def start_workflow_instance(
    request: Request,
    payload: WFInstanceStartRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: WFIdentity = Depends(require_permission("wf:instance:execute")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await workflow_service.start_instance(
        session, identity, payload, idempotency_key_header=idempotency_key
    )
    return _envelope(request, data)


@router.get("/instances")
async def list_workflow_instances(
    request: Request,
    status: str | None = Query(default=None),
    workflow_code: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    identity: WFIdentity = Depends(require_permission("wf:instance:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await workflow_service.list_instances(
        session, identity, status=status, workflow_code=workflow_code, limit=limit
    )
    return _envelope(request, data)


@router.get("/instances/{instance_id}")
async def get_workflow_instance(
    request: Request,
    instance_id: UUID,
    identity: WFIdentity = Depends(require_permission("wf:instance:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await workflow_service.get_instance_detail(session, identity, instance_id)
    return _envelope(request, data)


@router.post("/instances/{instance_id}/recover")
async def recover_workflow_instance(
    request: Request,
    instance_id: UUID,
    payload: WFRecoverRequest,
    identity: WFIdentity = Depends(require_permission("wf:instance:recover")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await workflow_service.recover_instance(
        session,
        identity,
        instance_id,
        worker_id=payload.worker_id,
        resume_context_patch=payload.resume_context_patch,
    )
    return _envelope(request, data)


@router.post("/instances/{instance_id}/cancel")
async def cancel_workflow_instance(
    request: Request,
    instance_id: UUID,
    payload: WFCancelRequest,
    identity: WFIdentity = Depends(require_permission("wf:instance:execute")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await workflow_service.cancel_instance(session, identity, instance_id, reason=payload.reason)
    return _envelope(request, data)
