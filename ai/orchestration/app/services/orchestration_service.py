"""Core business service for Multi-Agent Workflow definitions, runs, HITL SoD, cascade cancel, recovery & graph snapshots."""

from __future__ import annotations

import asyncio
import json
import socket
import time
from collections.abc import AsyncGenerator
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.agent_engine import get_agent_engine_client
from app.clients.model_gateway import get_model_gateway_client
from app.core.db import get_session_factory
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, OrchError, OrchErrorCode
from app.core.iam_auth import OrchIdentity
from app.core.ids import new_uuid, utcnow
from app.core.rls import apply_async_orch_rls_context
from app.core.security import redact_sensitive_text, redact_structure
from app.models.orchestration import (
    OrchA2AMessage,
    OrchCheckpoint,
    OrchRun,
    OrchRunEvent,
    OrchSubtaskLink,
    OrchWorkflowDefinition,
)
from app.runtime.coordinator import get_orch_coordinator
from app.runtime.langgraph_orchestrator import MultiAgentOrchestrator
from app.runtime.state_machine import OrchRunStatus, TERMINAL_STATUSES, assert_valid_transition
from app.schemas.orchestration import (
    OrchRunCreateRequest,
    PlanApprovalReviewRequest,
    WorkflowCreateRequest,
    WorkflowUpdateRequest,
)
from app.telemetry.metrics import ORCH_RUN_DURATION_SECONDS, ORCH_RUNS_TOTAL


def _worker_id() -> str:
    return f"orch-{socket.gethostname()[:24]}"


def _serialize_workflow(wf: OrchWorkflowDefinition) -> dict[str, Any]:
    return {
        "id": wf.id,
        "tenant_id": wf.tenant_id,
        "application_id": wf.application_id,
        "workflow_code": wf.workflow_code,
        "workflow_name": wf.workflow_name,
        "description": wf.description,
        "pattern": wf.pattern,
        "version": wf.version,
        "graph_spec": wf.graph_spec,
        "model_policy": wf.model_policy,
        "policy_permissions": wf.policy_permissions,
        "budget_limit_decimal": f"{wf.budget_limit_decimal:.6f}" if wf.budget_limit_decimal is not None else None,
        "budget_currency": wf.budget_currency,
        "max_handoffs": wf.max_handoffs,
        "max_replans": wf.max_replans,
        "max_wall_seconds": wf.max_wall_seconds,
        "require_plan_approval": wf.require_plan_approval,
        "status": wf.status,
        "created_by": wf.created_by,
        "created_at": wf.created_at,
        "updated_at": wf.updated_at,
    }


def _serialize_run(run: OrchRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "tenant_id": run.tenant_id,
        "workflow_id": run.workflow_id,
        "workflow_code": run.workflow_code,
        "workflow_version": run.workflow_version,
        "pattern": run.pattern,
        "user_id": run.user_id,
        "application_id": run.application_id,
        "trace_id": run.trace_id,
        "idempotency_key": run.idempotency_key,
        "status": run.status,
        "waiting_reason": run.waiting_reason,
        "waiting_approval_id": run.waiting_approval_id,
        "goal": run.goal,
        "input_payload": run.input_payload,
        "plan_steps": run.plan_steps,
        "completed_node_ids": run.completed_node_ids,
        "node_outputs": run.node_outputs,
        "final_output": run.final_output,
        "error_code": run.error_code,
        "error_message": run.error_message,
        "current_node_id": run.current_node_id,
        "current_checkpoint_id": run.current_checkpoint_id,
        "handoff_count": run.handoff_count,
        "max_handoffs": run.max_handoffs,
        "replan_count": run.replan_count,
        "max_replans": run.max_replans,
        "worker_id": run.worker_id,
        "fencing_token": run.fencing_token,
        "lease_expires_at": run.lease_expires_at,
        "budget_limit_decimal": f"{run.budget_limit_decimal:.6f}" if run.budget_limit_decimal is not None else None,
        "budget_currency": run.budget_currency,
        "planner_cost_decimal": f"{run.planner_cost_decimal:.6f}",
        "subtask_cost_decimal": f"{run.subtask_cost_decimal:.6f}",
        "total_cost_decimal": f"{run.total_cost_decimal:.6f}",
        "cost_by_currency": run.cost_by_currency,
        "total_tokens": run.total_tokens,
        "is_readonly_session": run.is_readonly_session,
        "plan_approval_status": run.plan_approval_status,
        "plan_requested_by": run.plan_requested_by,
        "plan_reviewed_by": run.plan_reviewed_by,
        "plan_review_comment": run.plan_review_comment,
        "plan_reviewed_at": run.plan_reviewed_at,
        "started_at": run.started_at,
        "completed_at": run.completed_at,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


class OrchestrationService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
        self._session_factory = session_factory or get_session_factory()

    # ------------------------------------------------------------------
    # Workflows CRUD
    # ------------------------------------------------------------------
    async def list_workflows(
        self, session: AsyncSession, identity: OrchIdentity, *, status: str | None = None
    ) -> list[dict[str, Any]]:
        await apply_async_orch_rls_context(session, identity.tenant_id)
        stmt = select(OrchWorkflowDefinition).where(OrchWorkflowDefinition.tenant_id == identity.tenant_id)
        if status:
            stmt = stmt.where(OrchWorkflowDefinition.status == status)
        stmt = stmt.order_by(desc(OrchWorkflowDefinition.created_at))
        rows = (await session.scalars(stmt)).all()
        return [_serialize_workflow(r) for r in rows]

    async def get_workflow(
        self, session: AsyncSession, identity: OrchIdentity, workflow_id: UUID
    ) -> dict[str, Any]:
        await apply_async_orch_rls_context(session, identity.tenant_id)
        wf = await session.scalar(
            select(OrchWorkflowDefinition).where(
                OrchWorkflowDefinition.tenant_id == identity.tenant_id,
                OrchWorkflowDefinition.id == workflow_id,
            )
        )
        if not wf:
            raise NotFoundError(f"Orchestration workflow '{workflow_id}' not found")
        return _serialize_workflow(wf)

    async def create_workflow(
        self, session: AsyncSession, identity: OrchIdentity, req: WorkflowCreateRequest
    ) -> dict[str, Any]:
        if identity.is_hq_supervisory:
            raise ForbiddenError("Group HQ supervisory session is read-only", code=OrchErrorCode.HQ_READONLY_VIOLATION)
        await apply_async_orch_rls_context(session, identity.tenant_id)
        existing = await session.scalar(
            select(OrchWorkflowDefinition).where(
                OrchWorkflowDefinition.tenant_id == identity.tenant_id,
                OrchWorkflowDefinition.workflow_code == req.workflow_code,
            )
        )
        if existing:
            raise ConflictError(f"Workflow code '{req.workflow_code}' already exists in tenant")
        now = utcnow()
        wf = OrchWorkflowDefinition(
            id=new_uuid(),
            tenant_id=identity.tenant_id,
            application_id=identity.application_id,
            workflow_code=req.workflow_code,
            workflow_name=req.workflow_name,
            description=req.description,
            pattern=req.pattern,
            version=1,
            graph_spec=req.graph_spec,
            model_policy=req.model_policy,
            policy_permissions=req.policy_permissions,
            budget_limit_decimal=req.budget_limit_decimal,
            budget_currency=req.budget_currency.upper(),
            max_handoffs=req.max_handoffs,
            max_replans=req.max_replans,
            max_wall_seconds=req.max_wall_seconds,
            require_plan_approval=req.require_plan_approval,
            status=req.status,
            created_by=identity.user_id,
            created_at=now,
            updated_at=now,
        )
        session.add(wf)
        await session.commit()
        return _serialize_workflow(wf)

    async def update_workflow(
        self, session: AsyncSession, identity: OrchIdentity, workflow_id: UUID, req: WorkflowUpdateRequest
    ) -> dict[str, Any]:
        if identity.is_hq_supervisory:
            raise ForbiddenError("Group HQ supervisory session is read-only", code=OrchErrorCode.HQ_READONLY_VIOLATION)
        await apply_async_orch_rls_context(session, identity.tenant_id)
        wf = await session.scalar(
            select(OrchWorkflowDefinition).where(
                OrchWorkflowDefinition.tenant_id == identity.tenant_id,
                OrchWorkflowDefinition.id == workflow_id,
            )
        )
        if not wf:
            raise NotFoundError(f"Orchestration workflow '{workflow_id}' not found")
        changed = False
        for field in (
            "workflow_name",
            "description",
            "graph_spec",
            "model_policy",
            "policy_permissions",
            "budget_limit_decimal",
            "budget_currency",
            "max_handoffs",
            "max_replans",
            "max_wall_seconds",
            "require_plan_approval",
            "status",
        ):
            val = getattr(req, field)
            if val is not None:
                setattr(wf, field, val.upper() if field == "budget_currency" else val)
                changed = True
        if changed:
            wf.version += 1
            wf.updated_at = utcnow()
            await session.commit()
        return _serialize_workflow(wf)

    # ------------------------------------------------------------------
    # Runs Lifecycle: Create, Execute, Resume, Plan HITL SoD, Cancel, Recover
    # ------------------------------------------------------------------
    async def list_runs(
        self,
        session: AsyncSession,
        identity: OrchIdentity,
        *,
        workflow_id: UUID | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        await apply_async_orch_rls_context(session, identity.tenant_id)
        base = select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id)
        if workflow_id:
            base = base.where(OrchRun.workflow_id == workflow_id)
        if status:
            base = base.where(OrchRun.status == status)

        total = int((await session.scalar(select(func.count()).select_from(base.subquery()))) or 0)
        rows = (
            await session.scalars(
                base.order_by(desc(OrchRun.created_at)).offset((page - 1) * page_size).limit(page_size)
            )
        ).all()
        return {"items": [_serialize_run(r) for r in rows], "total": total, "page": page, "page_size": page_size}

    async def get_run(self, session: AsyncSession, identity: OrchIdentity, run_id: UUID) -> dict[str, Any]:
        await apply_async_orch_rls_context(session, identity.tenant_id)
        run = await session.scalar(
            select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
        )
        if not run:
            raise NotFoundError(f"Orchestration run '{run_id}' not found")
        return _serialize_run(run)

    async def create_and_maybe_execute_run(
        self,
        session: AsyncSession,
        identity: OrchIdentity,
        req: OrchRunCreateRequest,
        *,
        header_idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        await apply_async_orch_rls_context(session, identity.tenant_id)

        idem_key = (req.idempotency_key or header_idempotency_key or "").strip() or None
        if idem_key:
            existing = await session.scalar(
                select(OrchRun).where(
                    OrchRun.tenant_id == identity.tenant_id,
                    OrchRun.idempotency_key == idem_key,
                )
            )
            if existing:
                return _serialize_run(existing)

        wf = await session.scalar(
            select(OrchWorkflowDefinition).where(
                OrchWorkflowDefinition.tenant_id == identity.tenant_id,
                OrchWorkflowDefinition.id == req.workflow_id,
            )
        )
        if not wf:
            raise NotFoundError(f"Orchestration workflow '{req.workflow_id}' not found")
        if wf.status != "ACTIVE":
            raise ConflictError(f"Workflow '{wf.workflow_code}' is not ACTIVE (status={wf.status})")

        now = utcnow()
        require_approval = (
            req.require_plan_approval if req.require_plan_approval is not None else wf.require_plan_approval
        )
        run = OrchRun(
            id=new_uuid(),
            tenant_id=identity.tenant_id,
            workflow_id=wf.id,
            workflow_code=wf.workflow_code,
            workflow_version=wf.version,
            pattern=wf.pattern,
            user_id=identity.user_id,
            application_id=identity.application_id,
            trace_id=identity.trace_id,
            idempotency_key=idem_key,
            status=OrchRunStatus.QUEUED.value if req.auto_start else OrchRunStatus.READY.value,
            goal=req.goal,
            input_payload=redact_structure(req.input_payload),
            plan_steps=[],
            completed_node_ids=[],
            node_outputs={},
            max_handoffs=wf.max_handoffs,
            max_replans=wf.max_replans,
            max_wall_seconds=wf.max_wall_seconds,
            budget_limit_decimal=(
                req.budget_limit_decimal if req.budget_limit_decimal is not None else wf.budget_limit_decimal
            ),
            budget_currency=(req.budget_currency or wf.budget_currency or "USD").upper(),
            cost_by_currency={},
            is_readonly_session=identity.is_hq_supervisory,
            plan_approval_status="PENDING" if require_approval else "NONE",
            plan_requested_by=identity.user_id if require_approval else None,
            created_at=now,
            updated_at=now,
        )
        session.add(run)
        session.add(
            OrchRunEvent(
                id=new_uuid(),
                tenant_id=identity.tenant_id,
                orch_run_id=run.id,
                workflow_id=wf.id,
                user_id=identity.user_id,
                trace_id=identity.trace_id,
                event_type="RUN_CREATED",
                node_id="orchestrator",
                status=run.status,
                payload={"workflow_code": wf.workflow_code, "pattern": wf.pattern, "readonly": identity.is_hq_supervisory},
                created_at=now,
            )
        )
        # Short TX commit BEFORE leasing or calling M3/M4!
        await session.commit()
        run_id = run.id

        if not req.auto_start:
            return _serialize_run(run)
        return await self._execute_leased_run(run_id=run_id, identity=identity)

    async def _execute_leased_run(self, *, run_id: UUID, identity: OrchIdentity) -> dict[str, Any]:
        coordinator = get_orch_coordinator()

        # Short TX #1: load run & workflow metadata and floor fencing token
        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, identity.tenant_id)
            run = await session.scalar(
                select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
            )
            if not run:
                raise NotFoundError(f"Orchestration run '{run_id}' not found")
            if run.status in TERMINAL_STATUSES:
                raise ConflictError(
                    f"Cannot execute orchestration run in terminal status '{run.status}'",
                    code=OrchErrorCode.INVALID_STATE_TRANSITION,
                )
            wf = await session.scalar(
                select(OrchWorkflowDefinition).where(
                    OrchWorkflowDefinition.tenant_id == identity.tenant_id,
                    OrchWorkflowDefinition.id == run.workflow_id,
                )
            )
            if not wf:
                raise NotFoundError("Workflow definition not found")
            min_fence = int(run.fencing_token or 0)
            wf_id = wf.id

        # Acquire Redis Lua lease (Fail-Closed if Redis configured and unhealthy)
        lease = await coordinator.acquire_lease(
            tenant_id=identity.tenant_id,
            workflow_id=wf_id,
            orch_run_id=run_id,
            worker_id=_worker_id(),
            min_fencing_token=min_fence,
        )

        t0 = time.perf_counter()
        try:
            # Short TX #2: transition to RUNNING & persist fencing_token BEFORE any M3/M4 call!
            async with self._session_factory() as session:
                await apply_async_orch_rls_context(session, identity.tenant_id)
                run = await session.scalar(
                    select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
                )
                wf = await session.scalar(
                    select(OrchWorkflowDefinition).where(
                        OrchWorkflowDefinition.tenant_id == identity.tenant_id,
                        OrchWorkflowDefinition.id == wf_id,
                    )
                )
                assert run is not None and wf is not None
                if lease.fencing_token <= int(run.fencing_token or 0):
                    raise ConflictError("Stale fencing token detected", code=OrchErrorCode.STALE_FENCING_TOKEN)
                assert_valid_transition(run.status, OrchRunStatus.RUNNING.value)
                now = utcnow()
                run.status = OrchRunStatus.RUNNING.value
                run.worker_id = lease.owner_token[:96]
                run.fencing_token = lease.fencing_token
                run.lease_expires_at = now + timedelta(seconds=lease.ttl_seconds)
                if not run.started_at:
                    run.started_at = now
                run.updated_at = now
                await session.commit()
                # Detach clean snapshots for orchestrator execution
                session.expunge(run)
                session.expunge(wf)

            orchestrator = MultiAgentOrchestrator(
                session_factory=self._session_factory,
                gateway_client=get_model_gateway_client(),
                agent_client=get_agent_engine_client(),
                coordinator=coordinator,
            )
            final_state = await orchestrator.execute_run(
                run=run,
                workflow=wf,
                identity=identity,
                fencing_token=lease.fencing_token,
            )

            # Short TX #3: commit final state guarded by monotonic fencing_token
            async with self._session_factory() as session:
                await apply_async_orch_rls_context(session, identity.tenant_id)
                db_run = await session.scalar(
                    select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
                )
                assert db_run is not None
                if int(db_run.fencing_token or 0) != lease.fencing_token:
                    raise ConflictError(
                        "Fencing token superseded by another worker; stale commit rejected",
                        code=OrchErrorCode.STALE_FENCING_TOKEN,
                    )
                if db_run.status == OrchRunStatus.CANCELLED.value:
                    return _serialize_run(db_run)

                new_status = str(final_state.get("status") or OrchRunStatus.FAILED.value)
                now = utcnow()
                db_run.status = new_status
                db_run.waiting_reason = final_state.get("waiting_reason")
                db_run.waiting_approval_id = final_state.get("waiting_approval_id")
                db_run.plan_steps = list(final_state.get("plan_steps") or db_run.plan_steps or [])
                db_run.completed_node_ids = list(final_state.get("completed_node_ids") or [])
                db_run.node_outputs = redact_structure(final_state.get("node_outputs") or {})
                db_run.final_output = redact_structure(final_state.get("final_output")) if final_state.get("final_output") else None
                db_run.current_node_id = final_state.get("current_node_id") or db_run.current_node_id
                db_run.current_checkpoint_id = final_state.get("last_checkpoint_id") or db_run.current_checkpoint_id
                db_run.handoff_count = int(final_state.get("handoff_count") or 0)
                db_run.replan_count = int(final_state.get("replan_count") or 0)
                db_run.planner_cost_decimal = Decimal(str(final_state.get("planner_cost_decimal") or "0.000000"))
                db_run.subtask_cost_decimal = Decimal(str(final_state.get("subtask_cost_decimal") or "0.000000"))
                db_run.total_cost_decimal = Decimal(str(final_state.get("accumulated_cost_decimal") or "0.000000"))
                db_run.cost_by_currency = dict(final_state.get("cost_by_currency") or {})
                db_run.total_tokens = int(final_state.get("accumulated_tokens") or 0)
                db_run.error_code = final_state.get("error_code")
                db_run.error_message = (
                    redact_sensitive_text(final_state["error_message"])[:512]
                    if final_state.get("error_message")
                    else None
                )
                if new_status == OrchRunStatus.WAITING.value and db_run.waiting_reason == "PLAN_APPROVAL":
                    db_run.plan_approval_status = "PENDING"
                    if not db_run.plan_requested_by:
                        db_run.plan_requested_by = identity.user_id
                if new_status in TERMINAL_STATUSES:
                    db_run.completed_at = now
                    db_run.lease_expires_at = None
                db_run.updated_at = now

                session.add(
                    OrchRunEvent(
                        id=new_uuid(),
                        tenant_id=identity.tenant_id,
                        orch_run_id=db_run.id,
                        workflow_id=db_run.workflow_id,
                        user_id=identity.user_id,
                        trace_id=identity.trace_id,
                        event_type="RUN_STATE_UPDATED",
                        node_id=db_run.current_node_id or "orchestrator",
                        checkpoint_id=db_run.current_checkpoint_id,
                        status=new_status,
                        latency_ms=int((time.perf_counter() - t0) * 1000),
                        tokens=db_run.total_tokens,
                        payload={
                            "waiting_reason": db_run.waiting_reason,
                            "completed_nodes": db_run.completed_node_ids,
                            "cost_by_currency": db_run.cost_by_currency,
                        },
                        error_message=db_run.error_message,
                        created_at=now,
                    )
                )
                await session.commit()
                ORCH_RUNS_TOTAL.labels(pattern=db_run.pattern, status=new_status).inc()
                ORCH_RUN_DURATION_SECONDS.labels(pattern=db_run.pattern).observe(time.perf_counter() - t0)
                return _serialize_run(db_run)
        finally:
            await coordinator.release_lease(lease)

    async def review_plan_approval(
        self,
        session: AsyncSession,
        identity: OrchIdentity,
        run_id: UUID,
        req: PlanApprovalReviewRequest,
    ) -> dict[str, Any]:
        """Plan-level HITL approval enforcing strict Separation of Duties (requested_by != reviewed_by)."""
        if identity.is_hq_supervisory:
            raise ForbiddenError("Group HQ supervisory session is read-only", code=OrchErrorCode.HQ_READONLY_VIOLATION)
        await apply_async_orch_rls_context(session, identity.tenant_id)
        run = await session.scalar(
            select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
        )
        if not run:
            raise NotFoundError(f"Orchestration run '{run_id}' not found")
        if run.status != OrchRunStatus.WAITING.value or run.waiting_reason != "PLAN_APPROVAL":
            raise ConflictError("Orchestration run is not waiting for plan approval")
        requester = run.plan_requested_by or run.user_id
        if requester == identity.user_id:
            raise ConflictError(
                "Separation of Duties violation: orchestration initiator cannot approve their own execution plan",
                code=OrchErrorCode.SOD_VIOLATION,
            )

        now = utcnow()
        run.plan_approval_status = req.decision
        run.plan_reviewed_by = identity.user_id
        run.plan_review_comment = redact_sensitive_text(req.comment)[:512]
        run.plan_reviewed_at = now
        run.updated_at = now

        if req.decision == "REJECTED":
            run.status = OrchRunStatus.CANCELLED.value
            run.waiting_reason = None
            run.error_code = "PLAN_REJECTED"
            run.error_message = run.plan_review_comment or "Plan rejected by reviewer"
            run.completed_at = now
        else:
            run.waiting_reason = None

        session.add(
            OrchRunEvent(
                id=new_uuid(),
                tenant_id=identity.tenant_id,
                orch_run_id=run.id,
                workflow_id=run.workflow_id,
                user_id=identity.user_id,
                trace_id=identity.trace_id,
                event_type=f"PLAN_{req.decision}",
                node_id="plan_approval_gate",
                status=run.status,
                payload={"reviewed_by": str(identity.user_id), "comment": run.plan_review_comment},
                created_at=now,
            )
        )
        await session.commit()

        if req.decision == "APPROVED" and req.auto_resume:
            return await self._execute_leased_run(run_id=run.id, identity=identity)
        return _serialize_run(run)

    async def resume_run(
        self,
        session: AsyncSession,
        identity: OrchIdentity,
        run_id: UUID,
    ) -> dict[str, Any]:
        if identity.is_hq_supervisory:
            raise ForbiddenError("Group HQ supervisory session is read-only", code=OrchErrorCode.HQ_READONLY_VIOLATION)
        await apply_async_orch_rls_context(session, identity.tenant_id)
        run = await session.scalar(
            select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
        )
        if not run:
            raise NotFoundError(f"Orchestration run '{run_id}' not found")
        if run.status == OrchRunStatus.CANCELLED.value:
            raise ConflictError("Cannot resume a CANCELLED orchestration run", code=OrchErrorCode.INVALID_STATE_TRANSITION)
        if run.status in TERMINAL_STATUSES:
            raise ConflictError(f"Cannot resume run in terminal status '{run.status}'", code=OrchErrorCode.INVALID_STATE_TRANSITION)
        if run.status == OrchRunStatus.WAITING.value and run.waiting_reason == "PLAN_APPROVAL" and run.plan_approval_status != "APPROVED":
            raise ConflictError("Plan approval is still PENDING; review plan before resuming")
        return await self._execute_leased_run(run_id=run.id, identity=identity)

    async def cancel_run(
        self,
        session: AsyncSession,
        identity: OrchIdentity,
        run_id: UUID,
    ) -> dict[str, Any]:
        """Cascade cancel: signals Redis cancel + transitions run to CANCELLED + cancels all active M4 sub-runs."""
        if identity.is_hq_supervisory:
            raise ForbiddenError("Group HQ supervisory session is read-only", code=OrchErrorCode.HQ_READONLY_VIOLATION)
        await apply_async_orch_rls_context(session, identity.tenant_id)
        run = await session.scalar(
            select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
        )
        if not run:
            raise NotFoundError(f"Orchestration run '{run_id}' not found")
        if run.status in TERMINAL_STATUSES:
            return _serialize_run(run)

        links = (
            await session.scalars(
                select(OrchSubtaskLink).where(
                    OrchSubtaskLink.tenant_id == identity.tenant_id,
                    OrchSubtaskLink.orch_run_id == run_id,
                )
            )
        ).all()
        active_m4_ids = [
            lk.m4_run_id for lk in links if lk.m4_run_id and lk.status in {"PENDING", "RUNNING", "WAITING"}
        ]

        now = utcnow()
        run.status = OrchRunStatus.CANCELLED.value
        run.waiting_reason = None
        run.completed_at = now
        run.lease_expires_at = None
        run.updated_at = now
        for lk in links:
            if lk.status in {"PENDING", "RUNNING", "WAITING"}:
                lk.status = "CANCELLED"
                lk.completed_at = now
                lk.updated_at = now

        session.add(
            OrchRunEvent(
                id=new_uuid(),
                tenant_id=identity.tenant_id,
                orch_run_id=run.id,
                workflow_id=run.workflow_id,
                user_id=identity.user_id,
                trace_id=identity.trace_id,
                event_type="RUN_CANCELLED",
                node_id="orchestrator",
                status="CANCELLED",
                payload={"cascaded_m4_run_ids": active_m4_ids},
                created_at=now,
            )
        )
        # Commit BEFORE external Redis/M4 cancel calls!
        await session.commit()
        serialized = _serialize_run(run)

        await get_orch_coordinator().signal_cancel(run_id)
        agent_client = get_agent_engine_client()
        if active_m4_ids:
            await asyncio.gather(
                *[
                    agent_client.cancel_sub_agent_run(
                        m4_run_id=m4_id,
                        bearer_token=identity.raw_bearer_token,
                        trace_id=identity.trace_id,
                        application_id=identity.application_id,
                    )
                    for m4_id in active_m4_ids
                ],
                return_exceptions=True,
            )
        return serialized

    async def recover_stale_runs(self, session: AsyncSession, identity: OrchIdentity) -> dict[str, Any]:
        """Recover RUNNING orchestrations whose Redis lease expired, resuming from checkpoint skipping completed nodes."""
        if identity.is_hq_supervisory:
            raise ForbiddenError("Group HQ supervisory session is read-only", code=OrchErrorCode.HQ_READONLY_VIOLATION)
        await apply_async_orch_rls_context(session, identity.tenant_id)
        now = utcnow()
        stale_rows = (
            await session.scalars(
                select(OrchRun).where(
                    OrchRun.tenant_id == identity.tenant_id,
                    OrchRun.status == OrchRunStatus.RUNNING.value,
                    OrchRun.lease_expires_at.is_not(None),
                    OrchRun.lease_expires_at < now,
                )
            )
        ).all()
        stale_ids = [r.id for r in stale_rows]
        for r in stale_rows:
            r.status = OrchRunStatus.QUEUED.value
            r.lease_expires_at = None
            r.updated_at = now
        await session.commit()

        recovered: list[dict[str, Any]] = []
        for rid in stale_ids:
            try:
                res = await self._execute_leased_run(run_id=rid, identity=identity)
                recovered.append(res)
            except OrchError:
                continue
        return {"recovered_count": len(recovered), "runs": recovered}

    # ------------------------------------------------------------------
    # Observability: Subtasks, A2A Messages, Checkpoints, Events, Graph, SSE
    # ------------------------------------------------------------------
    async def list_subtasks(self, session: AsyncSession, identity: OrchIdentity, run_id: UUID) -> list[dict[str, Any]]:
        await apply_async_orch_rls_context(session, identity.tenant_id)
        rows = (
            await session.scalars(
                select(OrchSubtaskLink)
                .where(OrchSubtaskLink.tenant_id == identity.tenant_id, OrchSubtaskLink.orch_run_id == run_id)
                .order_by(OrchSubtaskLink.created_at)
            )
        ).all()
        return [
            {
                "id": r.id,
                "orch_run_id": r.orch_run_id,
                "node_id": r.node_id,
                "node_label": r.node_label,
                "target_agent_id": r.target_agent_id,
                "target_agent_code": r.target_agent_code,
                "target_agent_version": r.target_agent_version,
                "m4_run_id": r.m4_run_id,
                "idempotency_key": r.idempotency_key,
                "attempt": r.attempt,
                "status": r.status,
                "effective_permissions": r.effective_permissions,
                "input_summary": r.input_summary,
                "output_summary": r.output_summary,
                "m4_approval_id": r.m4_approval_id,
                "cost_decimal": f"{r.cost_decimal:.6f}",
                "currency": r.currency,
                "tokens": r.tokens,
                "latency_ms": r.latency_ms,
                "error_code": r.error_code,
                "error_message": r.error_message,
                "started_at": r.started_at,
                "completed_at": r.completed_at,
                "created_at": r.created_at,
            }
            for r in rows
        ]

    async def list_a2a_messages(self, session: AsyncSession, identity: OrchIdentity, run_id: UUID) -> list[dict[str, Any]]:
        await apply_async_orch_rls_context(session, identity.tenant_id)
        rows = (
            await session.scalars(
                select(OrchA2AMessage)
                .where(OrchA2AMessage.tenant_id == identity.tenant_id, OrchA2AMessage.orch_run_id == run_id)
                .order_by(OrchA2AMessage.created_at)
            )
        ).all()
        return [
            {
                "message_id": r.id,
                "orch_run_id": r.orch_run_id,
                "trace_id": r.trace_id,
                "tenant_id": r.tenant_id,
                "from_node_id": r.from_node_id,
                "to_node_id": r.to_node_id,
                "to_agent_run_id": r.to_agent_run_id,
                "message_type": r.message_type,
                "payload_schema_version": r.payload_schema_version,
                "payload": r.payload,
                "artifact_refs": r.artifact_refs,
                "created_at": r.created_at,
            }
            for r in rows
        ]

    async def list_checkpoints(self, session: AsyncSession, identity: OrchIdentity, run_id: UUID) -> list[dict[str, Any]]:
        await apply_async_orch_rls_context(session, identity.tenant_id)
        rows = (
            await session.scalars(
                select(OrchCheckpoint)
                .where(OrchCheckpoint.tenant_id == identity.tenant_id, OrchCheckpoint.orch_run_id == run_id)
                .order_by(OrchCheckpoint.created_at)
            )
        ).all()
        return [
            {
                "id": r.id,
                "orch_run_id": r.orch_run_id,
                "thread_id": r.thread_id,
                "checkpoint_id": r.checkpoint_id,
                "parent_checkpoint_id": r.parent_checkpoint_id,
                "node_name": r.node_name,
                "step_number": r.step_number,
                "state_summary": r.state_summary,
                "created_at": r.created_at,
            }
            for r in rows
        ]

    async def list_events(self, session: AsyncSession, identity: OrchIdentity, run_id: UUID) -> list[dict[str, Any]]:
        await apply_async_orch_rls_context(session, identity.tenant_id)
        rows = (
            await session.scalars(
                select(OrchRunEvent)
                .where(OrchRunEvent.tenant_id == identity.tenant_id, OrchRunEvent.orch_run_id == run_id)
                .order_by(OrchRunEvent.created_at)
            )
        ).all()
        return [
            {
                "id": r.id,
                "orch_run_id": r.orch_run_id,
                "workflow_id": r.workflow_id,
                "user_id": r.user_id,
                "trace_id": r.trace_id,
                "event_type": r.event_type,
                "node_id": r.node_id,
                "step_number": r.step_number,
                "checkpoint_id": r.checkpoint_id,
                "status": r.status,
                "latency_ms": r.latency_ms,
                "tokens": r.tokens,
                "payload": r.payload,
                "error_message": r.error_message,
                "created_at": r.created_at,
            }
            for r in rows
        ]

    async def get_graph_snapshot(self, session: AsyncSession, identity: OrchIdentity, run_id: UUID) -> dict[str, Any]:
        """Build a live graph snapshot 100% compatible with EAOP Console `LangGraphCanvas.vue`."""
        await apply_async_orch_rls_context(session, identity.tenant_id)
        run = await session.scalar(
            select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
        )
        if not run:
            raise NotFoundError(f"Orchestration run '{run_id}' not found")
        wf = await session.scalar(
            select(OrchWorkflowDefinition).where(
                OrchWorkflowDefinition.tenant_id == identity.tenant_id,
                OrchWorkflowDefinition.id == run.workflow_id,
            )
        )
        subtasks = (
            await session.scalars(
                select(OrchSubtaskLink)
                .where(OrchSubtaskLink.tenant_id == identity.tenant_id, OrchSubtaskLink.orch_run_id == run_id)
                .order_by(OrchSubtaskLink.created_at)
            )
        ).all()
        messages = (
            await session.scalars(
                select(OrchA2AMessage)
                .where(OrchA2AMessage.tenant_id == identity.tenant_id, OrchA2AMessage.orch_run_id == run_id)
                .order_by(OrchA2AMessage.created_at)
            )
        ).all()

        subtask_by_node: dict[str, OrchSubtaskLink] = {}
        for st in subtasks:
            subtask_by_node[st.node_id] = st

        def _map_status(raw: str) -> str:
            m = {
                "SUCCEEDED": "COMPLETED",
                "RUNNING": "RUNNING",
                "WAITING": "WAITING_APPROVAL",
                "FAILED": "FAILED",
                "CANCELLED": "FAILED",
                "SKIPPED": "SKIPPED",
            }
            return m.get(raw.upper(), "PENDING")

        nodes_out: list[dict[str, Any]] = []
        edges_out: list[dict[str, Any]] = []

        # Root coordinator / planner / supervisor node
        root_id = "supervisor" if run.pattern == "SUPERVISOR" else ("planner" if run.pattern == "PLANNER_EXECUTOR" else "dag_orchestrator")
        root_label = (
            "Supervisor 路由节点"
            if run.pattern == "SUPERVISOR"
            else ("Planner 规划节点" if run.pattern == "PLANNER_EXECUTOR" else "DAG 编排入口")
        )
        nodes_out.append(
            {
                "id": root_id,
                "label": root_label,
                "node_type": "MODEL" if run.pattern in {"SUPERVISOR", "PLANNER_EXECUTOR"} else "CHECKPOINT",
                "status": "WAITING_APPROVAL"
                if run.waiting_reason == "PLAN_APPROVAL"
                else ("COMPLETED" if run.status == "SUCCEEDED" else _map_status(run.status)),
                "order": 1,
                "x": 20,
                "y": 145,
                "checkpoint_id": run.current_checkpoint_id,
                "latency_ms": None,
                "tokens": run.total_tokens,
                "input_preview": {"goal": run.goal, "pattern": run.pattern},
                "output_preview": {"plan_steps": len(run.plan_steps or []), "handoffs": run.handoff_count},
                "error_message": run.error_message,
                "log_lines": [f"Workflow: {run.workflow_code} v{run.workflow_version}", f"Fencing Token: {run.fencing_token}"],
            }
        )

        # Optional Plan Approval HITL node
        if run.plan_approval_status != "NONE" or run.waiting_reason == "PLAN_APPROVAL":
            appr_status = (
                "COMPLETED"
                if run.plan_approval_status == "APPROVED"
                else ("FAILED" if run.plan_approval_status == "REJECTED" else "WAITING_APPROVAL")
            )
            nodes_out.append(
                {
                    "id": "plan_approval_gate",
                    "label": "计划级 HITL 审批门控",
                    "node_type": "APPROVAL",
                    "status": appr_status,
                    "order": 2,
                    "x": 240,
                    "y": 60,
                    "checkpoint_id": run.current_checkpoint_id,
                    "latency_ms": None,
                    "tokens": None,
                    "input_preview": {"plan_steps": run.plan_steps},
                    "output_preview": {"decision": run.plan_approval_status, "comment": run.plan_review_comment},
                    "error_message": None,
                    "log_lines": [f"Status: {run.plan_approval_status}"],
                }
            )
            edges_out.append({"source": root_id, "target": "plan_approval_gate", "label": "SoD 审批", "active": appr_status == "WAITING_APPROVAL"})

        # Specialist sub-agent nodes
        spec_nodes: list[dict[str, Any]] = []
        if run.pattern == "PLANNER_EXECUTOR" and run.plan_steps:
            spec_nodes = [
                {"node_id": str(s["step_id"]), "label": str(s.get("label") or s["step_id"]), "agent_code": str(s["target_agent_code"]), "depends_on": s.get("depends_on") or []}
                for s in run.plan_steps
            ]
        elif wf and (wf.graph_spec or {}).get("nodes"):
            spec_nodes = list((wf.graph_spec or {}).get("nodes") or [])

        x_base = 260 if len(nodes_out) == 1 else 460
        for idx, sn in enumerate(spec_nodes):
            nid = str(sn["node_id"])
            st_link = subtask_by_node.get(nid)
            col = idx % 3
            row = idx // 3
            n_status = _map_status(st_link.status) if st_link else ("COMPLETED" if nid in (run.completed_node_ids or []) else "PENDING")
            nodes_out.append(
                {
                    "id": nid,
                    "label": str(sn.get("label") or nid),
                    "node_type": "AGENT",
                    "status": n_status,
                    "order": len(nodes_out) + 1,
                    "x": min(780, x_base + col * 230),
                    "y": 85 + row * 120 + (idx % 2) * 35,
                    "checkpoint_id": run.current_checkpoint_id if n_status == "COMPLETED" else None,
                    "latency_ms": st_link.latency_ms if st_link else None,
                    "tokens": st_link.tokens if st_link else None,
                    "m4_run_id": st_link.m4_run_id if st_link else None,
                    "agent_code": str(sn.get("agent_code") or (st_link.target_agent_code if st_link else "")),
                    "input_preview": st_link.input_summary if st_link else {},
                    "output_preview": st_link.output_summary if st_link and st_link.output_summary else {},
                    "error_message": st_link.error_message if st_link else None,
                    "log_lines": [
                        f"Agent: {sn.get('agent_code', '')}",
                        f"M4 Run: {st_link.m4_run_id or '—'}" if st_link else "Pending dispatch",
                        f"Cost: {st_link.cost_decimal:.6f} {st_link.currency}" if st_link else "Cost: 0.000000",
                    ],
                }
            )

        # Edges from workflow spec or A2A messages
        seen_edges: set[tuple[str, str]] = set()
        if wf and (wf.graph_spec or {}).get("edges"):
            for e in (wf.graph_spec or {}).get("edges") or []:
                src, tgt = str(e.get("source") or ""), str(e.get("target") or "")
                if src and tgt and (src, tgt) not in seen_edges:
                    seen_edges.add((src, tgt))
                    edges_out.append({"source": src, "target": tgt, "label": str(e.get("label") or ""), "conditional": bool(e.get("condition")), "active": False})
        for m in messages:
            if m.message_type == "TASK_DISPATCH":
                src = root_id if m.from_node_id in {"dag_orchestrator", "supervisor", "planner_executor"} else m.from_node_id
                tgt = m.to_node_id
                if (src, tgt) not in seen_edges:
                    seen_edges.add((src, tgt))
                    edges_out.append({"source": src, "target": tgt, "label": m.message_type, "active": run.current_node_id == tgt})

        # Ensure root connects to first specialist if no explicit edge
        if spec_nodes and not any(e["source"] == root_id for e in edges_out):
            edges_out.append({"source": root_id, "target": str(spec_nodes[0]["node_id"]), "label": "DISPATCH", "active": False})

        canvas_status_map = {
            "SUCCEEDED": "COMPLETED",
            "WAITING": "WAITING_APPROVAL",
            "RUNNING": "RUNNING",
            "QUEUED": "QUEUED",
            "FAILED": "FAILED",
            "CANCELLED": "CANCELLED",
            "TIMEOUT": "FAILED",
        }
        return {
            "run_id": str(run.id),
            "workflow_code": run.workflow_code,
            "orchestration_mode": run.pattern,
            "is_schema_preview": False,
            "status": canvas_status_map.get(run.status, "QUEUED"),
            "waiting_reason": run.waiting_reason,
            "plan_approval_status": run.plan_approval_status,
            "cost_by_currency": run.cost_by_currency,
            "total_tokens": run.total_tokens,
            "fencing_token": run.fencing_token,
            "nodes": nodes_out,
            "edges": edges_out,
        }

    async def stream_run_events_sse(
        self, identity: OrchIdentity, run_id: UUID
    ) -> AsyncGenerator[str, None]:
        """SSE event stream strictly using short DB sessions per poll (ZERO long DB tx held during SSE!)."""
        seen_ids: set[str] = set()
        for _ in range(30):
            async with self._session_factory() as session:
                await apply_async_orch_rls_context(session, identity.tenant_id)
                run = await session.scalar(
                    select(OrchRun).where(OrchRun.tenant_id == identity.tenant_id, OrchRun.id == run_id)
                )
                if not run:
                    yield f"event: error\ndata: {json.dumps({'code': 'NOT_FOUND', 'message': 'Run not found'})}\n\n"
                    return
                events = (
                    await session.scalars(
                        select(OrchRunEvent)
                        .where(OrchRunEvent.tenant_id == identity.tenant_id, OrchRunEvent.orch_run_id == run_id)
                        .order_by(OrchRunEvent.created_at)
                    )
                ).all()
                run_status = run.status
                new_payloads = []
                for ev in events:
                    eid = str(ev.id)
                    if eid not in seen_ids:
                        seen_ids.add(eid)
                        new_payloads.append(
                            {
                                "id": eid,
                                "event_type": ev.event_type,
                                "node_id": ev.node_id,
                                "status": ev.status,
                                "checkpoint_id": ev.checkpoint_id,
                                "tokens": ev.tokens,
                                "payload": ev.payload,
                                "created_at": ev.created_at.isoformat(),
                            }
                        )
            # Session is CLOSED before yielding!
            for p in new_payloads:
                yield f"event: {p['event_type'].lower()}\ndata: {json.dumps(p, ensure_ascii=False)}\n\n"
            if run_status in TERMINAL_STATUSES or run_status == OrchRunStatus.WAITING.value:
                yield f"event: done\ndata: {json.dumps({'run_id': str(run_id), 'status': run_status})}\n\n"
                return
            await asyncio.sleep(0.5)
