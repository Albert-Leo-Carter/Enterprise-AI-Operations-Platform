"""Multi-Agent Orchestration Runs, HITL Plan Approval, Recovery, Graph & SSE endpoints.

Mounted at both `/api/v1/ai/orchestrations/runs` and `/api/v1/ai/multi-agent-runs`.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import OrchIdentity, require_orch_permission
from app.schemas.orchestration import (
    ApiResponse,
    OrchA2AMessageResponse,
    OrchCheckpointResponse,
    OrchRunCreateRequest,
    OrchRunEventResponse,
    OrchRunResponse,
    OrchRunResumeRequest,
    OrchRunsPageResponse,
    OrchSubtaskResponse,
    PlanApprovalReviewRequest,
)
from app.services.orchestration_service import OrchestrationService


def _build_runs_router(prefix: str, tag: str) -> APIRouter:
    r = APIRouter(prefix=prefix, tags=[tag])

    @r.get("", response_model=ApiResponse[OrchRunsPageResponse])
    async def list_runs(
        workflow_id: UUID | None = Query(default=None),
        status: str | None = Query(default=None),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.list_runs(session, identity, workflow_id=workflow_id, status=status, page=page, page_size=page_size)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.post("", response_model=ApiResponse[OrchRunResponse], status_code=201)
    async def create_run(
        req: OrchRunCreateRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:run")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.create_and_maybe_execute_run(
            session, identity, req, header_idempotency_key=idempotency_key
        )
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.post("/recover-stale", response_model=ApiResponse[dict[str, Any]])
    async def recover_stale_runs(
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:manage")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.recover_stale_runs(session, identity)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.get("/{run_id}", response_model=ApiResponse[OrchRunResponse])
    async def get_run(
        run_id: UUID,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.get_run(session, identity, run_id)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.post("/{run_id}/resume", response_model=ApiResponse[OrchRunResponse])
    async def resume_run(
        run_id: UUID,
        _req: OrchRunResumeRequest | None = None,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:run")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.resume_run(session, identity, run_id)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.post("/{run_id}/cancel", response_model=ApiResponse[OrchRunResponse])
    async def cancel_run(
        run_id: UUID,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:run")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.cancel_run(session, identity, run_id)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.post("/{run_id}/plan-approval", response_model=ApiResponse[OrchRunResponse])
    async def review_plan_approval(
        run_id: UUID,
        req: PlanApprovalReviewRequest,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:approve")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.review_plan_approval(session, identity, run_id, req)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.get("/{run_id}/graph", response_model=ApiResponse[dict[str, Any]])
    async def get_run_graph(
        run_id: UUID,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.get_graph_snapshot(session, identity, run_id)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.get("/{run_id}/subtasks", response_model=ApiResponse[list[OrchSubtaskResponse]])
    async def list_run_subtasks(
        run_id: UUID,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.list_subtasks(session, identity, run_id)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.get("/{run_id}/messages", response_model=ApiResponse[list[OrchA2AMessageResponse]])
    async def list_run_messages(
        run_id: UUID,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.list_a2a_messages(session, identity, run_id)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.get("/{run_id}/checkpoints", response_model=ApiResponse[list[OrchCheckpointResponse]])
    async def list_run_checkpoints(
        run_id: UUID,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.list_checkpoints(session, identity, run_id)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.get("/{run_id}/events", response_model=ApiResponse[list[OrchRunEventResponse]])
    async def list_run_events(
        run_id: UUID,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
        session: AsyncSession = Depends(get_db_session),
    ):
        svc = OrchestrationService()
        data = await svc.list_events(session, identity, run_id)
        return ApiResponse(data=data, trace_id=identity.trace_id)

    @r.get("/{run_id}/stream")
    async def stream_run_events(
        run_id: UUID,
        identity: OrchIdentity = Depends(require_orch_permission("ai:orch:read")),
    ):
        svc = OrchestrationService()
        return StreamingResponse(
            svc.stream_run_events_sse(identity, run_id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return r


router = APIRouter()
router.include_router(_build_runs_router("/api/v1/ai/orchestrations/runs", "Orchestration Runs"))
router.include_router(_build_runs_router("/api/v1/ai/multi-agent-runs", "Multi-Agent Runs"))
