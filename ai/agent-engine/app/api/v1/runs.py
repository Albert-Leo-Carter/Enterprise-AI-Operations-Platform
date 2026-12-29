"""Agent Runs, Checkpoints, Events, Tool Call Audits, HITL Approvals & Observability endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import String, cast, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.errors import NotFoundError
from app.core.iam_auth import AgentIdentity, require_agent_permission
from app.core.rls import apply_async_agent_rls_context
from app.models.agent import AgentApproval, AgentCheckpoint, AgentRun, AgentRunEvent, AgentToolCall
from app.schemas.agent import ApiResponse, ApprovalReviewRequest, RunCreateRequest, RunResumeRequest
from app.services import run_service

router = APIRouter(prefix="/ai", tags=["Agent Runtime & Governance"])


def serialize_run(r: AgentRun, *, idempotent_reused: bool = False) -> dict[str, object]:
    return {
        "run_id": str(r.id),
        "id": str(r.id),
        "tenant_id": str(r.tenant_id),
        "agent_id": str(r.agent_id),
        "agent_code": r.agent_code,
        "agent_version": r.agent_version,
        "user_id": str(r.user_id),
        "application_id": r.application_id,
        "session_id": r.session_id,
        "trace_id": r.trace_id,
        "idempotency_key": r.idempotency_key,
        "idempotent_reused": idempotent_reused,
        "status": r.status,
        "input_payload": r.input_payload,
        "output_payload": r.output_payload,
        "error_code": r.error_code,
        "error_message": r.error_message,
        "current_node": r.current_node,
        "current_checkpoint_id": r.current_checkpoint_id,
        "step_count": r.step_count,
        "retry_count": r.retry_count,
        "max_steps": r.max_steps,
        "timeout_seconds": r.timeout_seconds,
        "worker_id": r.worker_id,
        "fencing_token": r.fencing_token,
        "total_input_tokens": r.total_input_tokens,
        "total_output_tokens": r.total_output_tokens,
        "total_tokens": r.total_tokens,
        "total_cost": f"{r.total_cost:.6f}",
        "currency": r.currency,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
    }


@router.get("/runs", response_model=ApiResponse[dict[str, object]])
async def list_runs(
    request: Request,
    agent_id: UUID | None = None,
    status: str | None = None,
    run_id: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    stmt = select(AgentRun).where(AgentRun.tenant_id == identity.tenant_id)
    count_stmt = select(func.count(AgentRun.id)).where(AgentRun.tenant_id == identity.tenant_id)
    if agent_id:
        stmt = stmt.where(AgentRun.agent_id == agent_id)
        count_stmt = count_stmt.where(AgentRun.agent_id == agent_id)
    if status:
        stmt = stmt.where(AgentRun.status == status.upper())
        count_stmt = count_stmt.where(AgentRun.status == status.upper())
    if run_id and run_id.strip():
        q = run_id.strip()
        try:
            exact_uuid = UUID(q)
            stmt = stmt.where(AgentRun.id == exact_uuid)
            count_stmt = count_stmt.where(AgentRun.id == exact_uuid)
        except ValueError:
            pattern = f"%{q}%"
            pattern_nodash = f"%{q.replace('-', '')}%"
            id_cond = or_(
                cast(AgentRun.id, String).ilike(pattern),
                cast(AgentRun.id, String).ilike(pattern_nodash),
            )
            stmt = stmt.where(id_cond)
            count_stmt = count_stmt.where(id_cond)
    total = int(await session.scalar(count_stmt) or 0)
    rows = (
        await session.scalars(stmt.order_by(desc(AgentRun.created_at)).offset((page - 1) * page_size).limit(page_size))
    ).all()
    return ApiResponse(
        data={"items": [serialize_run(r) for r in rows], "total": total, "page": page, "page_size": page_size},
        trace_id=request.state.trace_id,
    )


@router.post("/runs", response_model=ApiResponse[dict[str, object]])
async def create_agent_run(
    request: Request,
    payload: RunCreateRequest,
    idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:run")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    idem_key = payload.idempotency_key or idempotency_header
    run, reused = await run_service.create_run(
        session,
        identity=identity,
        agent_id=payload.agent_id,
        agent_code=payload.agent_code,
        prompt=payload.prompt,
        input_data=payload.input_data,
        session_id=payload.session_id,
        idempotency_key=idem_key,
        auto_start=payload.auto_start,
        timeout_seconds=payload.timeout_seconds,
        max_steps=payload.max_steps,
    )
    return ApiResponse(data=serialize_run(run, idempotent_reused=reused), trace_id=request.state.trace_id)


@router.get("/runs/{run_id}", response_model=ApiResponse[dict[str, object]])
async def get_run_detail(
    request: Request,
    run_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    run = await session.scalar(select(AgentRun).where(AgentRun.tenant_id == identity.tenant_id, AgentRun.id == run_id))
    if not run:
        raise NotFoundError("Agent run not found")
    return ApiResponse(data=serialize_run(run), trace_id=request.state.trace_id)


@router.post("/runs/{run_id}/start", response_model=ApiResponse[dict[str, object]])
async def start_ready_run(
    request: Request,
    run_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:run")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    run = await run_service.execute_run(session, identity=identity, run_id=run_id)
    return ApiResponse(data=serialize_run(run), trace_id=request.state.trace_id)


@router.post("/runs/{run_id}/pause", response_model=ApiResponse[dict[str, object]])
async def pause_agent_run(
    request: Request,
    run_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:run")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    run = await run_service.pause_run(session, identity=identity, run_id=run_id)
    return ApiResponse(data=serialize_run(run), trace_id=request.state.trace_id)


@router.post("/runs/{run_id}/resume", response_model=ApiResponse[dict[str, object]])
async def resume_agent_run(
    request: Request,
    run_id: UUID,
    payload: RunResumeRequest | None = None,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:run")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    run = await run_service.resume_run(
        session,
        identity=identity,
        run_id=run_id,
        checkpoint_id=payload.checkpoint_id if payload else None,
    )
    return ApiResponse(data=serialize_run(run), trace_id=request.state.trace_id)


@router.post("/runs/{run_id}/cancel", response_model=ApiResponse[dict[str, object]])
async def cancel_agent_run(
    request: Request,
    run_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:run")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    run = await run_service.cancel_run(session, identity=identity, run_id=run_id)
    return ApiResponse(data=serialize_run(run), trace_id=request.state.trace_id)


@router.post("/runs/recover-stale", response_model=ApiResponse[dict[str, object]])
async def recover_stale_worker_runs(
    request: Request,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    recovered = await run_service.recover_stale_runs(session, identity=identity)
    return ApiResponse(
        data={"recovered_count": len(recovered), "runs": [serialize_run(r) for r in recovered]},
        trace_id=request.state.trace_id,
    )


@router.get("/runs/{run_id}/events", response_model=ApiResponse[list[dict[str, object]]])
async def get_run_events(
    request: Request,
    run_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AgentRunEvent)
            .where(AgentRunEvent.tenant_id == identity.tenant_id, AgentRunEvent.run_id == run_id)
            .order_by(AgentRunEvent.created_at.asc())
        )
    ).all()
    return ApiResponse(
        data=[
            {
                "id": str(e.id),
                "run_id": str(e.run_id),
                "trace_id": e.trace_id,
                "event_type": e.event_type,
                "node_name": e.node_name,
                "step_number": e.step_number,
                "checkpoint_id": e.checkpoint_id,
                "status": e.status,
                "latency_ms": e.latency_ms,
                "tokens": e.tokens,
                "payload": e.payload,
                "error_message": e.error_message,
                "created_at": e.created_at.isoformat(),
            }
            for e in rows
        ],
        trace_id=request.state.trace_id,
    )


@router.get("/runs/{run_id}/checkpoints", response_model=ApiResponse[list[dict[str, object]]])
async def get_run_checkpoints(
    request: Request,
    run_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AgentCheckpoint)
            .where(AgentCheckpoint.tenant_id == identity.tenant_id, AgentCheckpoint.run_id == run_id)
            .order_by(AgentCheckpoint.created_at.asc())
        )
    ).all()
    return ApiResponse(
        data=[
            {
                "id": str(c.id),
                "run_id": str(c.run_id),
                "checkpoint_id": c.checkpoint_id,
                "parent_checkpoint_id": c.parent_checkpoint_id,
                "node_name": c.node_name,
                "step_number": c.step_number,
                "checkpoint_type": c.checkpoint_type,
                "state_summary": c.state_summary,
                "pending_writes_count": len(c.pending_writes or []),
                "created_at": c.created_at.isoformat(),
            }
            for c in rows
        ],
        trace_id=request.state.trace_id,
    )


@router.get("/runs/{run_id}/tool-calls", response_model=ApiResponse[list[dict[str, object]]])
async def get_run_tool_calls(
    request: Request,
    run_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AgentToolCall)
            .where(AgentToolCall.tenant_id == identity.tenant_id, AgentToolCall.run_id == run_id)
            .order_by(AgentToolCall.created_at.asc())
        )
    ).all()
    return ApiResponse(
        data=[
            {
                "id": str(t.id),
                "run_id": str(t.run_id),
                "tool_id": str(t.tool_id) if t.tool_id else None,
                "tool_name": t.tool_name,
                "tool_type": t.tool_type,
                "user_id": str(t.user_id),
                "trace_id": t.trace_id,
                "step_number": t.step_number,
                "input_args": t.input_args,
                "output_summary": t.output_summary,
                "status": t.status,
                "approval_id": str(t.approval_id) if t.approval_id else None,
                "duration_ms": t.duration_ms,
                "error_message": t.error_message,
                "created_at": t.created_at.isoformat(),
            }
            for t in rows
        ],
        trace_id=request.state.trace_id,
    )


@router.get("/runs/{run_id}/graph", response_model=ApiResponse[dict[str, object]])
async def get_run_graph_topology(
    request: Request,
    run_id: UUID,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    graph = await run_service.build_single_agent_graph_snapshot(session, tenant_id=identity.tenant_id, run_id=run_id)
    return ApiResponse(data=graph, trace_id=request.state.trace_id)


@router.get("/approvals", response_model=ApiResponse[list[dict[str, object]]])
async def list_approvals(
    request: Request,
    status: str | None = None,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    stmt = select(AgentApproval).where(AgentApproval.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(AgentApproval.status == status.upper())
    rows = (await session.scalars(stmt.order_by(desc(AgentApproval.created_at)))).all()
    return ApiResponse(
        data=[
            {
                "id": str(a.id),
                "run_id": str(a.run_id),
                "agent_id": str(a.agent_id),
                "checkpoint_id": a.checkpoint_id,
                "node_name": a.node_name,
                "tool_name": a.tool_name,
                "risk_level": a.risk_level,
                "proposed_action": a.proposed_action,
                "reason": a.reason,
                "status": a.status,
                "requested_by": str(a.requested_by),
                "reviewed_by": str(a.reviewed_by) if a.reviewed_by else None,
                "review_comment": a.review_comment,
                "reviewed_at": a.reviewed_at.isoformat() if a.reviewed_at else None,
                "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ],
        trace_id=request.state.trace_id,
    )


@router.post("/approvals/{approval_id}/review", response_model=ApiResponse[dict[str, object]])
async def review_hitl_approval(
    request: Request,
    approval_id: UUID,
    payload: ApprovalReviewRequest,
    identity: AgentIdentity = Depends(require_agent_permission("ai:approval:review")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    ap, run = await run_service.review_approval(
        session,
        identity=identity,
        approval_id=approval_id,
        decision=payload.decision,
        comment=payload.comment,
        auto_resume=payload.auto_resume,
    )
    return ApiResponse(
        data={
            "approval": {
                "id": str(ap.id),
                "status": ap.status,
                "reviewed_by": str(ap.reviewed_by),
                "review_comment": ap.review_comment,
                "reviewed_at": ap.reviewed_at.isoformat() if ap.reviewed_at else None,
            },
            "run": serialize_run(run),
        },
        trace_id=request.state.trace_id,
    )


@router.get("/agent-observability/summary", response_model=ApiResponse[dict[str, object]])
async def get_observability_summary(
    request: Request,
    identity: AgentIdentity = Depends(require_agent_permission("ai:agent:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    summary = await run_service.get_agent_observability_summary(session, tenant_id=identity.tenant_id)
    return ApiResponse(data=summary, trace_id=request.state.trace_id)
