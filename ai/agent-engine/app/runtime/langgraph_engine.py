"""LangGraph 1.3.4 StateGraph single-Agent runtime with PG16 Checkpoints, Tool IAM gate & HITL pause/resume."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal, TypedDict
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.model_gateway import ModelGatewayClient, get_model_gateway_client
from app.core.errors import AgentErrorCode, AgentEngineError, ConflictError, ForbiddenError
from app.core.iam_auth import AgentIdentity
from app.core.rls import apply_async_agent_rls_context
from app.core.security import canonical_tool_args_sha256, redact_sensitive_structure, redact_sensitive_text
from app.models.agent import AgentApproval, AgentDefinition, AgentRun, AgentRunEvent
from app.runtime.checkpointer import EAOPDatabaseCheckpointSaver
from app.runtime.context_manager import (
    load_short_term_session_context,
    save_short_term_session_summary,
    summarize_tool_result,
    trim_messages_to_budget,
)
from app.runtime.coordinator import RunCoordinator, RunLease
from app.runtime.state_machine import AgentRunStatus
from app.tools.executor import ToolExecutor


class AgentGraphState(TypedDict, total=False):
    # Immutable governance & correlation fields (NEVER overwritten by LLM/tool output)
    run_id: str
    agent_id: str
    agent_version: int
    tenant_id: str
    user_id: str
    application_id: str
    trace_id: str
    last_checkpoint_id: str

    # Runtime execution state
    messages: list[dict[str, Any]]
    current_node: str
    completed_nodes: list[str]
    step_count: int
    max_steps: int
    pending_tool_calls: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    approved_approval_id: str | None
    approved_tool_name: str | None
    approved_tool_call_map: dict[str, str]
    waiting_approval_id: str | None
    waiting_approval_ids: list[str]
    final_answer: str
    status: str
    error_code: str | None
    error_message: str | None

    # Accumulated model telemetry from M3 Model Gateway
    input_tokens: int
    output_tokens: int
    tokens_used: int
    cost_decimal: str
    currency: str
    costs_by_currency: dict[str, str]
    context_summary: str


async def _append_run_event(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    identity: AgentIdentity,
    run_id: UUID,
    agent_id: UUID,
    event_type: str,
    node_name: str,
    step_number: int,
    status: str,
    latency_ms: int = 0,
    tokens: int = 0,
    checkpoint_id: str | None = None,
    payload: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> None:
    async with session_factory() as session:
        await apply_async_agent_rls_context(session, identity.tenant_id)
        session.add(
            AgentRunEvent(
                tenant_id=identity.tenant_id,
                run_id=run_id,
                agent_id=agent_id,
                user_id=identity.user_id,
                trace_id=identity.trace_id,
                event_type=event_type,
                node_name=node_name,
                step_number=step_number,
                checkpoint_id=checkpoint_id,
                status=status,
                latency_ms=latency_ms,
                tokens=tokens,
                payload=redact_sensitive_structure(payload or {}),
                error_message=redact_sensitive_text(error_message)[:500] if error_message else None,
            )
        )
        await session.commit()


class LangGraphAgentRunner:
    """Compiles and executes a tenant-locked single-Agent StateGraph backed by PG16 checkpoints."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        identity: AgentIdentity,
        agent: AgentDefinition,
        run: AgentRun,
        lease: RunLease,
        coordinator: RunCoordinator,
        model_client: ModelGatewayClient | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.identity = identity
        self.agent = agent
        self.run = run
        self.lease = lease
        self.coordinator = coordinator
        self.model_client = model_client or get_model_gateway_client()
        self.tool_executor = tool_executor or ToolExecutor()
        self.started_monotonic = time.monotonic()
        self.checkpointer = EAOPDatabaseCheckpointSaver(
            session_factory, tenant_id=identity.tenant_id, run_id=run.id
        )

    def _assert_tenant_immutable(self, state: AgentGraphState) -> None:
        if state.get("tenant_id") != str(self.identity.tenant_id):
            raise ForbiddenError("Immutable tenant_id lock violated inside Agent state")

    async def _check_cancel_or_timeout(self) -> tuple[str | None, str | None]:
        if await self.coordinator.is_cancel_signalled(self.run.id):
            return AgentRunStatus.CANCELLED, "Run cancelled by user signal"
        elapsed = time.monotonic() - self.started_monotonic
        if elapsed > float(self.run.timeout_seconds):
            return AgentRunStatus.TIMEOUT, f"Run exceeded timeout of {self.run.timeout_seconds}s"
        await self.coordinator.heartbeat_lease(self.lease)
        # M4-05: Synchronously renew DB lease_expires_at guarded by our fencing_token
        new_expiry = datetime.now(timezone.utc) + timedelta(seconds=self.lease.ttl_seconds)
        async with self.session_factory() as hb_session:
            await apply_async_agent_rls_context(hb_session, self.identity.tenant_id)
            upd = await hb_session.execute(
                update(AgentRun)
                .where(
                    AgentRun.tenant_id == self.identity.tenant_id,
                    AgentRun.id == self.run.id,
                    AgentRun.fencing_token == self.lease.fencing_token,
                )
                .values(lease_expires_at=new_expiry, updated_at=datetime.now(timezone.utc))
            )
            await hb_session.commit()
            if upd.rowcount == 0:
                raise ConflictError(
                    f"Lease heartbeat rejected: stale fencing_token={self.lease.fencing_token}",
                    code=AgentErrorCode.STALE_FENCING_TOKEN,
                )
        return None, None

    def _build_graph(self):
        builder = StateGraph(AgentGraphState)
        builder.add_node("prepare_context", self._node_prepare_context)
        builder.add_node("reason_model", self._node_reason_model)
        builder.add_node("tool_policy_gate", self._node_tool_policy_gate)
        builder.add_node("execute_tools", self._node_execute_tools)
        builder.add_node("finalize_run", self._node_finalize_run)

        builder.add_edge(START, "prepare_context")
        builder.add_conditional_edges(
            "prepare_context",
            self._route_after_prepare,
            {"reason_model": "reason_model", "tool_policy_gate": "tool_policy_gate", "finalize_run": "finalize_run"},
        )
        builder.add_conditional_edges(
            "reason_model",
            self._route_after_reason,
            {"tool_policy_gate": "tool_policy_gate", "finalize_run": "finalize_run"},
        )
        builder.add_conditional_edges(
            "tool_policy_gate",
            self._route_after_gate,
            {"execute_tools": "execute_tools", "finalize_run": "finalize_run", "wait_human": END},
        )
        builder.add_conditional_edges(
            "execute_tools",
            self._route_after_tools,
            {"reason_model": "reason_model", "finalize_run": "finalize_run"},
        )
        builder.add_edge("finalize_run", END)
        return builder.compile(checkpointer=self.checkpointer)

    async def _node_prepare_context(self, state: AgentGraphState) -> dict[str, Any]:
        self._assert_tenant_immutable(state)
        t0 = time.perf_counter()
        abort_status, abort_msg = await self._check_cancel_or_timeout()
        if abort_status:
            return {"status": abort_status, "error_message": abort_msg, "current_node": "prepare_context"}

        # If resuming directly into an approved pending tool call or already-computed answer, skip redundant context reload
        completed = list(state.get("completed_nodes") or [])
        if state.get("approved_approval_id") and state.get("pending_tool_calls"):
            await _append_run_event(
                self.session_factory,
                identity=self.identity,
                run_id=self.run.id,
                agent_id=self.agent.id,
                event_type="CHECKPOINT_RESUMED",
                node_name="prepare_context",
                step_number=int(state.get("step_count", 0)),
                status="INFO",
                payload={"approved_approval_id": state.get("approved_approval_id")},
            )
            return {"current_node": "prepare_context", "status": AgentRunStatus.RUNNING, "waiting_approval_id": None}

        if state.get("final_answer") and not state.get("pending_tool_calls"):
            await _append_run_event(
                self.session_factory,
                identity=self.identity,
                run_id=self.run.id,
                agent_id=self.agent.id,
                event_type="CHECKPOINT_RESUMED_SKIP_COMPLETED",
                node_name="prepare_context",
                step_number=int(state.get("step_count", 0)),
                status="INFO",
                payload={"skipped_nodes": ["prepare_context", "reason_model", "execute_tools"]},
            )
            return {"current_node": "prepare_context", "status": AgentRunStatus.RUNNING}

        if "prepare_context" in completed and state.get("messages"):
            await _append_run_event(
                self.session_factory,
                identity=self.identity,
                run_id=self.run.id,
                agent_id=self.agent.id,
                event_type="CHECKPOINT_RESUMED",
                node_name="prepare_context",
                step_number=int(state.get("step_count", 0)),
                status="INFO",
                payload={"reused_prepared_context": True},
            )
            return {"current_node": "prepare_context", "status": AgentRunStatus.RUNNING}

        cfg = self.agent.configuration or {}
        memory_enabled = bool(cfg.get("memory_enabled", True))
        if memory_enabled and self.run.session_id:
            async with self.session_factory() as session:
                short_ctx = await load_short_term_session_context(
                    session,
                    tenant_id=self.identity.tenant_id,
                    user_id=self.run.user_id,
                    agent_id=self.agent.id,
                    session_id=self.run.session_id,
                    memory_enabled=memory_enabled,
                )
        else:
            short_ctx = ""

        messages = list(state.get("messages") or [])
        if not any(m.get("role") == "system" for m in messages):
            sys_prompt = self.agent.system_prompt or f"You are EAOP enterprise agent '{self.agent.agent_name}'."
            if short_ctx:
                sys_prompt += f"\n\n[Session Context Summary]\n{short_ctx}"
            messages.insert(0, {"role": "system", "content": sys_prompt})

        trimmed = trim_messages_to_budget(
            messages,
            max_messages=int(cfg.get("max_context_messages", 20)),
            max_token_budget=int(cfg.get("max_token_budget", 16000)),
        )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        await _append_run_event(
            self.session_factory,
            identity=self.identity,
            run_id=self.run.id,
            agent_id=self.agent.id,
            event_type="NODE_COMPLETED",
            node_name="prepare_context",
            step_number=int(state.get("step_count", 0)),
            status="SUCCEEDED",
            latency_ms=latency_ms,
            payload={"message_count": len(trimmed), "has_session_context": bool(short_ctx)},
        )
        return {
            "messages": trimmed,
            "current_node": "prepare_context",
            "completed_nodes": [*completed, "prepare_context"] if "prepare_context" not in completed else completed,
            "status": AgentRunStatus.RUNNING,
            "context_summary": short_ctx,
        }

    def _route_after_prepare(
        self, state: AgentGraphState
    ) -> Literal["reason_model", "tool_policy_gate", "finalize_run"]:
        if state.get("status") in (AgentRunStatus.CANCELLED, AgentRunStatus.TIMEOUT, AgentRunStatus.FAILED):
            return "finalize_run"
        if state.get("final_answer") and not state.get("pending_tool_calls"):
            return "finalize_run"
        if state.get("approved_approval_id") and state.get("pending_tool_calls"):
            return "tool_policy_gate"
        return "reason_model"

    async def _node_reason_model(self, state: AgentGraphState) -> dict[str, Any]:
        self._assert_tenant_immutable(state)
        t0 = time.perf_counter()
        step_num = int(state.get("step_count", 0)) + 1
        max_steps = int(state.get("max_steps", self.run.max_steps))

        abort_status, abort_msg = await self._check_cancel_or_timeout()
        if abort_status:
            return {"status": abort_status, "error_message": abort_msg, "current_node": "reason_model", "step_count": step_num}

        if step_num > max_steps:
            msg = f"Agent reached max_steps guardrail ({max_steps})"
            await _append_run_event(
                self.session_factory,
                identity=self.identity,
                run_id=self.run.id,
                agent_id=self.agent.id,
                event_type="GUARDRAIL_BLOCKED",
                node_name="reason_model",
                step_number=step_num,
                status="FAILED",
                error_message=msg,
            )
            return {
                "status": AgentRunStatus.FAILED,
                "error_code": AgentErrorCode.RUN_TIMEOUT,
                "error_message": msg,
                "current_node": "reason_model",
                "step_count": step_num,
            }

        cfg = self.agent.configuration or {}
        trimmed = trim_messages_to_budget(
            list(state.get("messages") or []),
            max_messages=int(cfg.get("max_context_messages", 20)),
            max_token_budget=int(cfg.get("max_token_budget", 16000)),
        )

        # Build OpenAI-compatible tool specs strictly from agent's allowed enabled tools
        tool_specs: list[dict[str, Any]] = []
        if self.agent.tool_permissions:
            from app.models.agent import AgentTool

            async with self.session_factory() as session:
                await apply_async_agent_rls_context(session, self.identity.tenant_id)
                rows = (
                    await session.scalars(
                        select(AgentTool).where(
                            AgentTool.tenant_id == self.identity.tenant_id,
                            AgentTool.enabled.is_(True),
                            AgentTool.tool_name.in_(self.agent.tool_permissions),
                        )
                    )
                ).all()
                for t in rows:
                    tool_specs.append(
                        {
                            "type": "function",
                            "function": {
                                "name": t.tool_name,
                                "description": t.description,
                                "parameters": t.input_schema or {"type": "object", "properties": {}},
                            },
                        }
                    )

        try:
            res = await self.model_client.chat_completion(
                bearer_token=self.identity.raw_bearer_token,
                trace_id=self.identity.trace_id,
                application_id=self.identity.application_id,
                messages=trimmed,
                model_policy=self.agent.model_policy or {},
                tools=tool_specs or None,
            )
        except AgentEngineError as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            await _append_run_event(
                self.session_factory,
                identity=self.identity,
                run_id=self.run.id,
                agent_id=self.agent.id,
                event_type="MODEL_CALL_FAILED",
                node_name="reason_model",
                step_number=step_num,
                status="FAILED",
                latency_ms=latency_ms,
                error_message=exc.message,
            )
            return {
                "status": AgentRunStatus.FAILED,
                "error_code": str(exc.code),
                "error_message": exc.message,
                "current_node": "reason_model",
                "step_count": step_num,
            }

        latency_ms = int((time.perf_counter() - t0) * 1000)
        new_in = int(state.get("input_tokens", 0)) + res.input_tokens
        new_out = int(state.get("output_tokens", 0)) + res.output_tokens
        new_tot = int(state.get("tokens_used", 0)) + res.total_tokens

        # M4-08: Accumulate multi-step costs strictly per currency (never add USD + CNY)
        step_curr = (res.currency or "USD").upper()
        prev_by_curr = dict(state.get("costs_by_currency") or {})
        if not prev_by_curr and Decimal(str(state.get("cost_decimal", "0.000000"))) > 0:
            prev_curr_key = str(state.get("currency") or "USD").upper()
            prev_by_curr[prev_curr_key] = str(state.get("cost_decimal", "0.000000"))
        updated_curr_total = Decimal(str(prev_by_curr.get(step_curr, "0.000000"))) + res.total_cost
        prev_by_curr[step_curr] = f"{updated_curr_total:.6f}"
        primary_curr = str(state.get("currency") or step_curr).upper() if len(prev_by_curr) > 1 else step_curr
        primary_cost = Decimal(str(prev_by_curr.get(primary_curr, "0.000000")))

        next_msgs = list(trimmed)
        if res.tool_calls:
            next_msgs.append({"role": "assistant", "content": res.content or "[calling tools]"})
        else:
            next_msgs.append({"role": "assistant", "content": res.content})

        await _append_run_event(
            self.session_factory,
            identity=self.identity,
            run_id=self.run.id,
            agent_id=self.agent.id,
            event_type="MODEL_CALL_COMPLETED",
            node_name="reason_model",
            step_number=step_num,
            status="SUCCEEDED",
            latency_ms=latency_ms,
            tokens=res.total_tokens,
            payload={
                "gateway_request_id": res.request_id,
                "model_name": res.model_name,
                "tool_call_count": len(res.tool_calls),
                "cost": f"{res.total_cost:.6f}",
                "currency": step_curr,
            },
        )
        completed = list(state.get("completed_nodes") or [])
        if "reason_model" not in completed:
            completed.append("reason_model")
        return {
            "messages": next_msgs,
            "pending_tool_calls": res.tool_calls,
            "final_answer": "" if res.tool_calls else res.content,
            "current_node": "reason_model",
            "completed_nodes": completed,
            "step_count": step_num,
            "input_tokens": new_in,
            "output_tokens": new_out,
            "tokens_used": new_tot,
            "cost_decimal": f"{primary_cost:.6f}",
            "currency": primary_curr,
            "costs_by_currency": prev_by_curr,
            "status": AgentRunStatus.RUNNING,
        }

    def _route_after_reason(self, state: AgentGraphState) -> Literal["tool_policy_gate", "finalize_run"]:
        if state.get("status") in (AgentRunStatus.FAILED, AgentRunStatus.CANCELLED, AgentRunStatus.TIMEOUT):
            return "finalize_run"
        if state.get("pending_tool_calls"):
            return "tool_policy_gate"
        return "finalize_run"

    @staticmethod
    def _parse_tool_call(tc: dict[str, Any], index: int) -> tuple[str, str, dict[str, Any], str]:
        fn = tc.get("function") or {}
        tool_name = str(fn.get("name") or tc.get("name") or "")
        tool_call_id = str(tc.get("id") or f"call_{tool_name}_{index}")
        raw_args = fn.get("arguments", tc.get("arguments", {}))
        if isinstance(raw_args, str):
            try:
                parsed_args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                parsed_args = {}
        else:
            parsed_args = dict(raw_args or {})
        args_sha256 = canonical_tool_args_sha256(parsed_args)
        return tool_call_id, tool_name, parsed_args, args_sha256

    async def _node_tool_policy_gate(self, state: AgentGraphState) -> dict[str, Any]:
        """Validate ALL pending_tool_calls and bind each high-risk tool to a verified DB AgentApproval (M4-01/M4-04)."""
        self._assert_tenant_immutable(state)
        step_num = int(state.get("step_count", 0))
        pending = list(state.get("pending_tool_calls") or [])
        if not pending:
            return {"current_node": "tool_policy_gate"}

        evaluated: list[tuple[str, Any, dict[str, Any], str, bool]] = []
        async with self.session_factory() as session:
            await apply_async_agent_rls_context(session, self.identity.tenant_id)
            # 1. Validate EVERY tool call in the batch — if ANY is denied, reject the ENTIRE batch!
            for idx, tc in enumerate(pending, start=1):
                tool_call_id, tool_name, parsed_args, args_sha256 = self._parse_tool_call(tc, idx)
                try:
                    tool, needs_approval = await self.tool_executor.check_policy_and_authorize(
                        session,
                        identity=self.identity,
                        agent_tool_allowlist=list(self.agent.tool_permissions or []),
                        tool_name=tool_name,
                        args=parsed_args,
                        run_id=self.run.id,
                        agent_id=self.agent.id,
                        step_number=step_num,
                    )
                except AgentEngineError as exc:
                    await session.commit()
                    await _append_run_event(
                        self.session_factory,
                        identity=self.identity,
                        run_id=self.run.id,
                        agent_id=self.agent.id,
                        event_type="TOOL_POLICY_REJECTED",
                        node_name="tool_policy_gate",
                        step_number=step_num,
                        status="FAILED",
                        error_message=exc.message,
                        payload={
                            "tool_name": tool_name,
                            "tool_call_id": tool_call_id,
                            "batch_size": len(pending),
                            "error_code": str(exc.code),
                        },
                    )
                    return {
                        "status": AgentRunStatus.FAILED,
                        "error_code": str(exc.code),
                        "error_message": exc.message,
                        "pending_tool_calls": [],
                        "approved_tool_call_map": {},
                        "current_node": "tool_policy_gate",
                    }
                evaluated.append((tool_call_id, tool, parsed_args, args_sha256, needs_approval))

            await session.commit()

            # 2. Verify DB-backed HITL approvals for EVERY high-risk / requires_approval tool in the batch
            high_risk_items = [item for item in evaluated if item[4]]
            if not high_risk_items:
                return {
                    "current_node": "tool_policy_gate",
                    "status": AgentRunStatus.RUNNING,
                    "approved_tool_call_map": {},
                    "waiting_approval_id": None,
                    "waiting_approval_ids": [],
                }

            await apply_async_agent_rls_context(session, self.identity.tenant_id)
            existing_approvals = (
                await session.scalars(
                    select(AgentApproval).where(
                        AgentApproval.tenant_id == self.identity.tenant_id,
                        AgentApproval.run_id == self.run.id,
                    )
                )
            ).all()

            approved_map: dict[str, str] = {}
            pending_approvals: list[AgentApproval] = []
            used_approval_ids: set[UUID] = set()

            for tool_call_id, tool, parsed_args, args_sha256, _ in high_risk_items:
                matched_approved: AgentApproval | None = None
                for ap in existing_approvals:
                    if ap.id in used_approval_ids:
                        continue
                    if ap.status != "APPROVED" or ap.tool_name != tool.tool_name:
                        continue
                    if ap.reviewed_by is None or ap.reviewed_by == ap.requested_by:
                        continue
                    pa = ap.proposed_action or {}
                    stored_hash = pa.get("args_sha256")
                    stored_tcid = pa.get("tool_call_id")
                    if stored_hash and stored_hash != args_sha256:
                        continue
                    if stored_tcid and stored_tcid != tool_call_id:
                        continue
                    matched_approved = ap
                    break

                if matched_approved is not None:
                    used_approval_ids.add(matched_approved.id)
                    approved_map[tool_call_id] = str(matched_approved.id)
                    continue

                # Check if an identical PENDING approval already exists for this exact tool call
                matched_pending: AgentApproval | None = None
                for ap in existing_approvals:
                    if ap.status != "PENDING" or ap.tool_name != tool.tool_name:
                        continue
                    pa = ap.proposed_action or {}
                    if pa.get("tool_call_id") == tool_call_id and pa.get("args_sha256") == args_sha256:
                        matched_pending = ap
                        break

                if matched_pending is not None:
                    pending_approvals.append(matched_pending)
                    continue

                approval = AgentApproval(
                    tenant_id=self.identity.tenant_id,
                    run_id=self.run.id,
                    agent_id=self.agent.id,
                    checkpoint_id=state.get("last_checkpoint_id"),
                    node_name="tool_policy_gate",
                    tool_name=tool.tool_name,
                    risk_level=tool.risk_level,
                    proposed_action=redact_sensitive_structure(
                        {
                            "tool_name": tool.tool_name,
                            "tool_call_id": tool_call_id,
                            "args_sha256": args_sha256,
                            "arguments": parsed_args,
                        }
                    ),
                    reason=f"High-risk tool '{tool.tool_name}' requires human approval before execution (SoD enforced)",
                    status="PENDING",
                    requested_by=self.run.user_id,
                )
                session.add(approval)
                await session.flush()
                pending_approvals.append(approval)

            if pending_approvals:
                await session.commit()
                for ap in pending_approvals:
                    await session.refresh(ap)
                    await _append_run_event(
                        self.session_factory,
                        identity=self.identity,
                        run_id=self.run.id,
                        agent_id=self.agent.id,
                        event_type="HITL_APPROVAL_REQUIRED",
                        node_name="tool_policy_gate",
                        step_number=step_num,
                        status="WAITING",
                        payload={
                            "approval_id": str(ap.id),
                            "tool_name": ap.tool_name,
                            "tool_call_id": (ap.proposed_action or {}).get("tool_call_id"),
                            "risk_level": ap.risk_level,
                        },
                    )
                return {
                    "status": AgentRunStatus.WAITING,
                    "waiting_approval_id": str(pending_approvals[0].id),
                    "waiting_approval_ids": [str(ap.id) for ap in pending_approvals],
                    "approved_tool_call_map": approved_map,
                    "current_node": "tool_policy_gate",
                }

        return {
            "current_node": "tool_policy_gate",
            "status": AgentRunStatus.RUNNING,
            "approved_tool_call_map": approved_map,
            "waiting_approval_id": None,
            "waiting_approval_ids": [],
        }

    def _route_after_gate(self, state: AgentGraphState) -> Literal["execute_tools", "finalize_run", "wait_human"]:
        if state.get("status") == AgentRunStatus.WAITING:
            return "wait_human"
        if state.get("status") in (AgentRunStatus.FAILED, AgentRunStatus.CANCELLED, AgentRunStatus.TIMEOUT):
            return "finalize_run"
        return "execute_tools"

    async def _node_execute_tools(self, state: AgentGraphState) -> dict[str, Any]:
        self._assert_tenant_immutable(state)
        step_num = int(state.get("step_count", 0))
        abort_status, abort_msg = await self._check_cancel_or_timeout()
        if abort_status:
            return {"status": abort_status, "error_message": abort_msg, "current_node": "execute_tools"}

        pending = list(state.get("pending_tool_calls") or [])
        messages = list(state.get("messages") or [])
        results = list(state.get("tool_results") or [])
        approved_map = dict(state.get("approved_tool_call_map") or {})
        fallback_approved_uuid = UUID(state["approved_approval_id"]) if state.get("approved_approval_id") else None

        from app.models.agent import AgentTool

        async with self.session_factory() as session:
            await apply_async_agent_rls_context(session, self.identity.tenant_id)
            for idx, tc in enumerate(pending, start=1):
                tool_call_id, tool_name, parsed_args, _ = self._parse_tool_call(tc, idx)
                tool = await session.scalar(
                    select(AgentTool).where(
                        AgentTool.tenant_id == self.identity.tenant_id, AgentTool.tool_name == tool_name
                    )
                )
                if not tool:
                    continue
                per_call_ap_id = UUID(approved_map[tool_call_id]) if tool_call_id in approved_map else fallback_approved_uuid
                try:
                    res = await self.tool_executor.execute_authorized_tool(
                        session,
                        tool=tool,
                        identity=self.identity,
                        args=parsed_args,
                        run_id=self.run.id,
                        agent_id=self.agent.id,
                        step_number=step_num,
                        approval_id=per_call_ap_id,
                        tool_call_id=tool_call_id,
                        agent_tool_allowlist=list(self.agent.tool_permissions or []),
                    )
                    await session.commit()
                except AgentEngineError as exc:
                    await session.commit()
                    await _append_run_event(
                        self.session_factory,
                        identity=self.identity,
                        run_id=self.run.id,
                        agent_id=self.agent.id,
                        event_type="TOOL_EXECUTION_DENIED",
                        node_name="execute_tools",
                        step_number=step_num,
                        status="FAILED",
                        error_message=exc.message,
                        payload={"tool_name": tool_name, "tool_call_id": tool_call_id, "error_code": str(exc.code)},
                    )
                    return {
                        "messages": messages,
                        "tool_results": results,
                        "pending_tool_calls": [],
                        "approved_approval_id": None,
                        "approved_tool_name": None,
                        "approved_tool_call_map": {},
                        "current_node": "execute_tools",
                        "status": AgentRunStatus.FAILED,
                        "error_code": str(exc.code),
                        "error_message": exc.message,
                    }
                results.append(
                    {
                        "tool_name": res.tool_name,
                        "status": res.status,
                        "output": res.output,
                        "duration_ms": res.duration_ms,
                        "error_message": res.error_message,
                        "reused_from_receipt": res.reused_from_receipt,
                    }
                )
                obs_text = (
                    summarize_tool_result(res.tool_name, res.output)
                    if res.status == "SUCCEEDED"
                    else f"[tool:{res.tool_name} {res.status}] {res.error_message}"
                )
                messages.append(
                    {
                        "role": "tool",
                        "name": res.tool_name,
                        "tool_call_id": tool_call_id,
                        "content": obs_text,
                    }
                )
                await _append_run_event(
                    self.session_factory,
                    identity=self.identity,
                    run_id=self.run.id,
                    agent_id=self.agent.id,
                    event_type="TOOL_RECEIPT_REUSED" if res.reused_from_receipt else "TOOL_EXECUTED",
                    node_name="execute_tools",
                    step_number=step_num,
                    status=res.status,
                    latency_ms=res.duration_ms,
                    payload={
                        "tool_name": res.tool_name,
                        "tool_type": res.tool_type,
                        "reused_from_receipt": res.reused_from_receipt,
                    },
                    error_message=res.error_message,
                )

        completed = list(state.get("completed_nodes") or [])
        if "execute_tools" not in completed:
            completed.append("execute_tools")
        return {
            "messages": messages,
            "tool_results": results,
            "pending_tool_calls": [],
            "approved_approval_id": None,
            "approved_tool_name": None,
            "approved_tool_call_map": {},
            "current_node": "execute_tools",
            "completed_nodes": completed,
            "status": AgentRunStatus.RUNNING,
        }

    def _route_after_tools(self, state: AgentGraphState) -> Literal["reason_model", "finalize_run"]:
        if state.get("status") in (AgentRunStatus.FAILED, AgentRunStatus.CANCELLED, AgentRunStatus.TIMEOUT):
            return "finalize_run"
        return "reason_model"

    async def _node_finalize_run(self, state: AgentGraphState) -> dict[str, Any]:
        self._assert_tenant_immutable(state)
        cur_status = str(state.get("status") or AgentRunStatus.RUNNING)
        final_status = (
            cur_status
            if cur_status in (AgentRunStatus.FAILED, AgentRunStatus.CANCELLED, AgentRunStatus.TIMEOUT)
            else AgentRunStatus.SUCCEEDED
        )
        answer = str(state.get("final_answer") or "")
        if final_status == AgentRunStatus.SUCCEEDED and self.run.session_id and (self.agent.configuration or {}).get("memory_enabled", True):
            async with self.session_factory() as session:
                await save_short_term_session_summary(
                    session,
                    tenant_id=self.identity.tenant_id,
                    user_id=self.run.user_id,
                    agent_id=self.agent.id,
                    session_id=self.run.session_id,
                    summary_text=f"Q: {str((self.run.input_payload or {}).get('prompt') or '')[:180]} | A: {answer[:240]}",
                    business_context={"run_id": str(self.run.id), "agent_code": self.agent.agent_code},
                )
                await session.commit()

        await _append_run_event(
            self.session_factory,
            identity=self.identity,
            run_id=self.run.id,
            agent_id=self.agent.id,
            event_type="RUN_FINALIZED",
            node_name="finalize_run",
            step_number=int(state.get("step_count", 0)),
            status=final_status,
            tokens=int(state.get("tokens_used", 0)),
            payload={"cost": state.get("cost_decimal", "0.000000"), "currency": state.get("currency", "USD")},
            error_message=state.get("error_message"),
        )
        return {"status": final_status, "current_node": "finalize_run"}

    async def execute(
        self,
        *,
        initial_state: AgentGraphState | None = None,
        resume_from_checkpoint_id: str | None = None,
        approved_approval_id: str | None = None,
    ) -> tuple[AgentGraphState, str | None]:
        graph = self._build_graph()
        config: RunnableConfig = {
            "configurable": {
                "thread_id": str(self.run.id),
                "checkpoint_ns": "",
                **({"checkpoint_id": resume_from_checkpoint_id} if resume_from_checkpoint_id else {}),
            },
            "recursion_limit": max(25, self.run.max_steps * 4 + 8),
        }

        if resume_from_checkpoint_id:
            prev_tuple = await self.checkpointer.aget_tuple(config)
            if prev_tuple is None:
                raise AgentEngineError(
                    f"Checkpoint '{resume_from_checkpoint_id}' not found for run '{self.run.id}'",
                    code=AgentErrorCode.CHECKPOINT_NOT_FOUND,
                    status_code=404,
                )
            prev_vals = dict(prev_tuple.checkpoint.get("channel_values") or {})
            prev_vals["status"] = AgentRunStatus.RUNNING
            prev_vals["error_code"] = None
            prev_vals["error_message"] = None
            if approved_approval_id:
                prev_vals["approved_approval_id"] = approved_approval_id
            # Invoke on the same thread carrying forward restored checkpoint values
            resume_cfg: RunnableConfig = {
                "configurable": {"thread_id": str(self.run.id), "checkpoint_ns": ""},
                "recursion_limit": config["recursion_limit"],
            }
            out_state: AgentGraphState = await graph.ainvoke(prev_vals, config=resume_cfg)
        else:
            assert initial_state is not None
            out_state = await graph.ainvoke(initial_state, config=config)

        latest = await self.checkpointer.aget_tuple({"configurable": {"thread_id": str(self.run.id), "checkpoint_ns": ""}})
        latest_chk_id = str(latest.config["configurable"]["checkpoint_id"]) if latest else None
        return out_state, latest_chk_id
