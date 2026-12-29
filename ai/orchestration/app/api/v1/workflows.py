"""Workflow definition CRUD endpoints (`/api/v1/ai/orchestrations/workflows`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import OrchIdentity, require_orch_permission
from app.schemas.orchestration import (
    ApiResponse,
    WorkflowCreateRequest,
    WorkflowResponse,
    WorkflowUpdateRequest,
)
from app.services.orchestration_service import OrchestrationService

router = APIRouter(prefix="/api/v1/ai/orchestrations/workflows", tags=["Orchestration Workflows"])


@router.get("", response_model=ApiResponse[list[WorkflowResponse]])
async def list_workflows(
    status: str | None = Query(default=None),
    identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
    session: AsyncSession = Depends(get_db_session),
):
    svc = OrchestrationService()
    data = await svc.list_workflows(session, identity, status=status)
    return ApiResponse(data=data, trace_id=identity.trace_id)


@router.post("", response_model=ApiResponse[WorkflowResponse], status_code=201)
async def create_workflow(
    req: WorkflowCreateRequest,
    identity: OrchIdentity = Depends(require_orch_permission("ai:orch:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    svc = OrchestrationService()
    data = await svc.create_workflow(session, identity, req)
    return ApiResponse(data=data, trace_id=identity.trace_id)


@router.get("/{workflow_id}", response_model=ApiResponse[WorkflowResponse])
async def get_workflow(
    workflow_id: UUID,
    identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
    session: AsyncSession = Depends(get_db_session),
):
    svc = OrchestrationService()
    data = await svc.get_workflow(session, identity, workflow_id)
    return ApiResponse(data=data, trace_id=identity.trace_id)


@router.patch("/{workflow_id}", response_model=ApiResponse[WorkflowResponse])
async def update_workflow(
    workflow_id: UUID,
    req: WorkflowUpdateRequest,
    identity: OrchIdentity = Depends(require_orch_permission("ai:orch:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    svc = OrchestrationService()
    data = await svc.update_workflow(session, identity, workflow_id, req)
    return ApiResponse(data=data, trace_id=identity.trace_id)
