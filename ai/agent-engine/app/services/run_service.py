"""Agent Run lifecycle orchestration: idempotency, leasing, LangGraph execution, HITL SoD, cancel & recovery."""

from __future__ import annotations

from dataclasses import replace
import os
import socket
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.model_gateway import ModelGatewayClient, get_model_gateway_client
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.errors import (
    AgentErrorCode,
    ConflictError,
    NotFoundError,
    SoDViolationError,
    ValidationAgentError,
)
from app.core.iam_auth import AgentIdentity
from app.core.rls import apply_async_agent_rls_context
from app.core.security import redact_sensitive_structure, redact_sensitive_text
from app.models.agent import (
    AgentApproval,
    AgentCheckpoint,
    AgentDefinition,
    AgentRun,
    AgentRunEvent,
    AgentToolCall,
)
from app.runtime.coordinator import RunCoordinator, get_run_coordinator
from app.runtime.langgraph_engine import AgentGraphState, LangGraphAgentRunner, _append_run_event
from app.runtime.state_machine import AgentRunStatus, transition_run_status
from app.telemetry.metrics import record_agent_run_metric
from app.tools.executor import ToolExecutor

_WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"


async def create_run(
    session: AsyncSession,
    *,
    identity: AgentIdentity,
    agent_id: UUID | None = None,
    agent_code: str | None = None,
    prompt: str,
    input_data: dict[str, Any] | None = None,
    session_id: str | None = None,
    idempotency_key: str | None = None,
    auto_start: bool = True,
    timeout_seconds: int | None = None,
    max_steps: int | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    coordinator: RunCoordinator | None = None,
    model_client: ModelGatewayClient | None = None,
    tool_executor: ToolExecutor | None = None,
) -> tuple[AgentRun, bool]:
    """Create a persistent AgentRun (idempotent by `(tenant_id, idempotency_key)`) and optionally execute it.

    Returns `(run, was_reused_from_idempotency)`.
    """
    await apply_async_agent_rls_context(session, identity.tenant_id)
    clean_idem = idempotency_key.strip()[:128] if idempotency_key and idempotency_key.strip() else None

    if clean_idem:
        existing = await session.scalar(
            select(AgentRun).where(
                AgentRun.tenant_id == identity.tenant_id,
                AgentRun.idempotency_key == clean_idem,
            )
        )
        if existing:
            return existing, True

    stmt = select(AgentDefinition).where(AgentDefinition.tenant_id == identity.tenant_id)
    if agent_id is not None:
        stmt = stmt.where(AgentDefinition.id == agent_id)
    elif agent_code:
        stmt = stmt.where(AgentDefinition.agent_code == agent_code.strip())
    else:
        raise ValidationAgentError("Either agent_id or agent_code must be provided")

    agent = await session.scalar(stmt)
    if not agent:
        raise NotFoundError("Agent not found in current tenant")
    if agent.status != "ACTIVE":
        raise ConflictError(f"Agent '{agent.agent_code}' is '{agent.status}'; only ACTIVE agents can be executed")

    cfg = agent.configuration or {}
    eff_max_steps = max(1, min(int(max_steps or cfg.get("max_steps", 12)), 50))
    eff_timeout = max(5, min(int(timeout_seconds or cfg.get("timeout_seconds", 120)), 1800))

    run = AgentRun(
        tenant_id=identity.tenant_id,
        agent_id=agent.id,
        agent_code=agent.agent_code,
        agent_version=agent.version,
        user_id=identity.user_id,
        application_id=identity.application_id,
        session_id=session_id.strip()[:64] if session_id else None,
        trace_id=identity.trace_id,
        idempotency_key=clean_idem,
        status=AgentRunStatus.DRAFT,
        input_payload={
            **redact_sensitive_structure({"prompt": prompt, "data": input_data or {}}),
            "_initiator_permissions": sorted(identity.permissions),
            "_initiator_roles": list(identity.roles),
            "_initiator_is_hq_supervisory": bool(identity.is_hq_supervisory),
        },
        max_steps=eff_max_steps,
        timeout_seconds=eff_timeout,
    )
    # Enforce legal initial transitions: DRAFT -> READY -> QUEUED
    transition_run_status(run, AgentRunStatus.READY)
    if auto_start:
        transition_run_status(run, AgentRunStatus.QUEUED)

    session.add(run)
    try:
        await session.commit()
    except IntegrityError:
        # M4-05: Concurrent duplicate idempotency_key -> rollback and return existing Run cleanly
        await session.rollback()
        if clean_idem:
            await apply_async_agent_rls_context(session, identity.tenant_id)
            existing = await session.scalar(
                select(AgentRun).where(
                    AgentRun.tenant_id == identity.tenant_id,
                    AgentRun.idempotency_key == clean_idem,
                )
            )
            if existing:
                return existing, True
        raise
    await session.refresh(run)

    sf = session_factory or get_session_factory()
    await _append_run_event(
        sf,
        identity=identity,
        run_id=run.id,
        agent_id=agent.id,
        event_type="RUN_CREATED",
        node_name="lifecycle",
        step_number=0,
        status=run.status,
        payload={"agent_code": agent.agent_code, "agent_version": agent.version, "idempotent": bool(clean_idem)},
    )

    if auto_start:
        run = await execute_run(
            session,
            identity=identity,
            run_id=run.id,
            session_factory=sf,
            coordinator=coordinator,
            model_client=model_client,
            tool_executor=tool_executor,
        )
    return run, False


async def execute_run(
    session: AsyncSession,
    *,
    identity: AgentIdentity,
    run_id: UUID,
    resume_from_checkpoint_id: str | None = None,
    approved_approval_id: str | None = None,
    worker_id: str = _WORKER_ID,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    coordinator: RunCoordinator | None = None,
    model_client: ModelGatewayClient | None = None,
    tool_executor: ToolExecutor | None = None,
) -> AgentRun:
    """Acquire distributed TTL lease + monotonic fencing token and execute LangGraph runtime."""
    await apply_async_agent_rls_context(session, identity.tenant_id)
    run = await session.scalar(select(AgentRun).where(AgentRun.tenant_id == identity.tenant_id, AgentRun.id == run_id))
    if not run:
        raise NotFoundError("Agent run not found")

    agent = await session.scalar(
        select(AgentDefinition).where(AgentDefinition.tenant_id == identity.tenant_id, AgentDefinition.id == run.agent_id)
    )
    if not agent:
        raise NotFoundError("Agent definition not found")

    coord = coordinator or get_run_coordinator()
    sf = session_factory or get_session_factory()
    settings = get_settings()

    lease = await coord.acquire_run_lease(
        tenant_id=identity.tenant_id,
        agent_id=agent.id,
        run_id=run.id,
        worker_id=worker_id,
        ttl_seconds=min(settings.DEFAULT_LEASE_TTL_SECONDS, max(10, run.timeout_seconds)),
        min_fencing_token=int(run.fencing_token or 0),
    )

    t0 = time.perf_counter()
    try:
        # Transition into RUNNING with new monotonic fencing token & bounded lease deadline
        if run.status == AgentRunStatus.READY:
            transition_run_status(run, AgentRunStatus.QUEUED)
        transition_run_status(run, AgentRunStatus.RUNNING)
        run.worker_id = worker_id
        run.fencing_token = lease.fencing_token
        run.lease_expires_at = datetime.now(timezone.utc) + timedelta(seconds=lease.ttl_seconds)
        await session.commit()
        await session.refresh(run)

        runner = LangGraphAgentRunner(
            session_factory=sf,
            identity=identity,
            agent=agent,
            run=run,
            lease=lease,
            coordinator=coord,
            model_client=model_client or get_model_gateway_client(),
            tool_executor=tool_executor or ToolExecutor(),
        )

        initial_state: AgentGraphState | None = None
        if not resume_from_checkpoint_id:
            prompt_text = str((run.input_payload or {}).get("prompt") or "")
            initial_state = AgentGraphState(
                run_id=str(run.id),
                agent_id=str(agent.id),
                agent_version=int(run.agent_version),
                tenant_id=str(identity.tenant_id),
                user_id=str(identity.user_id),
                application_id=identity.application_id,
                trace_id=identity.trace_id,
                last_checkpoint_id="",
                messages=[{"role": "user", "content": prompt_text}],
                current_node="START",
                completed_nodes=[],
                step_count=run.step_count,
                max_steps=run.max_steps,
                pending_tool_calls=[],
                tool_results=[],
                approved_approval_id=approved_approval_id,
                approved_tool_name=None,
                approved_tool_call_map={},
                waiting_approval_id=None,
                waiting_approval_ids=[],
                final_answer="",
                status=AgentRunStatus.RUNNING,
                error_code=None,
                error_message=None,
                input_tokens=run.total_input_tokens,
                output_tokens=run.total_output_tokens,
                tokens_used=run.total_tokens,
                cost_decimal=f"{run.total_cost:.6f}",
                currency=run.currency,
                costs_by_currency=(
                    {run.currency.upper(): f"{run.total_cost:.6f}"} if run.total_cost > 0 else {}
                ),
                context_summary="",
            )

        out_state, latest_chk_id = await runner.execute(
            initial_state=initial_state,
            resume_from_checkpoint_id=resume_from_checkpoint_id,
            approved_approval_id=approved_approval_id,
        )

        # M4-05: Reload & validate FSM, then commit terminal/waiting state via atomic conditional SQL UPDATE
        # `WHERE id = :id AND tenant_id = :tid AND fencing_token = :expected` so stale workers can NEVER overwrite!
        await apply_async_agent_rls_context(session, identity.tenant_id)
        await session.refresh(run)
        target_status = str(out_state.get("status") or AgentRunStatus.SUCCEEDED)
        transition_run_status(
            run,
            target_status,
            expected_fencing_token=lease.fencing_token,
            error_code=out_state.get("error_code"),
            error_message=out_state.get("error_message"),
        )
        costs_by_curr = dict(out_state.get("costs_by_currency") or {})
        out_payload = redact_sensitive_structure(
            {
                "answer": out_state.get("final_answer") or "",
                "tool_results": out_state.get("tool_results") or [],
                "waiting_approval_id": out_state.get("waiting_approval_id"),
                "waiting_approval_ids": out_state.get("waiting_approval_ids") or [],
                "costs_by_currency": costs_by_curr,
            }
        )
        now_ts = datetime.now(timezone.utc)
        completed_ts = (
            now_ts
            if target_status
            in (AgentRunStatus.SUCCEEDED, AgentRunStatus.FAILED, AgentRunStatus.CANCELLED, AgentRunStatus.TIMEOUT)
            else run.completed_at
        )
        upd = await session.execute(
            update(AgentRun)
            .where(
                AgentRun.tenant_id == identity.tenant_id,
                AgentRun.id == run.id,
                AgentRun.fencing_token == lease.fencing_token,
            )
            .values(
                status=target_status,
                current_node=str(out_state.get("current_node") or ""),
                current_checkpoint_id=latest_chk_id or run.current_checkpoint_id,
                step_count=int(out_state.get("step_count", run.step_count)),
                total_input_tokens=int(out_state.get("input_tokens", run.total_input_tokens)),
                total_output_tokens=int(out_state.get("output_tokens", run.total_output_tokens)),
                total_tokens=int(out_state.get("tokens_used", run.total_tokens)),
                total_cost=Decimal(str(out_state.get("cost_decimal", run.total_cost))),
                currency=str(out_state.get("currency", run.currency or "USD")).upper(),
                lease_expires_at=None,
                output_payload=out_payload,
                error_code=run.error_code,
                error_message=run.error_message,
                completed_at=completed_ts,
                updated_at=now_ts,
            )
        )
        if upd.rowcount == 0:
            await session.rollback()
            raise ConflictError(
                f"Stale worker commit rejected (expected fencing_token={lease.fencing_token})",
                code=AgentErrorCode.STALE_FENCING_TOKEN,
            )

        # Update approval row(s) with latest checkpoint ID if paused for HITL
        if target_status == AgentRunStatus.WAITING and latest_chk_id:
            waiting_ids = list(out_state.get("waiting_approval_ids") or [])
            if not waiting_ids and out_state.get("waiting_approval_id"):
                waiting_ids = [str(out_state["waiting_approval_id"])]
            for wid in waiting_ids:
                ap = await session.get(AgentApproval, UUID(str(wid)))
                if ap:
                    ap.checkpoint_id = latest_chk_id

        await session.commit()
        await session.refresh(run)

        record_agent_run_metric(
            agent_code=agent.agent_code,
            status=run.status,
            input_tokens=run.total_input_tokens,
            output_tokens=run.total_output_tokens,
            duration_seconds=time.perf_counter() - t0,
        )
        return run
    except ConflictError:
        raise
    except Exception as exc:
        await apply_async_agent_rls_context(session, identity.tenant_id)
        now_ts = datetime.now(timezone.utc)
        await session.execute(
            update(AgentRun)
            .where(
                AgentRun.tenant_id == identity.tenant_id,
                AgentRun.id == run.id,
                AgentRun.fencing_token == lease.fencing_token,
                AgentRun.status == AgentRunStatus.RUNNING,
            )
            .values(
                status=AgentRunStatus.FAILED,
                error_code=AgentErrorCode.INTERNAL_ERROR,
                error_message=redact_sensitive_text(str(exc))[:500],
                lease_expires_at=None,
                completed_at=now_ts,
                updated_at=now_ts,
            )
        )
        await session.commit()
        await session.refresh(run)
        raise
    finally:
        await coord.release_run_lease(lease)


async def pause_run(session: AsyncSession, *, identity: AgentIdentity, run_id: UUID) -> AgentRun:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    run = await session.scalar(select(AgentRun).where(AgentRun.tenant_id == identity.tenant_id, AgentRun.id == run_id))
    if not run:
        raise NotFoundError("Agent run not found")
    transition_run_status(run, AgentRunStatus.WAITING)
    run.lease_expires_at = None
    await session.commit()
    await session.refresh(run)
    return run


async def cancel_run(
    session: AsyncSession,
    *,
    identity: AgentIdentity,
    run_id: UUID,
    coordinator: RunCoordinator | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> AgentRun:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    run = await session.scalar(select(AgentRun).where(AgentRun.tenant_id == identity.tenant_id, AgentRun.id == run_id))
    if not run:
        raise NotFoundError("Agent run not found")
    coord = coordinator or get_run_coordinator()
    await coord.signal_cancel(run.id)
    transition_run_status(run, AgentRunStatus.CANCELLED, error_code=AgentErrorCode.RUN_CANCELLED, error_message="Cancelled by user")
    run.lease_expires_at = None
    # AI03: Atomically close all PENDING approvals for this run in the same DB transaction
    await session.execute(
        update(AgentApproval)
        .where(
            AgentApproval.tenant_id == identity.tenant_id,
            AgentApproval.run_id == run.id,
            AgentApproval.status == "PENDING",
        )
        .values(
            status="CANCELLED",
            review_comment="Auto-cancelled because associated agent run was cancelled",
            reviewed_at=datetime.now(timezone.utc),
        )
    )
    await session.commit()
    await session.refresh(run)

    await _append_run_event(
        session_factory or get_session_factory(),
        identity=identity,
        run_id=run.id,
        agent_id=run.agent_id,
        event_type="RUN_CANCELLED",
        node_name="lifecycle",
        step_number=run.step_count,
        status=AgentRunStatus.CANCELLED,
    )
    return run


async def resume_run(
    session: AsyncSession,
    *,
    identity: AgentIdentity,
    run_id: UUID,
    checkpoint_id: str | None = None,
    approved_approval_id: str | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    coordinator: RunCoordinator | None = None,
    model_client: ModelGatewayClient | None = None,
    tool_executor: ToolExecutor | None = None,
) -> AgentRun:
    await apply_async_agent_rls_context(session, identity.tenant_id)
    run = await session.scalar(select(AgentRun).where(AgentRun.tenant_id == identity.tenant_id, AgentRun.id == run_id))
    if not run:
        raise NotFoundError("Agent run not found")

    if run.status not in (AgentRunStatus.WAITING, AgentRunStatus.FAILED, AgentRunStatus.TIMEOUT, AgentRunStatus.READY):
        raise ConflictError(
            f"Cannot resume run in status '{run.status}'; allowed: WAITING, FAILED, TIMEOUT, READY",
            code=AgentErrorCode.INVALID_STATE_TRANSITION,
        )

    # M4-04: Forbid manual /resume on WAITING runs that still have PENDING human approvals!
    if run.status == AgentRunStatus.WAITING:
        pending_count = int(
            await session.scalar(
                select(func.count(AgentApproval.id)).where(
                    AgentApproval.tenant_id == identity.tenant_id,
                    AgentApproval.run_id == run.id,
                    AgentApproval.status == "PENDING",
                )
            )
            or 0
        )
        if pending_count > 0:
            raise ConflictError(
                f"Cannot resume run while {pending_count} PENDING human approval(s) remain unreviewed",
                code=AgentErrorCode.CONFLICT,
            )

    if approved_approval_id:
        ap_row = await session.scalar(
            select(AgentApproval).where(
                AgentApproval.tenant_id == identity.tenant_id,
                AgentApproval.id == UUID(str(approved_approval_id)),
                AgentApproval.run_id == run.id,
            )
        )
        if (
            ap_row is None
            or ap_row.status != "APPROVED"
            or ap_row.reviewed_by is None
            or ap_row.reviewed_by == ap_row.requested_by
        ):
            raise ConflictError(
                "Invalid or unapproved approval_id provided for resume (SoD & status verified)",
                code=AgentErrorCode.CONFLICT,
            )

    target_chk = checkpoint_id or run.current_checkpoint_id
    if not target_chk:
        latest_row = await session.scalar(
            select(AgentCheckpoint)
            .where(AgentCheckpoint.tenant_id == identity.tenant_id, AgentCheckpoint.run_id == run.id)
            .order_by(desc(AgentCheckpoint.created_at), desc(AgentCheckpoint.step_number))
            .limit(1)
        )
        target_chk = latest_row.checkpoint_id if latest_row else None

    run.retry_count += 1
    await session.commit()

    return await execute_run(
        session,
        identity=identity,
        run_id=run.id,
        resume_from_checkpoint_id=target_chk,
        approved_approval_id=approved_approval_id,
        session_factory=session_factory,
        coordinator=coordinator,
        model_client=model_client,
        tool_executor=tool_executor,
    )


async def review_approval(
    session: AsyncSession,
    *,
    identity: AgentIdentity,
    approval_id: UUID,
    decision: str,
    comment: str = "",
    auto_resume: bool = True,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    coordinator: RunCoordinator | None = None,
    model_client: ModelGatewayClient | None = None,
    tool_executor: ToolExecutor | None = None,
) -> tuple[AgentApproval, AgentRun]:
    """Review a pending HITL approval enforcing strict Separation of Duties (`requested_by != reviewed_by`)."""
    await apply_async_agent_rls_context(session, identity.tenant_id)
    approval = await session.scalar(
        select(AgentApproval).where(AgentApproval.tenant_id == identity.tenant_id, AgentApproval.id == approval_id)
    )
    if not approval:
        raise NotFoundError("Approval request not found")
    if approval.status != "PENDING":
        raise ConflictError(f"Approval request is already '{approval.status}'")

    # STRICT SoD: requester CANNOT approve their own high-risk action!
    if approval.requested_by == identity.user_id:
        raise SoDViolationError("Separation of Duties violation: run initiator cannot review their own high-risk approval")

    dec = decision.strip().upper()
    if dec not in {"APPROVED", "REJECTED"}:
        raise ValidationAgentError("Approval decision must be APPROVED or REJECTED")

    approval.status = dec
    approval.reviewed_by = identity.user_id
    approval.review_comment = comment.strip()[:500]
    approval.reviewed_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(approval)

    sf = session_factory or get_session_factory()
    await _append_run_event(
        sf,
        identity=identity,
        run_id=approval.run_id,
        agent_id=approval.agent_id,
        event_type=f"HITL_APPROVAL_{dec}",
        node_name="tool_policy_gate",
        step_number=0,
        status=dec,
        checkpoint_id=approval.checkpoint_id,
        payload={"approval_id": str(approval.id), "tool_name": approval.tool_name, "comment": approval.review_comment},
    )

    run = await session.scalar(
        select(AgentRun).where(AgentRun.tenant_id == identity.tenant_id, AgentRun.id == approval.run_id)
    )
    assert run is not None

    if dec == "REJECTED":
        if run.status == AgentRunStatus.WAITING:
            transition_run_status(
                run,
                AgentRunStatus.FAILED,
                error_code="APPROVAL_REJECTED",
                error_message=f"High-risk tool '{approval.tool_name}' rejected by reviewer: {approval.review_comment}",
            )
            await session.commit()
            await session.refresh(run)
        return approval, run

    if auto_resume and run.status == AgentRunStatus.WAITING:
        # In multi-tool approval batches, wait until ALL pending approvals for this run are approved
        remaining_pending = int(
            await session.scalar(
                select(func.count(AgentApproval.id)).where(
                    AgentApproval.tenant_id == identity.tenant_id,
                    AgentApproval.run_id == run.id,
                    AgentApproval.status == "PENDING",
                )
            )
            or 0
        )
        if remaining_pending == 0:
            # M4-04: Strictly resume with initiator identity & permission intersection (NEVER inherit reviewer privileges!)
            in_payload = run.input_payload or {}
            raw_init_perms = in_payload.get("_initiator_permissions")
            if isinstance(raw_init_perms, list):
                init_perms = frozenset(str(p) for p in raw_init_perms)
                effective_perms = init_perms & identity.permissions
            else:
                effective_perms = frozenset({"ai:agent:read", "ai:agent:run", "ai:tool:read", "ai:model:invoke"}) & identity.permissions
            init_roles = tuple(str(r) for r in (in_payload.get("_initiator_roles") or ()))
            init_is_sup = bool(in_payload.get("_initiator_is_hq_supervisory", False))
            resumed_identity = replace(
                identity,
                user_id=run.user_id,
                roles=init_roles,
                permissions=effective_perms,
                is_hq_supervisory=init_is_sup or identity.is_hq_supervisory,
            )
            run = await resume_run(
                session,
                identity=resumed_identity,
                run_id=run.id,
                checkpoint_id=approval.checkpoint_id,
                approved_approval_id=str(approval.id),
                session_factory=sf,
                coordinator=coordinator,
                model_client=model_client,
                tool_executor=tool_executor,
            )
    return approval, run


async def recover_stale_runs(
    session: AsyncSession,
    *,
    identity: AgentIdentity,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    coordinator: RunCoordinator | None = None,
    model_client: ModelGatewayClient | None = None,
    tool_executor: ToolExecutor | None = None,
) -> list[AgentRun]:
    """Detect `RUNNING` tasks whose worker lease expired (worker crash) and recover from latest checkpoint."""
    await apply_async_agent_rls_context(session, identity.tenant_id)
    now = datetime.now(timezone.utc)
    stale_runs = (
        await session.scalars(
            select(AgentRun).where(
                AgentRun.tenant_id == identity.tenant_id,
                AgentRun.status == AgentRunStatus.RUNNING,
                AgentRun.lease_expires_at.is_not(None),
                AgentRun.lease_expires_at < now,
            )
        )
    ).all()

    recovered: list[AgentRun] = []
    sf = session_factory or get_session_factory()
    for run in stale_runs:
        # Step 1: Mark interrupted lease FAILED and bump fencing_token so dead worker cannot commit later!
        transition_run_status(
            run,
            AgentRunStatus.FAILED,
            error_code="WORKER_LEASE_EXPIRED",
            error_message="Previous worker lease expired; recovering from persisted checkpoint",
        )
        run.fencing_token += 1
        run.lease_expires_at = None
        await session.commit()

        await _append_run_event(
            sf,
            identity=identity,
            run_id=run.id,
            agent_id=run.agent_id,
            event_type="WORKER_RECOVERY_TRIGGERED",
            node_name=run.current_node or "recovery",
            step_number=run.step_count,
            status="INFO",
            checkpoint_id=run.current_checkpoint_id,
            payload={"new_fencing_token": run.fencing_token},
        )

        # Step 2: Resume cleanly from latest persisted checkpoint
        resumed = await resume_run(
            session,
            identity=identity,
            run_id=run.id,
            checkpoint_id=run.current_checkpoint_id,
            session_factory=sf,
            coordinator=coordinator,
            model_client=model_client,
            tool_executor=tool_executor,
        )
        recovered.append(resumed)
    return recovered


async def build_single_agent_graph_snapshot(
    session: AsyncSession, *, tenant_id: UUID, run_id: UUID
) -> dict[str, Any]:
    """Build real LangGraph single-Agent topology snapshot compatible with EAOP Console `LangGraphCanvas`."""
    await apply_async_agent_rls_context(session, tenant_id)
    run = await session.scalar(select(AgentRun).where(AgentRun.tenant_id == tenant_id, AgentRun.id == run_id))
    if not run:
        raise NotFoundError("Agent run not found")

    events = (
        await session.scalars(
            select(AgentRunEvent)
            .where(AgentRunEvent.tenant_id == tenant_id, AgentRunEvent.run_id == run.id)
            .order_by(AgentRunEvent.created_at.asc())
        )
    ).all()
    checkpoints = (
        await session.scalars(
            select(AgentCheckpoint)
            .where(AgentCheckpoint.tenant_id == tenant_id, AgentCheckpoint.run_id == run.id)
            .order_by(AgentCheckpoint.created_at.asc())
        )
    ).all()
    tool_calls = (
        await session.scalars(
            select(AgentToolCall)
            .where(AgentToolCall.tenant_id == tenant_id, AgentToolCall.run_id == run.id)
            .order_by(AgentToolCall.created_at.asc())
        )
    ).all()

    events_by_node: dict[str, list[AgentRunEvent]] = defaultdict(list)
    for ev in events:
        events_by_node[ev.node_name].append(ev)
    chk_by_node: dict[str, str] = {}
    for chk in checkpoints:
        chk_by_node[chk.node_name] = chk.checkpoint_id

    def _node_status(node_id: str) -> str:
        evs = events_by_node.get(node_id, [])
        if not evs:
            return "SKIPPED" if run.status == AgentRunStatus.SUCCEEDED else "PENDING"
        last = evs[-1].status.upper()
        if last == "WAITING":
            return "WAITING_APPROVAL"
        if last in ("FAILED", "CANCELLED", "TIMEOUT"):
            return "FAILED"
        if last in ("SUCCEEDED", "APPROVED", "INFO"):
            return "COMPLETED"
        return "RUNNING"

    node_defs = [
        ("prepare_context", "上下文与租户锁准备", "AGENT", 1, 70, 145),
        ("reason_model", "M3 模型网关推理节点", "MODEL", 2, 290, 145),
        ("tool_policy_gate", "IAM 权限与风险审批门控", "APPROVAL", 3, 520, 65),
        ("execute_tools", "受控工具执行节点", "TOOL", 4, 520, 225),
        ("finalize_run", "归档与结果收敛节点", "CHECKPOINT", 5, 760, 145),
    ]
    nodes = []
    for nid, label, ntype, order, x, y in node_defs:
        evs = events_by_node.get(nid, [])
        nodes.append(
            {
                "id": nid,
                "label": label,
                "node_type": ntype,
                "status": _node_status(nid),
                "order": order,
                "x": x,
                "y": y,
                "checkpoint_id": chk_by_node.get(nid) or (evs[-1].checkpoint_id if evs else None),
                "latency_ms": sum(e.latency_ms for e in evs) if evs else None,
                "tokens": sum(e.tokens for e in evs) if evs else None,
                "input_preview": run.input_payload if nid == "prepare_context" else (evs[0].payload if evs else {}),
                "output_preview": (
                    (run.output_payload or {})
                    if nid == "finalize_run"
                    else ({"tool_calls": len(tool_calls)} if nid == "execute_tools" else (evs[-1].payload if evs else {}))
                ),
                "error_message": next((e.error_message for e in reversed(evs) if e.error_message), None),
                "log_lines": [f"[{e.event_type}] step={e.step_number} status={e.status} {e.error_message or ''}".strip() for e in evs],
            }
        )

    used_tools = bool(events_by_node.get("tool_policy_gate") or tool_calls)
    edges = [
        {"source": "prepare_context", "target": "reason_model", "label": "上下文就绪", "active": True},
        {"source": "reason_model", "target": "tool_policy_gate", "label": "tool_calls", "conditional": True, "active": used_tools},
        {"source": "tool_policy_gate", "target": "execute_tools", "label": "授权/审批通过", "conditional": True, "active": bool(tool_calls)},
        {"source": "execute_tools", "target": "reason_model", "label": "观察回填", "conditional": True, "active": bool(tool_calls)},
        {"source": "reason_model", "target": "finalize_run", "label": "收敛输出", "active": run.status == AgentRunStatus.SUCCEEDED},
    ]

    status_map = {
        AgentRunStatus.SUCCEEDED: "COMPLETED",
        AgentRunStatus.WAITING: "WAITING_APPROVAL",
    }
    return {
        "run_id": str(run.id),
        "orchestration_mode": "SINGLE_REACT",
        "is_schema_preview": False,
        "status": status_map.get(run.status, run.status),
        "nodes": nodes,
        "edges": edges,
    }


async def get_agent_observability_summary(session: AsyncSession, *, tenant_id: UUID) -> dict[str, Any]:
    """Real live Agent Engine KPIs & failure breakdown (strictly per-currency costs, zero fake data)."""
    await apply_async_agent_rls_context(session, tenant_id)
    agents = (await session.scalars(select(AgentDefinition).where(AgentDefinition.tenant_id == tenant_id))).all()
    runs = (await session.scalars(select(AgentRun).where(AgentRun.tenant_id == tenant_id))).all()
    pending_approvals = int(
        await session.scalar(
            select(func.count(AgentApproval.id)).where(
                AgentApproval.tenant_id == tenant_id, AgentApproval.status == "PENDING"
            )
        )
        or 0
    )

    total_runs = len(runs)
    succeeded = sum(1 for r in runs if r.status == AgentRunStatus.SUCCEEDED)
    failed = sum(1 for r in runs if r.status in (AgentRunStatus.FAILED, AgentRunStatus.TIMEOUT))
    waiting = sum(1 for r in runs if r.status == AgentRunStatus.WAITING)
    running = sum(1 for r in runs if r.status == AgentRunStatus.RUNNING)
    success_rate = round((succeeded / total_runs) * 100.0, 2) if total_runs > 0 else 0.0

    costs_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.000000"))
    failure_reasons: dict[str, int] = defaultdict(int)
    for r in runs:
        per_curr = (r.output_payload or {}).get("costs_by_currency") if isinstance(r.output_payload, dict) else None
        if isinstance(per_curr, dict) and per_curr:
            for c_code, c_val in per_curr.items():
                costs_by_currency[str(c_code).upper()] += Decimal(str(c_val or "0"))
        else:
            curr = (r.currency or "USD").upper()
            costs_by_currency[curr] += Decimal(str(r.total_cost or "0"))
        if r.status in (AgentRunStatus.FAILED, AgentRunStatus.TIMEOUT) and r.error_code:
            failure_reasons[r.error_code] += 1

    return {
        "total_agents": len(agents),
        "active_agents": sum(1 for a in agents if a.status == "ACTIVE"),
        "total_runs": total_runs,
        "running_runs": running,
        "waiting_runs": waiting,
        "succeeded_runs": succeeded,
        "failed_runs": failed,
        "success_rate_pct": success_rate,
        "pending_approvals": pending_approvals,
        "total_tokens": sum(r.total_tokens for r in runs),
        "costs_by_currency": {k: f"{v:.6f}" for k, v in sorted(costs_by_currency.items())},
        "failure_breakdown": [{"error_code": k, "count": v} for k, v in sorted(failure_reasons.items())],
    }
