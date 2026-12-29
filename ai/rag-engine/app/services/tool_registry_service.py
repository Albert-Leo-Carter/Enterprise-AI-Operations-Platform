"""Enterprise Tool Registry service: OpenAPI/MCP contracts, IAM secondary authz (403), SSRF guard & Fail-Closed rate limit."""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RagMemoryErrorCode,
    RateLimitError,
    SSRFViolationError,
    ServiceUnavailableError,
    ValidationError,
)
from app.core.iam_auth import M6Identity
from app.core.ids import utc_now
from app.core.redis_client import get_redis_store
from app.core.rls import bind_rls_tenant
from app.models.rag_memory import AIToolInvokeAudit, AIToolRegistry, AIToolTenantGrant
from app.schemas.m6 import (
    ToolGrantCreate,
    ToolInvokeRequest,
    ToolInvokeResponse,
    ToolRegisterRequest,
    ToolUpdateRequest,
)
from app.telemetry.metrics import TOOL_INVOCATIONS_TOTAL

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict, redact_sensitive_text  # noqa: E402
from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402
from eaop_tool_registry import (  # noqa: E402
    RateLimiterUnavailableError,
    TOOL_RISK_LEVELS,
    ToolRateLimiter,
    evaluate_tool_authorization,
    validate_tool_contract,
)

_tool_http_transport: httpx.AsyncBaseTransport | None = None
_rate_limiter_override: ToolRateLimiter | None = None
_default_rate_limiter: ToolRateLimiter | None = None


def set_tool_http_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _tool_http_transport
    _tool_http_transport = transport


def set_rate_limiter_for_tests(limiter: ToolRateLimiter | None) -> None:
    global _rate_limiter_override, _default_rate_limiter
    _rate_limiter_override = limiter
    if limiter is None:
        _default_rate_limiter = None


def _get_rate_limiter() -> ToolRateLimiter:
    global _default_rate_limiter
    if _rate_limiter_override is not None:
        return _rate_limiter_override
    if _default_rate_limiter is None:
        settings = get_settings()
        store = get_redis_store()
        _default_rate_limiter = ToolRateLimiter(
            redis_client_getter=store.get_client,
            fail_closed=settings.REDIS_FAIL_CLOSED,
            allow_in_memory=bool(settings.ALLOW_IN_MEMORY_REDIS_FOR_TESTS and not settings.REDIS_URL),
        )
    return _default_rate_limiter


def _validate_tool_endpoint_ssrf(endpoint_url: str) -> str:
    settings = get_settings()
    try:
        clean_url, _ = validate_endpoint_url(
            endpoint_url,
            allowed_hosts=settings.ssrf_allowed_hosts_list,
            allow_mock=True,
            resolve_dns=settings.SSRF_RESOLVE_DNS,
        )
        return clean_url
    except SSRFBlockedError as exc:
        raise SSRFViolationError(str(exc)) from exc


async def register_tool(
    session: AsyncSession,
    *,
    identity: M6Identity,
    payload: ToolRegisterRequest,
) -> AIToolRegistry:
    protocol = payload.protocol.strip().upper()
    risk_level = payload.risk_level.strip().upper()
    if risk_level not in TOOL_RISK_LEVELS:
        raise ValidationError(f"Unsupported risk_level: {payload.risk_level}")
    try:
        validate_tool_contract(protocol, payload.contract_schema)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc

    clean_endpoint = _validate_tool_endpoint_ssrf(payload.endpoint_url)

    await bind_rls_tenant(session, identity.tenant_id)
    existing = await session.scalar(
        select(AIToolRegistry).where(
            AIToolRegistry.tenant_id == identity.tenant_id,
            AIToolRegistry.tool_code == payload.tool_code,
        )
    )
    if existing is not None:
        raise ConflictError(f"Tool code '{payload.tool_code}' already exists in tenant")

    tool = AIToolRegistry(
        tenant_id=identity.tenant_id,
        tool_code=payload.tool_code,
        name=payload.name,
        description=payload.description,
        protocol=protocol,
        endpoint_url=clean_endpoint,
        http_method=payload.http_method.strip().upper(),
        contract_schema=payload.contract_schema,
        input_schema=payload.input_schema,
        output_schema=payload.output_schema,
        required_permissions=list(payload.required_permissions),
        allowed_roles=list(payload.allowed_roles),
        allowed_app_codes=list(payload.allowed_app_codes),
        risk_level=risk_level,
        rate_limit_rpm=payload.rate_limit_rpm,
        timeout_seconds=payload.timeout_seconds,
        enabled=payload.enabled,
        created_by=identity.user_id,
    )
    session.add(tool)
    await session.commit()
    await session.refresh(tool)
    return tool


async def list_tools(
    session: AsyncSession,
    *,
    identity: M6Identity,
) -> list[AIToolRegistry]:
    await bind_rls_tenant(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AIToolRegistry)
            .where(AIToolRegistry.tenant_id == identity.tenant_id)
            .order_by(desc(AIToolRegistry.created_at))
        )
    ).all()
    return list(rows)


async def get_tool(
    session: AsyncSession,
    *,
    identity: M6Identity,
    tool_id: UUID,
) -> AIToolRegistry:
    await bind_rls_tenant(session, identity.tenant_id)
    tool = await session.scalar(
        select(AIToolRegistry).where(
            AIToolRegistry.tenant_id == identity.tenant_id,
            AIToolRegistry.id == tool_id,
        )
    )
    if tool is None:
        raise NotFoundError("Tool not found")
    return tool


async def update_tool(
    session: AsyncSession,
    *,
    identity: M6Identity,
    tool_id: UUID,
    payload: ToolUpdateRequest,
) -> AIToolRegistry:
    tool = await get_tool(session, identity=identity, tool_id=tool_id)
    if payload.endpoint_url is not None:
        tool.endpoint_url = _validate_tool_endpoint_ssrf(payload.endpoint_url)
    if payload.contract_schema is not None:
        try:
            validate_tool_contract(tool.protocol, payload.contract_schema)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        tool.contract_schema = payload.contract_schema
    if payload.name is not None:
        tool.name = payload.name
    if payload.description is not None:
        tool.description = payload.description
    if payload.http_method is not None:
        tool.http_method = payload.http_method.strip().upper()
    if payload.required_permissions is not None:
        tool.required_permissions = list(payload.required_permissions)
    if payload.allowed_roles is not None:
        tool.allowed_roles = list(payload.allowed_roles)
    if payload.allowed_app_codes is not None:
        tool.allowed_app_codes = list(payload.allowed_app_codes)
    if payload.risk_level is not None:
        rl = payload.risk_level.strip().upper()
        if rl not in TOOL_RISK_LEVELS:
            raise ValidationError(f"Unsupported risk_level: {payload.risk_level}")
        tool.risk_level = rl
    if payload.rate_limit_rpm is not None:
        tool.rate_limit_rpm = payload.rate_limit_rpm
    if payload.timeout_seconds is not None:
        tool.timeout_seconds = payload.timeout_seconds
    if payload.enabled is not None:
        tool.enabled = payload.enabled
    tool.updated_at = utc_now()
    await session.commit()
    await session.refresh(tool)
    return tool


async def delete_tool(
    session: AsyncSession,
    *,
    identity: M6Identity,
    tool_id: UUID,
) -> None:
    tool = await get_tool(session, identity=identity, tool_id=tool_id)
    await session.delete(tool)
    await session.commit()


async def create_tool_grant(
    session: AsyncSession,
    *,
    identity: M6Identity,
    tool_id: UUID,
    payload: ToolGrantCreate,
) -> AIToolTenantGrant:
    await get_tool(session, identity=identity, tool_id=tool_id)
    existing = await session.scalar(
        select(AIToolTenantGrant).where(
            AIToolTenantGrant.tenant_id == identity.tenant_id,
            AIToolTenantGrant.tool_id == tool_id,
            AIToolTenantGrant.grantee_type == payload.grantee_type,
            AIToolTenantGrant.grantee_id == payload.grantee_id,
        )
    )
    if existing is not None:
        existing.max_rpm_override = payload.max_rpm_override
        existing.enabled = payload.enabled
        existing.updated_at = utc_now()
        await session.commit()
        await session.refresh(existing)
        return existing

    grant = AIToolTenantGrant(
        tenant_id=identity.tenant_id,
        tool_id=tool_id,
        grantee_type=payload.grantee_type,
        grantee_id=payload.grantee_id,
        max_rpm_override=payload.max_rpm_override,
        enabled=payload.enabled,
        granted_by=identity.user_id,
    )
    session.add(grant)
    await session.commit()
    await session.refresh(grant)
    return grant


async def list_tool_grants(
    session: AsyncSession,
    *,
    identity: M6Identity,
    tool_id: UUID,
) -> list[AIToolTenantGrant]:
    await get_tool(session, identity=identity, tool_id=tool_id)
    rows = (
        await session.scalars(
            select(AIToolTenantGrant)
            .where(
                AIToolTenantGrant.tenant_id == identity.tenant_id,
                AIToolTenantGrant.tool_id == tool_id,
            )
            .order_by(desc(AIToolTenantGrant.created_at))
        )
    ).all()
    return list(rows)


async def _record_tool_audit(
    session: AsyncSession,
    *,
    identity: M6Identity,
    tool_id: UUID | None,
    tool_code: str,
    protocol: str,
    status: str,
    http_status: int | None,
    latency_ms: int,
    request_args: dict[str, Any],
    error_message: str | None = None,
) -> None:
    await bind_rls_tenant(session, identity.tenant_id)
    session.add(
        AIToolInvokeAudit(
            tenant_id=identity.tenant_id,
            tool_id=tool_id,
            tool_code=tool_code,
            user_id=identity.user_id,
            trace_id=identity.trace_id or "",
            protocol=protocol,
            status=status,
            http_status=http_status,
            latency_ms=latency_ms,
            request_summary_redacted=mask_pii_dict(request_args),
            error_message_redacted=redact_sensitive_text(error_message)[:500] if error_message else None,
        )
    )
    await session.commit()
    TOOL_INVOCATIONS_TOTAL.labels(protocol=protocol, status=status).inc()


async def invoke_tool(
    session: AsyncSession,
    *,
    identity: M6Identity,
    tool_id: UUID,
    payload: ToolInvokeRequest,
) -> ToolInvokeResponse:
    """Invoke a registered tool with IAM secondary authz (403), SSRF guard, Fail-Closed RL & short-tx commit."""
    started = time.perf_counter()
    tool = await get_tool(session, identity=identity, tool_id=tool_id)
    grants = (
        await session.scalars(
            select(AIToolTenantGrant).where(
                AIToolTenantGrant.tenant_id == identity.tenant_id,
                AIToolTenantGrant.tool_id == tool.id,
            )
        )
    ).all()
    grant_dicts = [
        {
            "grantee_type": g.grantee_type,
            "grantee_id": g.grantee_id,
            "max_rpm_override": g.max_rpm_override,
            "enabled": g.enabled,
        }
        for g in grants
    ]

    # Snapshot tool metadata so we can release DB transaction before external I/O
    t_id = tool.id
    t_code = tool.tool_code
    t_protocol = tool.protocol
    t_endpoint = tool.endpoint_url
    t_method = tool.http_method
    t_timeout = float(tool.timeout_seconds)
    t_contract = dict(tool.contract_schema or {})

    # 1. IAM Secondary Authorization
    decision = evaluate_tool_authorization(
        enabled=tool.enabled,
        required_permissions=tool.required_permissions or [],
        allowed_roles=tool.allowed_roles or [],
        allowed_app_codes=tool.allowed_app_codes or [],
        default_rpm=tool.rate_limit_rpm,
        grants=grant_dicts,
        caller_user_id=str(identity.user_id),
        caller_roles=identity.roles,
        caller_permissions=identity.permissions,
        caller_org_ids=identity.org_ids,
        caller_app_code=identity.application_id,
        is_hq_supervisory=identity.is_hq_supervisory,
    )
    if not decision.allowed:
        elapsed = int((time.perf_counter() - started) * 1000)
        await _record_tool_audit(
            session,
            identity=identity,
            tool_id=t_id,
            tool_code=t_code,
            protocol=t_protocol,
            status="FORBIDDEN_403",
            http_status=403,
            latency_ms=elapsed,
            request_args=payload.arguments,
            error_message=decision.reason,
        )
        raise ForbiddenError(decision.reason)

    # 2. SSRF Re-validation at invocation time (defends against DNS rebinding)
    try:
        clean_url = _validate_tool_endpoint_ssrf(t_endpoint)
    except SSRFViolationError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        await _record_tool_audit(
            session,
            identity=identity,
            tool_id=t_id,
            tool_code=t_code,
            protocol=t_protocol,
            status="SSRF_BLOCKED",
            http_status=403,
            latency_ms=elapsed,
            request_args=payload.arguments,
            error_message=exc.message,
        )
        raise

    # 3. Short-transaction commit BEFORE Redis / external HTTP/MCP I/O
    await session.commit()

    # 4. Redis Fail-Closed Rate Limiting
    try:
        rl_result = await _get_rate_limiter().check_and_consume(
            tenant_id=str(identity.tenant_id),
            tool_id=str(t_id),
            user_id=str(identity.user_id),
            limit_rpm=decision.effective_rpm_limit,
        )
    except RateLimiterUnavailableError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        await _record_tool_audit(
            session,
            identity=identity,
            tool_id=t_id,
            tool_code=t_code,
            protocol=t_protocol,
            status="REDIS_FAIL_CLOSED",
            http_status=503,
            latency_ms=elapsed,
            request_args=payload.arguments,
            error_message=str(exc),
        )
        raise ServiceUnavailableError(str(exc), code=RagMemoryErrorCode.REDIS_UNAVAILABLE) from exc

    if not rl_result.allowed:
        elapsed = int((time.perf_counter() - started) * 1000)
        await _record_tool_audit(
            session,
            identity=identity,
            tool_id=t_id,
            tool_code=t_code,
            protocol=t_protocol,
            status="RATE_LIMITED",
            http_status=429,
            latency_ms=elapsed,
            request_args=payload.arguments,
            error_message=f"Rate limit exceeded ({rl_result.current_count}/{rl_result.limit} rpm)",
        )
        raise RateLimitError(f"Tool '{t_code}' rate limit exceeded ({rl_result.limit} rpm)")

    # 5. Execute Tool Call (mock:// deterministic response OR HTTP/MCP with trust_env=False, follow_redirects=False)
    http_status = 200
    result_data: Any
    if clean_url.startswith("mock://"):
        result_data = {
            "mock": True,
            "tool_code": t_code,
            "protocol": t_protocol,
            "echo_arguments": mask_pii_dict(payload.arguments),
        }
    else:
        safe_headers = {
            k: v
            for k, v in payload.headers.items()
            if k.lower() not in {"host", "authorization", "cookie", "x-tenant-id"}
        }
        safe_headers["X-Trace-Id"] = identity.trace_id or ""
        safe_headers["X-EAOP-App-Id"] = identity.application_id

        body_to_send: dict[str, Any]
        if t_protocol == "MCP":
            body_to_send = {
                "jsonrpc": "2.0",
                "id": identity.trace_id or "1",
                "method": t_contract.get("method", "tools/call"),
                "params": {
                    "name": t_contract.get("tool_name", t_code),
                    "arguments": payload.arguments,
                },
            }
            req_method = "POST"
        else:
            body_to_send = payload.arguments
            req_method = t_method

        client_kwargs: dict[str, Any] = {
            "timeout": t_timeout,
            "trust_env": False,
            "follow_redirects": False,
        }
        if _tool_http_transport is not None:
            client_kwargs["transport"] = _tool_http_transport

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                if req_method == "GET":
                    resp = await client.get(clean_url, params=body_to_send, headers=safe_headers)
                else:
                    resp = await client.request(req_method, clean_url, json=body_to_send, headers=safe_headers)
            http_status = resp.status_code
            try:
                result_data = resp.json()
            except Exception:
                result_data = {"text": redact_sensitive_text(resp.text[:1000])}
            if resp.status_code >= 400:
                elapsed = int((time.perf_counter() - started) * 1000)
                await _record_tool_audit(
                    session,
                    identity=identity,
                    tool_id=t_id,
                    tool_code=t_code,
                    protocol=t_protocol,
                    status="UPSTREAM_ERROR",
                    http_status=http_status,
                    latency_ms=elapsed,
                    request_args=payload.arguments,
                    error_message=f"Tool upstream returned HTTP {http_status}",
                )
                raise ServiceUnavailableError(f"Tool upstream returned HTTP {http_status}")
        except ServiceUnavailableError:
            raise
        except httpx.HTTPError as exc:
            elapsed = int((time.perf_counter() - started) * 1000)
            await _record_tool_audit(
                session,
                identity=identity,
                tool_id=t_id,
                tool_code=t_code,
                protocol=t_protocol,
                status="UPSTREAM_ERROR",
                http_status=503,
                latency_ms=elapsed,
                request_args=payload.arguments,
                error_message=exc.__class__.__name__,
            )
            raise ServiceUnavailableError(f"Tool upstream unreachable: {exc.__class__.__name__}") from exc

    elapsed = int((time.perf_counter() - started) * 1000)
    await _record_tool_audit(
        session,
        identity=identity,
        tool_id=t_id,
        tool_code=t_code,
        protocol=t_protocol,
        status="SUCCESS",
        http_status=http_status,
        latency_ms=elapsed,
        request_args=payload.arguments,
    )
    return ToolInvokeResponse(
        tool_id=t_id,
        tool_code=t_code,
        protocol=t_protocol,
        status="SUCCESS",
        http_status=http_status,
        latency_ms=elapsed,
        result=result_data,
    )


async def list_tool_audits(
    session: AsyncSession,
    *,
    identity: M6Identity,
    limit: int = 50,
) -> list[AIToolInvokeAudit]:
    await bind_rls_tenant(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AIToolInvokeAudit)
            .where(AIToolInvokeAudit.tenant_id == identity.tenant_id)
            .order_by(desc(AIToolInvokeAudit.created_at))
            .limit(max(1, min(limit, 200)))
        )
    ).all()
    return list(rows)
