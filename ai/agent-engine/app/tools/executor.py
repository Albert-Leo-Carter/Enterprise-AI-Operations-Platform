"""Unified Tool Calling framework (FUNCTION_CALLING, INTERNAL_REST, MCP) with IAM intersection & audit."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AgentErrorCode, AgentEngineError, ForbiddenError, ValidationAgentError
from app.core.iam_auth import AgentIdentity
from app.core.rls import apply_async_agent_rls_context
from app.core.security import (
    canonical_tool_args_sha256,
    redact_sensitive_structure,
    redact_sensitive_text,
    validate_tool_endpoint,
)
from app.models.agent import AgentApproval, AgentTool, AgentToolCall


@dataclass(frozen=True)
class ToolExecutionResult:
    tool_id: UUID | None
    tool_name: str
    tool_type: str
    status: str  # SUCCEEDED | FAILED | DENIED_PERMISSION | WAITING_APPROVAL | TIMEOUT
    output: dict[str, Any]
    duration_ms: int
    error_message: str | None = None
    reused_from_receipt: bool = False


BuiltinHandler = Callable[[dict[str, Any], AgentIdentity], Awaitable[dict[str, Any]]]


async def _builtin_echo(args: dict[str, Any], identity: AgentIdentity) -> dict[str, Any]:
    return {"echo": str(args.get("message") or ""), "tenant_code": identity.tenant_code}


async def _builtin_reconcile_summary_query(args: dict[str, Any], identity: AgentIdentity) -> dict[str, Any]:
    # Deterministic read-only business query contract stub (strictly tenant-bound!)
    period = str(args.get("period") or "current")
    return {
        "tenant_code": identity.tenant_code,
        "period": period,
        "source": "reconcilex_readonly_contract",
        "note": "Read-only reconciliation summary retrieved under verified IAM tenant scope",
    }


async def _builtin_erp_writeback_action(args: dict[str, Any], identity: AgentIdentity) -> dict[str, Any]:
    # High-risk write action — ONLY executes after human approval gate!
    order_no = str(args.get("order_no") or "")
    amount = str(args.get("amount") or "0.00")
    return {
        "executed": True,
        "order_no": order_no,
        "amount": amount,
        "tenant_code": identity.tenant_code,
        "approved_write": True,
    }


async def _builtin_slow_probe(args: dict[str, Any], _identity: AgentIdentity) -> dict[str, Any]:
    delay = min(float(args.get("sleep_seconds", 0.05)), 10.0)
    await asyncio.sleep(delay)
    return {"slept_seconds": delay}


BUILTIN_TOOL_HANDLERS: dict[str, BuiltinHandler] = {
    "eaop_echo": _builtin_echo,
    "reconcile_summary_query": _builtin_reconcile_summary_query,
    "erp_writeback_action": _builtin_erp_writeback_action,
    "slow_probe": _builtin_slow_probe,
}


def validate_tool_arguments(schema: dict[str, Any], args: dict[str, Any]) -> None:
    """Strict JSON Schema subset validator checking required fields and primitive types."""
    if not isinstance(args, dict):
        raise ValidationAgentError("Tool arguments must be a JSON object", code=AgentErrorCode.TOOL_VALIDATION_ERROR)
    if not schema:
        return
    required = schema.get("required") or []
    for req_key in required:
        if req_key not in args or args[req_key] is None:
            raise ValidationAgentError(
                f"Missing required tool argument '{req_key}'", code=AgentErrorCode.TOOL_VALIDATION_ERROR
            )

    props = schema.get("properties") or {}
    if schema.get("additionalProperties") is False:
        unknown = [k for k in args if k not in props]
        if unknown:
            raise ValidationAgentError(
                f"Unexpected tool argument(s): {unknown}", code=AgentErrorCode.TOOL_VALIDATION_ERROR
            )

    type_map: dict[str, tuple[type, ...]] = {
        "string": (str,),
        "integer": (int,),
        "number": (int, float),
        "boolean": (bool,),
        "object": (dict,),
        "array": (list,),
    }
    for key, val in args.items():
        if key not in props or val is None:
            continue
        expected = props[key].get("type")
        if expected in type_map:
            if expected == "integer" and isinstance(val, bool):
                raise ValidationAgentError(
                    f"Tool argument '{key}' must be integer, not boolean", code=AgentErrorCode.TOOL_VALIDATION_ERROR
                )
            if not isinstance(val, type_map[expected]):
                raise ValidationAgentError(
                    f"Tool argument '{key}' expects type '{expected}'", code=AgentErrorCode.TOOL_VALIDATION_ERROR
                )


class ToolExecutor:
    """Enforces 5-layer security validation, execution timeout/retry, and Append-Only tool auditing."""

    def __init__(self, *, http_transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http_transport = http_transport

    async def check_policy_and_authorize(
        self,
        session: AsyncSession,
        *,
        identity: AgentIdentity,
        agent_tool_allowlist: list[str],
        tool_name: str,
        args: dict[str, Any],
        run_id: UUID,
        agent_id: UUID,
        step_number: int,
    ) -> tuple[AgentTool, bool]:
        """Validate existence, agent allowlist, user IAM permission intersection, and input schema.

        Returns `(tool, needs_human_approval)`.
        """
        await apply_async_agent_rls_context(session, identity.tenant_id)
        tool = await session.scalar(
            select(AgentTool).where(AgentTool.tenant_id == identity.tenant_id, AgentTool.tool_name == tool_name)
        )
        if not tool or not tool.enabled:
            await self._record_audit(
                session,
                identity=identity,
                run_id=run_id,
                agent_id=agent_id,
                tool_id=tool.id if tool else None,
                tool_name=tool_name,
                tool_type=tool.tool_type if tool else "UNKNOWN",
                step_number=step_number,
                input_args=args,
                output_summary={},
                status="DENIED_PERMISSION",
                duration_ms=0,
                error_message="Tool not registered or disabled in tenant",
            )
            raise ForbiddenError(
                f"Tool '{tool_name}' is not enabled in this tenant", code=AgentErrorCode.TOOL_PERMISSION_DENIED
            )

        # 1. Agent allowlist check
        if tool_name not in agent_tool_allowlist:
            await self._record_audit(
                session,
                identity=identity,
                run_id=run_id,
                agent_id=agent_id,
                tool_id=tool.id,
                tool_name=tool.tool_name,
                tool_type=tool.tool_type,
                step_number=step_number,
                input_args=args,
                output_summary={},
                status="DENIED_PERMISSION",
                duration_ms=0,
                error_message="Tool not permitted by agent tool_permissions allowlist",
            )
            raise ForbiddenError(
                f"Agent is not authorized to call tool '{tool_name}'", code=AgentErrorCode.TOOL_PERMISSION_DENIED
            )

        # 2. User IAM permission intersection (prevents privilege escalation through an Agent!)
        missing_perms = [p for p in (tool.permissions or []) if p not in identity.permissions]
        if missing_perms or identity.is_hq_supervisory:
            reason = (
                "Supervisory read-only session cannot invoke mutating/restricted tools"
                if identity.is_hq_supervisory
                else f"User lacks IAM tool permission(s): {missing_perms}"
            )
            await self._record_audit(
                session,
                identity=identity,
                run_id=run_id,
                agent_id=agent_id,
                tool_id=tool.id,
                tool_name=tool.tool_name,
                tool_type=tool.tool_type,
                step_number=step_number,
                input_args=args,
                output_summary={},
                status="DENIED_PERMISSION",
                duration_ms=0,
                error_message=reason,
            )
            raise ForbiddenError(reason, code=AgentErrorCode.TOOL_PERMISSION_DENIED)

        # 3. Strict input schema validation
        try:
            validate_tool_arguments(tool.input_schema or {}, args)
        except ValidationAgentError as exc:
            await self._record_audit(
                session,
                identity=identity,
                run_id=run_id,
                agent_id=agent_id,
                tool_id=tool.id,
                tool_name=tool.tool_name,
                tool_type=tool.tool_type,
                step_number=step_number,
                input_args=args,
                output_summary={},
                status="FAILED",
                duration_ms=0,
                error_message=exc.message,
            )
            raise

        needs_approval = bool(tool.requires_approval) or tool.risk_level.upper() == "HIGH"
        return tool, needs_approval

    async def execute_authorized_tool(
        self,
        session: AsyncSession,
        *,
        tool: AgentTool,
        identity: AgentIdentity,
        args: dict[str, Any],
        run_id: UUID,
        agent_id: UUID,
        step_number: int,
        approval_id: UUID | None = None,
        tool_call_id: str | None = None,
        agent_tool_allowlist: list[str] | None = None,
    ) -> ToolExecutionResult:
        # Defense-in-depth re-verification at execution boundary (M4-01/M4-04):
        # NEVER assume upstream policy gate was not bypassed or state was not tampered with.
        await apply_async_agent_rls_context(session, identity.tenant_id)
        if not tool.enabled:
            reason = f"Tool '{tool.tool_name}' is disabled"
            await self._record_audit(
                session,
                identity=identity,
                run_id=run_id,
                agent_id=agent_id,
                tool_id=tool.id,
                tool_name=tool.tool_name,
                tool_type=tool.tool_type,
                step_number=step_number,
                input_args=args,
                output_summary={},
                status="DENIED_PERMISSION",
                duration_ms=0,
                error_message=reason,
            )
            raise ForbiddenError(reason, code=AgentErrorCode.TOOL_PERMISSION_DENIED)

        if agent_tool_allowlist is not None and tool.tool_name not in agent_tool_allowlist:
            reason = f"Agent is not authorized to call tool '{tool.tool_name}'"
            await self._record_audit(
                session,
                identity=identity,
                run_id=run_id,
                agent_id=agent_id,
                tool_id=tool.id,
                tool_name=tool.tool_name,
                tool_type=tool.tool_type,
                step_number=step_number,
                input_args=args,
                output_summary={},
                status="DENIED_PERMISSION",
                duration_ms=0,
                error_message=reason,
            )
            raise ForbiddenError(reason, code=AgentErrorCode.TOOL_PERMISSION_DENIED)

        missing_perms = [p for p in (tool.permissions or []) if p not in identity.permissions]
        if missing_perms or identity.is_hq_supervisory:
            reason = (
                "Supervisory read-only session cannot invoke mutating/restricted tools"
                if identity.is_hq_supervisory
                else f"User lacks IAM tool permission(s): {missing_perms}"
            )
            await self._record_audit(
                session,
                identity=identity,
                run_id=run_id,
                agent_id=agent_id,
                tool_id=tool.id,
                tool_name=tool.tool_name,
                tool_type=tool.tool_type,
                step_number=step_number,
                input_args=args,
                output_summary={},
                status="DENIED_PERMISSION",
                duration_ms=0,
                error_message=reason,
            )
            raise ForbiddenError(reason, code=AgentErrorCode.TOOL_PERMISSION_DENIED)

        needs_approval = bool(tool.requires_approval) or tool.risk_level.upper() == "HIGH"
        if needs_approval:
            approval_row: AgentApproval | None = None
            if approval_id is not None:
                approval_row = await session.scalar(
                    select(AgentApproval).where(
                        AgentApproval.tenant_id == identity.tenant_id,
                        AgentApproval.id == approval_id,
                        AgentApproval.run_id == run_id,
                        AgentApproval.tool_name == tool.tool_name,
                    )
                )
            args_hash = canonical_tool_args_sha256(args)
            stored_hash = (approval_row.proposed_action or {}).get("args_sha256") if approval_row else None
            stored_tcid = (approval_row.proposed_action or {}).get("tool_call_id") if approval_row else None
            valid_approval = (
                approval_row is not None
                and approval_row.status == "APPROVED"
                and approval_row.reviewed_by is not None
                and approval_row.reviewed_by != approval_row.requested_by
                and (not stored_hash or stored_hash == args_hash)
                and (not stored_tcid or not tool_call_id or stored_tcid == tool_call_id)
            )
            if not valid_approval:
                reason = f"High-risk tool '{tool.tool_name}' requires a verified APPROVED HITL record (SoD enforced)"
                await self._record_audit(
                    session,
                    identity=identity,
                    run_id=run_id,
                    agent_id=agent_id,
                    tool_id=tool.id,
                    tool_name=tool.tool_name,
                    tool_type=tool.tool_type,
                    step_number=step_number,
                    input_args=args,
                    output_summary={},
                    status="DENIED_PERMISSION",
                    approval_id=approval_id,
                    duration_ms=0,
                    error_message=reason,
                )
                raise ForbiddenError(reason, code=AgentErrorCode.TOOL_PERMISSION_DENIED)

        # Side-effect idempotency guard: if this exact (run_id, step_number, tool_name, args)
        # already SUCCEEDED before a worker crash, replay persisted receipt without re-invoking!
        redacted_input = redact_sensitive_structure(args)
        existing_calls = (
            await session.scalars(
                select(AgentToolCall).where(
                    AgentToolCall.tenant_id == identity.tenant_id,
                    AgentToolCall.run_id == run_id,
                    AgentToolCall.step_number == step_number,
                    AgentToolCall.tool_name == tool.tool_name,
                    AgentToolCall.status == "SUCCEEDED",
                )
            )
        ).all()
        for prev in existing_calls:
            if (prev.input_args or {}) == (redacted_input if isinstance(redacted_input, dict) else {}):
                return ToolExecutionResult(
                    tool_id=tool.id,
                    tool_name=tool.tool_name,
                    tool_type=tool.tool_type,
                    status="SUCCEEDED",
                    output=dict(prev.output_summary or {}),
                    duration_ms=0,
                    reused_from_receipt=True,
                )

        idempotency_key = f"eaop-tool:{run_id}:{step_number}:{tool_call_id or tool.tool_name}"
        t0 = time.perf_counter()
        max_retries = min(int((tool.retry_policy or {}).get("max_retries", 0)), 2)
        last_err: str | None = None

        for attempt in range(max_retries + 1):
            try:
                raw_out = await asyncio.wait_for(
                    self._dispatch_tool(tool, args, identity, idempotency_key=idempotency_key),
                    timeout=float(tool.timeout_seconds),
                )
                duration_ms = int((time.perf_counter() - t0) * 1000)
                redacted = redact_sensitive_structure(raw_out)
                await self._record_audit(
                    session,
                    identity=identity,
                    run_id=run_id,
                    agent_id=agent_id,
                    tool_id=tool.id,
                    tool_name=tool.tool_name,
                    tool_type=tool.tool_type,
                    step_number=step_number,
                    input_args=args,
                    output_summary=redacted if isinstance(redacted, dict) else {"result": redacted},
                    status="SUCCEEDED",
                    approval_id=approval_id,
                    duration_ms=duration_ms,
                )
                return ToolExecutionResult(
                    tool_id=tool.id,
                    tool_name=tool.tool_name,
                    tool_type=tool.tool_type,
                    status="SUCCEEDED",
                    output=redacted if isinstance(redacted, dict) else {"result": redacted},
                    duration_ms=duration_ms,
                )
            except asyncio.TimeoutError:
                duration_ms = int((time.perf_counter() - t0) * 1000)
                last_err = f"Tool '{tool.tool_name}' timed out after {tool.timeout_seconds}s"
                if attempt >= max_retries:
                    await self._record_audit(
                        session,
                        identity=identity,
                        run_id=run_id,
                        agent_id=agent_id,
                        tool_id=tool.id,
                        tool_name=tool.tool_name,
                        tool_type=tool.tool_type,
                        step_number=step_number,
                        input_args=args,
                        output_summary={},
                        status="TIMEOUT",
                        approval_id=approval_id,
                        duration_ms=duration_ms,
                        error_message=last_err,
                    )
                    return ToolExecutionResult(
                        tool_id=tool.id,
                        tool_name=tool.tool_name,
                        tool_type=tool.tool_type,
                        status="TIMEOUT",
                        output={},
                        duration_ms=duration_ms,
                        error_message=last_err,
                    )
            except Exception as exc:
                duration_ms = int((time.perf_counter() - t0) * 1000)
                last_err = redact_sensitive_text(str(exc))[:450]
                if attempt >= max_retries:
                    await self._record_audit(
                        session,
                        identity=identity,
                        run_id=run_id,
                        agent_id=agent_id,
                        tool_id=tool.id,
                        tool_name=tool.tool_name,
                        tool_type=tool.tool_type,
                        step_number=step_number,
                        input_args=args,
                        output_summary={},
                        status="FAILED",
                        approval_id=approval_id,
                        duration_ms=duration_ms,
                        error_message=last_err,
                    )
                    return ToolExecutionResult(
                        tool_id=tool.id,
                        tool_name=tool.tool_name,
                        tool_type=tool.tool_type,
                        status="FAILED",
                        output={},
                        duration_ms=duration_ms,
                        error_message=last_err,
                    )
                await asyncio.sleep(0.05 * (attempt + 1))

        raise AgentEngineError(last_err or "Tool execution failed", code=AgentErrorCode.TOOL_EXECUTION_ERROR)

    async def _dispatch_tool(
        self,
        tool: AgentTool,
        args: dict[str, Any],
        identity: AgentIdentity,
        *,
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        ttype = tool.tool_type.upper()
        cfg = tool.execution_config or {}
        if ttype == "FUNCTION_CALLING":
            handler_name = str(cfg.get("handler") or tool.tool_name)
            handler = BUILTIN_TOOL_HANDLERS.get(handler_name)
            if handler is None:
                raise AgentEngineError(
                    f"No builtin handler registered for '{handler_name}'",
                    code=AgentErrorCode.TOOL_EXECUTION_ERROR,
                    status_code=500,
                )
            return await handler(args, identity)

        if ttype == "INTERNAL_REST":
            endpoint = validate_tool_endpoint(str(cfg.get("endpoint") or ""))
            method = str(cfg.get("method") or "POST").upper()
            parsed_host = (urlparse(endpoint).hostname or "").strip().lower().rstrip(".")
            allowed_internal_hosts = get_settings().allowed_internal_tool_hosts
            headers = {
                "Content-Type": "application/json",
                "X-Trace-Id": identity.trace_id,
                "X-EAOP-App-Id": identity.application_id,
                **({"X-Idempotency-Key": idempotency_key} if idempotency_key else {}),
            }
            # M4-02: Only forward user RS256 Bearer JWT to explicitly allowlisted internal hosts!
            if parsed_host and parsed_host in allowed_internal_hosts and identity.raw_bearer_token:
                headers["Authorization"] = f"Bearer {identity.raw_bearer_token}"
            client_kwargs: dict[str, Any] = {
                "timeout": float(tool.timeout_seconds),
                "trust_env": False,
                "follow_redirects": False,
            }
            if self._http_transport is not None:
                client_kwargs["transport"] = self._http_transport
            async with httpx.AsyncClient(**client_kwargs) as client:
                if method == "GET":
                    resp = await client.get(endpoint, params=args, headers=headers)
                else:
                    resp = await client.request(method, endpoint, json=args, headers=headers)
            if 300 <= resp.status_code < 400:
                raise ValidationAgentError(
                    f"INTERNAL_REST tool HTTP redirect ({resp.status_code}) blocked by SSRF policy",
                    code=AgentErrorCode.SSRF_BLOCKED,
                )
            if resp.status_code >= 400:
                raise AgentEngineError(
                    f"INTERNAL_REST tool HTTP {resp.status_code}: {redact_sensitive_text(resp.text)[:200]}",
                    code=AgentErrorCode.TOOL_EXECUTION_ERROR,
                    status_code=502,
                )
            data = resp.json()
            return data if isinstance(data, dict) else {"result": data}

        if ttype == "MCP":
            endpoint = validate_tool_endpoint(str(cfg.get("endpoint") or ""))
            mcp_tool = str(cfg.get("mcp_tool_name") or tool.tool_name)
            rpc_body = {
                "jsonrpc": "2.0",
                "id": identity.trace_id or "mcp-call",
                "method": "tools/call",
                "params": {"name": mcp_tool, "arguments": args},
            }
            headers = {
                "Content-Type": "application/json",
                "X-Trace-Id": identity.trace_id,
                "X-Tenant-Code": identity.tenant_code,
                **({"X-Idempotency-Key": idempotency_key} if idempotency_key else {}),
            }
            client_kwargs = {
                "timeout": float(tool.timeout_seconds),
                "trust_env": False,
                "follow_redirects": False,
            }
            if self._http_transport is not None:
                client_kwargs["transport"] = self._http_transport
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.post(endpoint, headers=headers, json=rpc_body)
            if 300 <= resp.status_code < 400:
                raise ValidationAgentError(
                    f"MCP endpoint HTTP redirect ({resp.status_code}) blocked by SSRF policy",
                    code=AgentErrorCode.SSRF_BLOCKED,
                )
            if resp.status_code >= 400:
                raise AgentEngineError(
                    f"MCP endpoint HTTP {resp.status_code}", code=AgentErrorCode.TOOL_EXECUTION_ERROR, status_code=502
                )
            body = resp.json()
            if body.get("error"):
                raise AgentEngineError(
                    f"MCP tool error: {body['error']}", code=AgentErrorCode.TOOL_EXECUTION_ERROR, status_code=502
                )
            res = body.get("result")
            return res if isinstance(res, dict) else {"result": res}

        raise ValidationAgentError(f"Unsupported tool type '{ttype}'")

    async def _record_audit(
        self,
        session: AsyncSession,
        *,
        identity: AgentIdentity,
        run_id: UUID,
        agent_id: UUID,
        tool_id: UUID | None,
        tool_name: str,
        tool_type: str,
        step_number: int,
        input_args: dict[str, Any],
        output_summary: dict[str, Any],
        status: str,
        duration_ms: int,
        approval_id: UUID | None = None,
        error_message: str | None = None,
    ) -> None:
        await apply_async_agent_rls_context(session, identity.tenant_id)
        session.add(
            AgentToolCall(
                tenant_id=identity.tenant_id,
                run_id=run_id,
                agent_id=agent_id,
                tool_id=tool_id,
                tool_name=tool_name,
                tool_type=tool_type,
                user_id=identity.user_id,
                trace_id=identity.trace_id,
                step_number=step_number,
                input_args=redact_sensitive_structure(input_args),
                output_summary=redact_sensitive_structure(output_summary),
                status=status,
                approval_id=approval_id,
                duration_ms=duration_ms,
                error_message=redact_sensitive_text(error_message)[:500] if error_message else None,
            )
        )
        await session.flush()
