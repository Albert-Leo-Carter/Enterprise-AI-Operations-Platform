"""Controlled LangGraph StateGraph Multi-Agent Orchestrator (Phase 3 M5).

Supports 3 enterprise orchestration patterns compiled as checkpointed LangGraph StateGraphs:
1. `DAG_PIPELINE`: Parallel fan-out, fan-in aggregation, deterministic conditional branching.
2. `SUPERVISOR`: Structured JSON routing via M3 Model Gateway with strict `max_handoffs` & wall-clock guards.
3. `PLANNER_EXECUTOR`: Bounded `PlanStep[]` planning via M3, optional/high-risk plan HITL SoD gate,
   dependency-ordered execution via M4 Agent Engine, and bounded local replanning (`max_replans`).

Zero-lock discipline:
- Every DB write before an external M3/M4 HTTP call uses a short transaction and commits BEFORE HTTP I/O.
- Sub-agent dispatches use deterministic `Idempotency-Key: orch:<orch_run_id>:<node_id>:attempt<n>`.
"""

from __future__ import annotations

import asyncio
import json
import time
from decimal import Decimal
from typing import Any, Literal, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.agent_engine import AgentEngineClient, M4SubAgentResult
from app.clients.model_gateway import ModelGatewayClient
from app.core.errors import BudgetExceededError, ForbiddenError, OrchError, OrchErrorCode
from app.core.iam_auth import OrchIdentity
from app.core.ids import new_uuid, utcnow
from app.core.rls import apply_async_orch_rls_context
from app.core.security import redact_sensitive_text, redact_structure
from app.models.orchestration import OrchRun, OrchRunEvent, OrchSubtaskLink, OrchWorkflowDefinition
from app.runtime.a2a import persist_a2a_message
from app.runtime.budget_guard import MultiCurrencyBudgetGuard
from app.runtime.checkpointer import EAOPOrchCheckpointSaver
from app.runtime.coordinator import OrchCoordinator
from app.runtime.permission_guard import compute_effective_permissions
from app.runtime.state_machine import OrchRunStatus
from app.telemetry.metrics import ORCH_SUBTASKS_TOTAL


class MultiAgentGraphState(TypedDict, total=False):
    # Immutable governance & tracing anchors (validated before each node, NEVER mutated)
    orch_run_id: str
    workflow_id: str
    workflow_version: int
    pattern: Literal["DAG_PIPELINE", "SUPERVISOR", "PLANNER_EXECUTOR"]
    tenant_id: str
    user_id: str
    application_id: str
    trace_id: str
    last_checkpoint_id: str

    # Planning, node progress & A2A artifacts
    goal: str
    plan_steps: list[dict[str, Any]]
    completed_node_ids: list[str]
    active_subtask_runs: dict[str, str]
    node_outputs: dict[str, dict[str, Any]]
    a2a_message_ids: list[str]
    current_node_id: str

    # Lifecycle, approvals & hard budget guard
    status: str
    waiting_reason: str | None
    waiting_approval_id: str | None
    handoff_count: int
    max_handoffs: int
    replan_count: int
    max_replans: int
    budget_limit_decimal: str | None
    budget_currency: str
    accumulated_cost_decimal: str
    accumulated_tokens: int
    cost_by_currency: dict[str, str]
    planner_cost_decimal: str
    subtask_cost_decimal: str
    final_output: dict[str, Any] | None
    error_code: str | None
    error_message: str | None


def _parse_json_object(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    return {}


def _evaluate_edge_condition(condition: str | None, source_output: dict[str, Any]) -> bool:
    if not condition:
        return True
    cond = condition.strip()
    if "==" in cond:
        key, expected = [x.strip() for x in cond.split("==", 1)]
        val = source_output.get(key)
        return str(val).lower() == expected.strip("'\"").lower()
    if "!=" in cond:
        key, expected = [x.strip() for x in cond.split("!=", 1)]
        val = source_output.get(key)
        return str(val).lower() != expected.strip("'\"").lower()
    return bool(source_output.get(cond))


class MultiAgentOrchestrator:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        gateway_client: ModelGatewayClient,
        agent_client: AgentEngineClient,
        coordinator: OrchCoordinator,
    ) -> None:
        self._session_factory = session_factory
        self._gateway = gateway_client
        self._agents = agent_client
        self._coordinator = coordinator

    async def _emit_event(
        self,
        *,
        tenant_id: UUID,
        orch_run_id: UUID,
        workflow_id: UUID,
        user_id: UUID,
        trace_id: str,
        event_type: str,
        node_id: str = "",
        step_number: int = 0,
        checkpoint_id: str | None = None,
        status: str = "INFO",
        latency_ms: int = 0,
        tokens: int = 0,
        payload: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> None:
        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, tenant_id)
            session.add(
                OrchRunEvent(
                    id=new_uuid(),
                    tenant_id=tenant_id,
                    orch_run_id=orch_run_id,
                    workflow_id=workflow_id,
                    user_id=user_id,
                    trace_id=trace_id,
                    event_type=event_type,
                    node_id=node_id[:64],
                    step_number=step_number,
                    checkpoint_id=checkpoint_id,
                    status=status,
                    latency_ms=latency_ms,
                    tokens=tokens,
                    payload=redact_structure(payload or {}),
                    error_message=redact_sensitive_text(error_message)[:512] if error_message else None,
                    created_at=utcnow(),
                )
            )
            await session.commit()

    def _validate_immutable_anchors(
        self, state: MultiAgentGraphState, *, expected_tenant: str, expected_run: str
    ) -> None:
        if state.get("tenant_id") != expected_tenant or state.get("orch_run_id") != expected_run:
            raise ForbiddenError("Immutable governance anchors tampered in graph state")

    async def _dispatch_single_node(
        self,
        *,
        state: MultiAgentGraphState,
        workflow: OrchWorkflowDefinition,
        identity: OrchIdentity,
        node_def: dict[str, Any],
        from_node_id: str,
        instruction: str,
        upstream_summary: dict[str, Any],
        attempt: int,
        budget: MultiCurrencyBudgetGuard,
        fencing_token: int,
    ) -> tuple[str, dict[str, Any], str | None, str | None, int]:
        """Dispatch one specialist node to M4 with short-tx commits, A2A audit, and permission intersection.

        Returns: (status, output_dict, m4_run_id, m4_approval_id, tokens)
        """
        tenant_id = identity.tenant_id
        orch_run_id = UUID(state["orch_run_id"])
        node_id = str(node_def["node_id"])
        node_label = str(node_def.get("label") or node_id)
        agent_code = str(node_def["agent_code"])
        agent_version = int(node_def.get("agent_version") or 1)
        requires_write = bool(node_def.get("requires_write", False))
        idem_key = f"orch:{orch_run_id}:{node_id}:attempt{attempt}"

        # 1. Check if this node already succeeded or is waiting on M4 HITL (crash recovery / resume)
        existing_link: OrchSubtaskLink | None = None
        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, tenant_id)
            existing_link = await session.scalar(
                select(OrchSubtaskLink).where(
                    OrchSubtaskLink.tenant_id == tenant_id,
                    OrchSubtaskLink.orch_run_id == orch_run_id,
                    OrchSubtaskLink.node_id == node_id,
                    OrchSubtaskLink.attempt == attempt,
                )
            )
            if existing_link and existing_link.status == "SUCCEEDED":
                return (
                    "SUCCEEDED",
                    dict(existing_link.output_summary or {}),
                    existing_link.m4_run_id,
                    None,
                    0,
                )

        # 2. If existing subtask was WAITING on M4 HITL, poll M4 first (NO DB tx held during HTTP!)
        if existing_link and existing_link.status == "WAITING" and existing_link.m4_run_id:
            res = await self._agents.get_sub_agent_run(
                m4_run_id=existing_link.m4_run_id,
                bearer_token=identity.raw_bearer_token,
                trace_id=identity.trace_id,
                application_id=identity.application_id,
            )
            return await self._finalize_subtask_result(
                tenant_id=tenant_id,
                orch_run_id=orch_run_id,
                workflow_id=workflow.id,
                identity=identity,
                node_id=node_id,
                from_node_id=from_node_id,
                attempt=attempt,
                res=res,
                elapsed_ms=0,
                budget=budget,
            )

        # 3. Resolve target agent metadata from M4 (NO DB tx held!)
        agent_meta = await self._agents.resolve_agent_by_code(
            agent_code=agent_code,
            bearer_token=identity.raw_bearer_token,
            trace_id=identity.trace_id,
            application_id=identity.application_id,
        )
        if agent_meta is None:
            raise OrchError(
                f"Target M4 agent '{agent_code}' not found in tenant",
                code=OrchErrorCode.AGENT_ENGINE_ERROR,
                status_code=404,
            )

        # 4. Zero-privilege-escalation permission intersection & HQ read-only lock
        effective_perms = compute_effective_permissions(
            user_permissions=identity.permissions,
            workflow_policy_permissions=workflow.policy_permissions,
            target_agent_allowlist=node_def.get("tool_allowlist") or agent_meta.get("tool_permissions") or [],
            node_required_permissions=node_def.get("required_permissions") or [],
            is_hq_supervisory=identity.is_hq_supervisory,
            requires_write=requires_write,
        )

        # 5. Build cropped, redacted A2A TASK_DISPATCH envelope (context isolation: only scoped upstream summary!)
        cropped_payload = {
            "goal": state.get("goal", "")[:1000],
            "instruction": instruction[:1500],
            "upstream_summary": upstream_summary,
            "effective_permissions": effective_perms,
            "readonly_locked": identity.is_hq_supervisory,
        }

        # Short TX #1: persist PENDING subtask link + A2A TASK_DISPATCH BEFORE HTTP call to M4
        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, tenant_id)
            a2a_msg = await persist_a2a_message(
                session,
                tenant_id=tenant_id,
                orch_run_id=orch_run_id,
                trace_id=identity.trace_id,
                from_node_id=from_node_id,
                to_node_id=node_id,
                message_type="TASK_DISPATCH",
                payload=cropped_payload,
                artifact_refs=[state["last_checkpoint_id"]] if state.get("last_checkpoint_id") else [],
            )
            state.setdefault("a2a_message_ids", []).append(str(a2a_msg.id))

            if existing_link is None:
                link = OrchSubtaskLink(
                    id=new_uuid(),
                    tenant_id=tenant_id,
                    orch_run_id=orch_run_id,
                    node_id=node_id,
                    node_label=node_label,
                    target_agent_id=str(agent_meta.get("id") or ""),
                    target_agent_code=agent_code,
                    target_agent_version=int(agent_meta.get("version") or agent_version),
                    idempotency_key=idem_key,
                    attempt=attempt,
                    status="RUNNING",
                    effective_permissions=effective_perms,
                    input_summary=a2a_msg.payload,
                    started_at=utcnow(),
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
                session.add(link)
            else:
                existing_link.status = "RUNNING"
                existing_link.effective_permissions = effective_perms
                existing_link.input_summary = a2a_msg.payload
                existing_link.updated_at = utcnow()
            await session.commit()

        await self._emit_event(
            tenant_id=tenant_id,
            orch_run_id=orch_run_id,
            workflow_id=workflow.id,
            user_id=identity.user_id,
            trace_id=identity.trace_id,
            event_type="SUBTASK_DISPATCHED",
            node_id=node_id,
            status="RUNNING",
            payload={"agent_code": agent_code, "idempotency_key": idem_key, "attempt": attempt, "fencing_token": fencing_token},
        )

        # 6. External HTTP call to M4 Agent Engine (ZERO DB transactions or locks held!)
        prompt_text = (
            f"[EAOP Orchestration {orch_run_id} | Node {node_id}]\n"
            f"Task: {instruction}\n"
            f"Scoped Context: {json.dumps(redact_structure(upstream_summary), ensure_ascii=False)[:2000]}"
        )
        t0 = time.perf_counter()
        res = await self._agents.dispatch_sub_agent(
            agent_id=str(agent_meta["id"]),
            agent_code=agent_code,
            prompt=prompt_text,
            idempotency_key=idem_key,
            bearer_token=identity.raw_bearer_token,
            trace_id=identity.trace_id,
            application_id=identity.application_id,
            session_id=str(orch_run_id),
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        return await self._finalize_subtask_result(
            tenant_id=tenant_id,
            orch_run_id=orch_run_id,
            workflow_id=workflow.id,
            identity=identity,
            node_id=node_id,
            from_node_id=from_node_id,
            attempt=attempt,
            res=res,
            elapsed_ms=elapsed_ms,
            budget=budget,
        )

    async def _finalize_subtask_result(
        self,
        *,
        tenant_id: UUID,
        orch_run_id: UUID,
        workflow_id: UUID,
        identity: OrchIdentity,
        node_id: str,
        from_node_id: str,
        attempt: int,
        res: M4SubAgentResult,
        elapsed_ms: int,
        budget: MultiCurrencyBudgetGuard,
    ) -> tuple[str, dict[str, Any], str | None, str | None, int]:
        redacted_out = redact_structure(res.output_payload)

        # Short TX #2: update OrchSubtaskLink + persist A2A ARTIFACT_HANDOFF / ESCALATION
        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, tenant_id)
            link = await session.scalar(
                select(OrchSubtaskLink).where(
                    OrchSubtaskLink.tenant_id == tenant_id,
                    OrchSubtaskLink.orch_run_id == orch_run_id,
                    OrchSubtaskLink.node_id == node_id,
                    OrchSubtaskLink.attempt == attempt,
                )
            )
            if link:
                link.m4_run_id = res.m4_run_id
                link.status = res.status
                link.output_summary = redacted_out
                link.m4_approval_id = res.waiting_approval_id
                link.cost_decimal = res.total_cost
                link.currency = res.currency
                link.tokens = res.total_tokens
                if elapsed_ms > 0:
                    link.latency_ms = elapsed_ms
                link.error_code = res.error_code
                link.error_message = redact_sensitive_text(res.error_message)[:512] if res.error_message else None
                if res.status in {"SUCCEEDED", "FAILED", "CANCELLED"}:
                    link.completed_at = utcnow()
                link.updated_at = utcnow()

            msg_type = "ARTIFACT_HANDOFF" if res.status == "SUCCEEDED" else "ESCALATION"
            await persist_a2a_message(
                session,
                tenant_id=tenant_id,
                orch_run_id=orch_run_id,
                trace_id=identity.trace_id,
                from_node_id=node_id,
                to_node_id=from_node_id,
                to_agent_run_id=res.m4_run_id,
                message_type=msg_type,
                payload={"status": res.status, "output": redacted_out, "error_code": res.error_code},
                artifact_refs=[f"m4-run-{res.m4_run_id}"] if res.m4_run_id else [],
            )
            await session.commit()

        ORCH_SUBTASKS_TOTAL.labels(status=res.status).inc()
        await self._emit_event(
            tenant_id=tenant_id,
            orch_run_id=orch_run_id,
            workflow_id=workflow_id,
            user_id=identity.user_id,
            trace_id=identity.trace_id,
            event_type="SUBTASK_FINISHED",
            node_id=node_id,
            status=res.status,
            latency_ms=elapsed_ms,
            tokens=res.total_tokens,
            payload={"m4_run_id": res.m4_run_id, "cost": f"{res.total_cost:.6f}", "currency": res.currency},
            error_message=res.error_message,
        )

        # Accumulate cost & trigger budget circuit breaker if exceeded
        budget.add_cost(amount=res.total_cost, currency=res.currency, source="subtask")
        return (res.status, redacted_out, res.m4_run_id, res.waiting_approval_id, res.total_tokens)

    async def execute_run(
        self,
        *,
        run: OrchRun,
        workflow: OrchWorkflowDefinition,
        identity: OrchIdentity,
        fencing_token: int,
    ) -> MultiAgentGraphState:
        """Compile & execute the appropriate controlled LangGraph StateGraph for this run."""
        budget = MultiCurrencyBudgetGuard(
            budget_limit=run.budget_limit_decimal,
            budget_currency=run.budget_currency,
            initial_by_currency=run.cost_by_currency,
            initial_planner_cost=run.planner_cost_decimal,
            initial_subtask_cost=run.subtask_cost_decimal,
        )
        started_mono = time.monotonic()
        max_wall_s = max(10, int(run.max_wall_seconds or workflow.max_wall_seconds or 300))

        def _check_wall_timeout() -> None:
            if (time.monotonic() - started_mono) > max_wall_s:
                raise OrchError(
                    f"Orchestration wall-clock timeout exceeded ({max_wall_s}s)",
                    code=OrchErrorCode.RUN_TIMEOUT,
                    status_code=504,
                )

        async def _check_cancelled() -> None:
            if await self._coordinator.is_cancel_signalled(run.id):
                raise OrchError(
                    "Orchestration run cancelled by signal",
                    code=OrchErrorCode.RUN_CANCELLED,
                    status_code=409,
                )

        def _sync_budget_to_state(state: MultiAgentGraphState, extra_tokens: int = 0) -> None:
            state["accumulated_tokens"] = int(state.get("accumulated_tokens") or 0) + extra_tokens
            state["accumulated_cost_decimal"] = f"{budget.total_in_budget_currency():.6f}"
            state["planner_cost_decimal"] = f"{budget.planner_cost:.6f}"
            state["subtask_cost_decimal"] = f"{budget.subtask_cost:.6f}"
            state["cost_by_currency"] = budget.as_currency_dict()

        checkpointer = EAOPOrchCheckpointSaver(
            self._session_factory,
            tenant_id=identity.tenant_id,
            orch_run_id=run.id,
        )

        pattern = run.pattern
        expected_tenant = str(identity.tenant_id)
        expected_run = str(run.id)

        # ------------------------------------------------------------------
        # Pattern 1: DAG_PIPELINE (parallel fan-out, fan-in, conditional edges)
        # ------------------------------------------------------------------
        if pattern == "DAG_PIPELINE":
            async def dag_wave_executor(state: MultiAgentGraphState) -> MultiAgentGraphState:
                self._validate_immutable_anchors(state, expected_tenant=expected_tenant, expected_run=expected_run)
                nodes: list[dict[str, Any]] = list((workflow.graph_spec or {}).get("nodes") or [])
                edges: list[dict[str, Any]] = list((workflow.graph_spec or {}).get("edges") or [])
                node_map = {str(n["node_id"]): n for n in nodes}

                # Build dependency map from edges and explicit depends_on
                incoming: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_map}
                for e in edges:
                    tgt = str(e.get("target") or "")
                    if tgt in incoming:
                        incoming[tgt].append(e)
                for n in nodes:
                    nid = str(n["node_id"])
                    for dep in n.get("depends_on") or []:
                        if not any(e.get("source") == dep for e in incoming[nid]):
                            incoming[nid].append({"source": dep, "target": nid, "condition": None})

                completed = list(state.get("completed_node_ids") or [])
                outputs = dict(state.get("node_outputs") or {})
                active_runs = dict(state.get("active_subtask_runs") or {})
                skipped: set[str] = set()

                for _wave in range(len(node_map) + 2):
                    await _check_cancelled()
                    _check_wall_timeout()

                    ready: list[dict[str, Any]] = []
                    for nid, ndef in node_map.items():
                        if nid in completed or nid in skipped:
                            continue
                        inc = incoming[nid]
                        if not inc:
                            ready.append(ndef)
                            continue
                        # Check if all upstream sources are resolved
                        if all(str(e["source"]) in completed or str(e["source"]) in skipped for e in inc):
                            # Conditional branch check: at least one incoming edge condition matches
                            cond_ok = any(
                                str(e["source"]) in completed
                                and _evaluate_edge_condition(e.get("condition"), outputs.get(str(e["source"]), {}))
                                for e in inc
                            )
                            if cond_ok:
                                ready.append(ndef)
                            else:
                                skipped.add(nid)

                    if not ready:
                        break

                    # Parallel fan-out within the DAG wave
                    async def _run_one(ndef: dict[str, Any]) -> tuple[str, str, dict[str, Any], str | None, str | None, int]:
                        nid = str(ndef["node_id"])
                        ups = {
                            str(e["source"]): outputs.get(str(e["source"]), {})
                            for e in incoming[nid]
                            if str(e["source"]) in outputs
                        }
                        instr = str(ndef.get("prompt_template") or state.get("goal") or "")
                        st, out, m4_id, appr_id, toks = await self._dispatch_single_node(
                            state=state,
                            workflow=workflow,
                            identity=identity,
                            node_def=ndef,
                            from_node_id="dag_orchestrator",
                            instruction=instr,
                            upstream_summary=ups,
                            attempt=1,
                            budget=budget,
                            fencing_token=fencing_token,
                        )
                        return nid, st, out, m4_id, appr_id, toks

                    results = await asyncio.gather(*[_run_one(ndef) for ndef in ready])
                    for nid, st, out, m4_id, appr_id, toks in results:
                        state["current_node_id"] = nid
                        if m4_id:
                            active_runs[nid] = m4_id
                        _sync_budget_to_state(state, extra_tokens=toks)
                        if st == "WAITING":
                            state["status"] = OrchRunStatus.WAITING.value
                            state["waiting_reason"] = "SUBTASK_HITL"
                            state["waiting_approval_id"] = appr_id
                            state["completed_node_ids"] = completed
                            state["node_outputs"] = outputs
                            state["active_subtask_runs"] = active_runs
                            return state
                        if st != "SUCCEEDED":
                            state["status"] = OrchRunStatus.FAILED.value
                            state["error_code"] = OrchErrorCode.AGENT_ENGINE_ERROR.value
                            state["error_message"] = f"DAG node '{nid}' ended with status {st}"
                            state["completed_node_ids"] = completed
                            state["node_outputs"] = outputs
                            state["active_subtask_runs"] = active_runs
                            return state
                        completed.append(nid)
                        outputs[nid] = out

                state["completed_node_ids"] = completed
                state["node_outputs"] = outputs
                state["active_subtask_runs"] = active_runs
                state["status"] = OrchRunStatus.SUCCEEDED.value
                state["final_output"] = {
                    "pattern": "DAG_PIPELINE",
                    "completed_nodes": completed,
                    "skipped_nodes": sorted(skipped),
                    "outputs": outputs,
                }
                return state

            builder = StateGraph(MultiAgentGraphState)
            builder.add_node("dag_wave_executor", dag_wave_executor)
            builder.add_edge(START, "dag_wave_executor")
            builder.add_edge("dag_wave_executor", END)
            graph = builder.compile(checkpointer=checkpointer)

        # ------------------------------------------------------------------
        # Pattern 2: SUPERVISOR (M3 JSON routing + bounded handoffs)
        # ------------------------------------------------------------------
        elif pattern == "SUPERVISOR":
            async def supervisor_router(state: MultiAgentGraphState) -> MultiAgentGraphState:
                self._validate_immutable_anchors(state, expected_tenant=expected_tenant, expected_run=expected_run)
                await _check_cancelled()
                _check_wall_timeout()

                nodes: list[dict[str, Any]] = list((workflow.graph_spec or {}).get("nodes") or [])
                node_map = {str(n["node_id"]): n for n in nodes}
                completed = list(state.get("completed_node_ids") or [])
                outputs = dict(state.get("node_outputs") or {})
                active_runs = dict(state.get("active_subtask_runs") or {})
                handoffs = int(state.get("handoff_count") or 0)
                max_handoffs = int(state.get("max_handoffs") or workflow.max_handoffs or 8)

                while True:
                    await _check_cancelled()
                    _check_wall_timeout()
                    if handoffs >= max_handoffs:
                        raise OrchError(
                            f"Supervisor handoff limit exceeded ({handoffs}/{max_handoffs})",
                            code=OrchErrorCode.HANDOFF_LIMIT_EXCEEDED,
                            status_code=409,
                        )

                    meta_json = json.dumps(
                        {"candidates": list(node_map.keys()), "completed": completed},
                        ensure_ascii=False,
                    )
                    messages = [
                        {
                            "role": "system",
                            "content": (
                                "SUPERVISOR_ROUTING_MODE: Return strict JSON "
                                '{"done": bool, "next_node": str|null, "instruction": str, "final_summary": str}.'
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Goal: {state.get('goal', '')}\nCANDIDATE_NODES:{meta_json}",
                        },
                    ]
                    plan_res = await self._gateway.chat_completion(
                        bearer_token=identity.raw_bearer_token,
                        trace_id=identity.trace_id,
                        application_id=identity.application_id,
                        messages=messages,
                        model_policy=workflow.model_policy or {},
                    )
                    budget.add_cost(amount=plan_res.total_cost, currency=plan_res.currency, source="planner")
                    _sync_budget_to_state(state, extra_tokens=plan_res.total_tokens)

                    decision = _parse_json_object(plan_res.content)
                    if decision.get("done") or not decision.get("next_node"):
                        state["completed_node_ids"] = completed
                        state["node_outputs"] = outputs
                        state["active_subtask_runs"] = active_runs
                        state["handoff_count"] = handoffs
                        state["status"] = OrchRunStatus.SUCCEEDED.value
                        state["final_output"] = {
                            "pattern": "SUPERVISOR",
                            "summary": str(decision.get("final_summary") or "Supervisor completed"),
                            "handoff_count": handoffs,
                            "outputs": outputs,
                        }
                        return state

                    next_nid = str(decision["next_node"])
                    if next_nid not in node_map:
                        raise OrchError(
                            f"Supervisor selected unknown specialist node '{next_nid}'",
                            code=OrchErrorCode.VALIDATION_ERROR,
                            status_code=422,
                        )

                    handoffs += 1
                    state["handoff_count"] = handoffs
                    state["current_node_id"] = next_nid
                    st, out, m4_id, appr_id, toks = await self._dispatch_single_node(
                        state=state,
                        workflow=workflow,
                        identity=identity,
                        node_def=node_map[next_nid],
                        from_node_id="supervisor",
                        instruction=str(decision.get("instruction") or state.get("goal") or ""),
                        upstream_summary={"previous_outputs": {k: outputs[k] for k in completed[-2:] if k in outputs}},
                        attempt=handoffs,
                        budget=budget,
                        fencing_token=fencing_token,
                    )
                    if m4_id:
                        active_runs[next_nid] = m4_id
                    _sync_budget_to_state(state, extra_tokens=toks)

                    if st == "WAITING":
                        state["status"] = OrchRunStatus.WAITING.value
                        state["waiting_reason"] = "SUBTASK_HITL"
                        state["waiting_approval_id"] = appr_id
                        state["completed_node_ids"] = completed
                        state["node_outputs"] = outputs
                        state["active_subtask_runs"] = active_runs
                        return state
                    if st != "SUCCEEDED":
                        state["status"] = OrchRunStatus.FAILED.value
                        state["error_code"] = OrchErrorCode.AGENT_ENGINE_ERROR.value
                        state["error_message"] = f"Supervisor specialist '{next_nid}' failed ({st})"
                        state["completed_node_ids"] = completed
                        state["node_outputs"] = outputs
                        state["active_subtask_runs"] = active_runs
                        return state
                    if next_nid not in completed:
                        completed.append(next_nid)
                    outputs[next_nid] = out

            builder = StateGraph(MultiAgentGraphState)
            builder.add_node("supervisor_router", supervisor_router)
            builder.add_edge(START, "supervisor_router")
            builder.add_edge("supervisor_router", END)
            graph = builder.compile(checkpointer=checkpointer)

        # ------------------------------------------------------------------
        # Pattern 3: PLANNER_EXECUTOR (bounded plan + HITL gate + local replan)
        # ------------------------------------------------------------------
        else:
            async def planner_node(state: MultiAgentGraphState) -> MultiAgentGraphState:
                self._validate_immutable_anchors(state, expected_tenant=expected_tenant, expected_run=expected_run)
                await _check_cancelled()
                _check_wall_timeout()

                # Skip planning if plan already exists (resuming after PLAN_APPROVAL or crash recovery)
                if state.get("plan_steps"):
                    return state

                spec = workflow.graph_spec or {}
                avail_agents = [str(n["agent_code"]) for n in (spec.get("nodes") or [])] or ["reconcile_analyst"]
                has_write = any(bool(n.get("requires_write")) for n in (spec.get("nodes") or [])) or bool(
                    spec.get("requires_write", False)
                )
                planner_meta = json.dumps(
                    {"available_agents": avail_agents, "requires_write": has_write},
                    ensure_ascii=False,
                )
                messages = [
                    {
                        "role": "system",
                        "content": (
                            "PLANNER_EXECUTION_MODE: Return strict JSON "
                            '{"plan_steps": [{"step_id", "label", "target_agent_code", "depends_on", "expected_output_schema", "requires_write"}]}.'
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Goal: {state.get('goal', '')}\nPLANNER_SPEC:{planner_meta}",
                    },
                ]
                plan_res = await self._gateway.chat_completion(
                    bearer_token=identity.raw_bearer_token,
                    trace_id=identity.trace_id,
                    application_id=identity.application_id,
                    messages=messages,
                    model_policy=workflow.model_policy or {},
                )
                budget.add_cost(amount=plan_res.total_cost, currency=plan_res.currency, source="planner")
                _sync_budget_to_state(state, extra_tokens=plan_res.total_tokens)

                parsed = _parse_json_object(plan_res.content)
                steps = list(parsed.get("plan_steps") or [])
                if not steps:
                    steps = [
                        {
                            "step_id": "step_1",
                            "label": f"Execute {avail_agents[0]}",
                            "target_agent_code": avail_agents[0],
                            "depends_on": [],
                            "expected_output_schema": {"summary": "string"},
                            "requires_write": has_write,
                        }
                    ]

                # HQ supervisory read-only session MUST reject write plans immediately
                if identity.is_hq_supervisory and any(bool(s.get("requires_write")) for s in steps):
                    raise ForbiddenError(
                        "Group HQ supervisory session cannot execute a write/mutating orchestration plan",
                        code=OrchErrorCode.HQ_READONLY_VIOLATION,
                    )

                state["plan_steps"] = steps
                state["current_node_id"] = "planner"

                # Plan-level HITL gate if workflow requires approval or any step performs cross-system write
                needs_approval = bool(
                    workflow.require_plan_approval
                    or run.plan_approval_status == "PENDING"
                    or any(bool(s.get("requires_write")) for s in steps)
                )
                if needs_approval and run.plan_approval_status != "APPROVED":
                    state["status"] = OrchRunStatus.WAITING.value
                    state["waiting_reason"] = "PLAN_APPROVAL"
                    state["waiting_approval_id"] = f"plan-{run.id}"
                return state

            def _route_after_planner(state: MultiAgentGraphState) -> str:
                if state.get("status") == OrchRunStatus.WAITING.value:
                    return END
                return "executor_node"

            async def executor_node(state: MultiAgentGraphState) -> MultiAgentGraphState:
                self._validate_immutable_anchors(state, expected_tenant=expected_tenant, expected_run=expected_run)
                steps = list(state.get("plan_steps") or [])
                completed = list(state.get("completed_node_ids") or [])
                outputs = dict(state.get("node_outputs") or {})
                active_runs = dict(state.get("active_subtask_runs") or {})
                replan_count = int(state.get("replan_count") or 0)
                max_replans = int(state.get("max_replans") or workflow.max_replans or 2)

                node_spec_by_agent = {
                    str(n["agent_code"]): n for n in ((workflow.graph_spec or {}).get("nodes") or [])
                }

                step_map = {str(s["step_id"]): s for s in steps}
                for _wave in range(len(step_map) + max_replans + 2):
                    await _check_cancelled()
                    _check_wall_timeout()

                    ready_steps = [
                        s
                        for sid, s in step_map.items()
                        if sid not in completed and all(dep in completed for dep in (s.get("depends_on") or []))
                    ]
                    if not ready_steps:
                        break

                    for s in ready_steps:
                        sid = str(s["step_id"])
                        ag_code = str(s["target_agent_code"])
                        base_node = node_spec_by_agent.get(ag_code, {})
                        ndef = {
                            "node_id": sid,
                            "label": str(s.get("label") or sid),
                            "agent_code": ag_code,
                            "agent_version": int(base_node.get("agent_version") or 1),
                            "required_permissions": base_node.get("required_permissions") or [],
                            "tool_allowlist": base_node.get("tool_allowlist") or [],
                            "requires_write": bool(s.get("requires_write", False)),
                        }
                        attempt = 1
                        while True:
                            state["current_node_id"] = sid
                            ups = {dep: outputs.get(dep, {}) for dep in (s.get("depends_on") or []) if dep in outputs}
                            st, out, m4_id, appr_id, toks = await self._dispatch_single_node(
                                state=state,
                                workflow=workflow,
                                identity=identity,
                                node_def=ndef,
                                from_node_id="planner_executor",
                                instruction=f"{s.get('label', sid)} for goal: {state.get('goal', '')}",
                                upstream_summary=ups,
                                attempt=attempt,
                                budget=budget,
                                fencing_token=fencing_token,
                            )
                            if m4_id:
                                active_runs[sid] = m4_id
                            _sync_budget_to_state(state, extra_tokens=toks)

                            if st == "WAITING":
                                state["status"] = OrchRunStatus.WAITING.value
                                state["waiting_reason"] = "SUBTASK_HITL"
                                state["waiting_approval_id"] = appr_id
                                state["completed_node_ids"] = completed
                                state["node_outputs"] = outputs
                                state["active_subtask_runs"] = active_runs
                                state["replan_count"] = replan_count
                                return state
                            if st == "SUCCEEDED":
                                completed.append(sid)
                                outputs[sid] = out
                                break
                            # Local replanning on single-step failure (bounded by max_replans <= 2)
                            if replan_count < max_replans:
                                replan_count += 1
                                attempt += 1
                                state["replan_count"] = replan_count
                                await self._emit_event(
                                    tenant_id=identity.tenant_id,
                                    orch_run_id=run.id,
                                    workflow_id=workflow.id,
                                    user_id=identity.user_id,
                                    trace_id=identity.trace_id,
                                    event_type="LOCAL_REPLAN_TRIGGERED",
                                    node_id=sid,
                                    status="WARNING",
                                    payload={"replan_count": replan_count, "attempt": attempt},
                                )
                                continue
                            state["status"] = OrchRunStatus.FAILED.value
                            state["error_code"] = OrchErrorCode.REPLAN_LIMIT_EXCEEDED.value
                            state["error_message"] = f"Step '{sid}' failed after {replan_count} local replans"
                            state["completed_node_ids"] = completed
                            state["node_outputs"] = outputs
                            state["active_subtask_runs"] = active_runs
                            state["replan_count"] = replan_count
                            return state

                state["completed_node_ids"] = completed
                state["node_outputs"] = outputs
                state["active_subtask_runs"] = active_runs
                state["replan_count"] = replan_count
                state["status"] = OrchRunStatus.SUCCEEDED.value
                state["final_output"] = {
                    "pattern": "PLANNER_EXECUTOR",
                    "plan_steps": steps,
                    "completed_nodes": completed,
                    "replan_count": replan_count,
                    "outputs": outputs,
                }
                return state

            builder = StateGraph(MultiAgentGraphState)
            builder.add_node("planner_node", planner_node)
            builder.add_node("executor_node", executor_node)
            builder.add_edge(START, "planner_node")
            builder.add_conditional_edges("planner_node", _route_after_planner, {"executor_node": "executor_node", END: END})
            builder.add_edge("executor_node", END)
            graph = builder.compile(checkpointer=checkpointer)

        initial_state: MultiAgentGraphState = {
            "orch_run_id": str(run.id),
            "workflow_id": str(workflow.id),
            "workflow_version": int(run.workflow_version),
            "pattern": run.pattern,  # type: ignore[typeddict-item]
            "tenant_id": str(identity.tenant_id),
            "user_id": str(identity.user_id),
            "application_id": identity.application_id,
            "trace_id": identity.trace_id,
            "last_checkpoint_id": str(run.current_checkpoint_id or ""),
            "goal": run.goal,
            "plan_steps": list(run.plan_steps or []),
            "completed_node_ids": list(run.completed_node_ids or []),
            "active_subtask_runs": {},
            "node_outputs": dict(run.node_outputs or {}),
            "a2a_message_ids": [],
            "current_node_id": str(run.current_node_id or ""),
            "status": OrchRunStatus.RUNNING.value,
            "waiting_reason": None,
            "waiting_approval_id": None,
            "handoff_count": int(run.handoff_count or 0),
            "max_handoffs": int(run.max_handoffs or workflow.max_handoffs or 8),
            "replan_count": int(run.replan_count or 0),
            "max_replans": int(run.max_replans or workflow.max_replans or 2),
            "budget_limit_decimal": f"{run.budget_limit_decimal:.6f}" if run.budget_limit_decimal is not None else None,
            "budget_currency": run.budget_currency,
            "accumulated_cost_decimal": f"{budget.total_in_budget_currency():.6f}",
            "accumulated_tokens": int(run.total_tokens or 0),
            "cost_by_currency": budget.as_currency_dict(),
            "planner_cost_decimal": f"{budget.planner_cost:.6f}",
            "subtask_cost_decimal": f"{budget.subtask_cost:.6f}",
            "final_output": None,
            "error_code": None,
            "error_message": None,
        }

        config = {"configurable": {"thread_id": str(run.id), "checkpoint_ns": ""}}
        try:
            final_state = await graph.ainvoke(initial_state, config=config)
            latest_tuple = await checkpointer.aget_tuple(config)
            if latest_tuple is not None:
                final_state["last_checkpoint_id"] = str(latest_tuple.config["configurable"].get("checkpoint_id") or "")
            return final_state
        except BudgetExceededError as exc:
            initial_state["status"] = OrchRunStatus.FAILED.value
            initial_state["error_code"] = OrchErrorCode.BUDGET_EXCEEDED.value
            initial_state["error_message"] = exc.message
            _sync_budget_to_state(initial_state)
            return initial_state
        except OrchError as exc:
            if exc.code == OrchErrorCode.RUN_CANCELLED.value:
                initial_state["status"] = OrchRunStatus.CANCELLED.value
            elif exc.code == OrchErrorCode.RUN_TIMEOUT.value:
                initial_state["status"] = OrchRunStatus.TIMEOUT.value
            else:
                initial_state["status"] = OrchRunStatus.FAILED.value
            initial_state["error_code"] = exc.code
            initial_state["error_message"] = redact_sensitive_text(exc.message)[:512]
            _sync_budget_to_state(initial_state)
            return initial_state
        except Exception as exc:
            initial_state["status"] = OrchRunStatus.FAILED.value
            initial_state["error_code"] = OrchErrorCode.VALIDATION_ERROR.value
            initial_state["error_message"] = redact_sensitive_text(f"{exc.__class__.__name__}: {exc}")[:512]
            _sync_budget_to_state(initial_state)
            return initial_state
