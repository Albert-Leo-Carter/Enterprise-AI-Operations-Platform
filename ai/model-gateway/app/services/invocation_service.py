"""Model invocation orchestrator for JSON & unified SSE streaming with guaranteed usage/cost logging."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import (
    ChatMessage,
    ProviderConnectionConfig,
    TokenUsage,
    UnifiedChatRequest,
    UnifiedChatResponse,
    UnifiedEmbeddingRequest,
    UnifiedEmbeddingResponse,
    UnifiedRerankRequest,
    UnifiedRerankResponse,
    get_provider_adapter,
)
from app.core.errors import GatewayError, GatewayErrorCategory
from app.core.ids import generate_request_id
from app.core.rls import apply_async_ai_rls_context
from app.models.gateway import (
    AIModel,
    AIModelCallLog,
    AIModelProvider,
    AIRoutingPolicy,
    AITenantQuota,
)
from app.routing.circuit_breaker import get_circuit_breaker
from app.routing.rate_limiter import GatewayRateLimiter, QuotaCheckSpec, get_rate_limiter
from app.routing.router_engine import ModelRouterEngine, RoutedCandidate
from app.security.crypto import KeyVault, redact_secrets_in_text
from app.services.pricing_service import ZERO_COST, calculate_exact_cost, resolve_effective_pricing
from app.services.registry_service import decrypt_active_provider_key
from app.telemetry.metrics import record_gateway_call_metric


def _estimate_input_tokens(messages: list[ChatMessage]) -> int:
    return max(8, sum(max(1, (len(m.content) + 3) // 4) for m in messages))


async def _load_tenant_candidates(session: AsyncSession, tenant_id: UUID) -> list[RoutedCandidate]:
    providers = {
        p.id: p
        for p in (await session.scalars(select(AIModelProvider).where(AIModelProvider.tenant_id == tenant_id))).all()
    }
    models = (await session.scalars(select(AIModel).where(AIModel.tenant_id == tenant_id))).all()
    out: list[RoutedCandidate] = []
    for m in models:
        p = providers.get(m.provider_id)
        if not p:
            continue
        pricing = await resolve_effective_pricing(session, tenant_id=tenant_id, model_id=m.id)
        out.append(RoutedCandidate(model=m, provider=p, pricing=pricing))
    return out


async def _load_policy(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    policy_code: str | None,
    task_type: str | None,
) -> AIRoutingPolicy | None:
    if policy_code:
        return await session.scalar(
            select(AIRoutingPolicy).where(
                AIRoutingPolicy.tenant_id == tenant_id,
                AIRoutingPolicy.policy_code == policy_code,
                AIRoutingPolicy.is_active.is_(True),
            )
        )
    if task_type:
        return await session.scalar(
            select(AIRoutingPolicy).where(
                AIRoutingPolicy.tenant_id == tenant_id,
                AIRoutingPolicy.task_type == task_type,
                AIRoutingPolicy.is_active.is_(True),
            )
        )
    return None


async def _build_quota_specs(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    model: AIModel,
) -> list[QuotaCheckSpec]:
    quotas = (
        await session.scalars(
            select(AITenantQuota).where(AITenantQuota.tenant_id == tenant_id, AITenantQuota.is_active.is_(True))
        )
    ).all()
    specs: list[QuotaCheckSpec] = []

    tenant_q = next((q for q in quotas if q.scope_type == "TENANT"), None)
    if tenant_q:
        specs.append(
            QuotaCheckSpec(
                scope_label=f"tenant:{tenant_id}",
                scope_key=f"tenant:{tenant_id}",
                rpm_limit=tenant_q.rpm_limit,
                tpm_limit=tenant_q.tpm_limit,
                max_concurrency=tenant_q.max_concurrency,
            )
        )

    user_q = next((q for q in quotas if q.scope_type == "USER" and q.scope_id == str(user_id)), None)
    if user_q:
        specs.append(
            QuotaCheckSpec(
                scope_label=f"user:{user_id}",
                scope_key=f"user:{tenant_id}:{user_id}",
                rpm_limit=user_q.rpm_limit,
                tpm_limit=user_q.tpm_limit,
                max_concurrency=user_q.max_concurrency,
            )
        )

    model_q = next(
        (q for q in quotas if q.scope_type == "MODEL" and q.scope_id in (str(model.id), model.model_name)),
        None,
    )
    specs.append(
        QuotaCheckSpec(
            scope_label=f"model:{model.model_name}",
            scope_key=f"model:{tenant_id}:{model.id}",
            rpm_limit=min(model.rpm_limit, model_q.rpm_limit) if model_q else model.rpm_limit,
            tpm_limit=min(model.tpm_limit, model_q.tpm_limit) if model_q else model.tpm_limit,
            max_concurrency=min(model.max_concurrency, model_q.max_concurrency) if model_q else model.max_concurrency,
        )
    )
    return specs


async def _enforce_budget_quotas(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    candidate: RoutedCandidate,
) -> None:
    """Enforce active per-currency daily and monthly cost budgets without ever mixing currencies."""
    quotas = (
        await session.scalars(
            select(AITenantQuota).where(AITenantQuota.tenant_id == tenant_id, AITenantQuota.is_active.is_(True))
        )
    ).all()
    if not quotas:
        return

    cand_currency = (
        candidate.pricing.currency
        if candidate.pricing
        else str((candidate.model.pricing_config or {}).get("currency", "USD"))
    ).upper()

    now = datetime.now(timezone.utc)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = day_start.replace(day=1)

    for q in quotas:
        if q.daily_budget_amount is None and q.monthly_budget_amount is None:
            continue
        if q.budget_currency.upper() != cand_currency:
            continue

        if q.scope_type == "TENANT":
            scope_filters = [AIModelCallLog.tenant_id == tenant_id, AIModelCallLog.currency == cand_currency]
        elif q.scope_type == "USER" and q.scope_id == str(user_id):
            scope_filters = [
                AIModelCallLog.tenant_id == tenant_id,
                AIModelCallLog.user_id == user_id,
                AIModelCallLog.currency == cand_currency,
            ]
        elif q.scope_type == "MODEL" and q.scope_id in (str(candidate.model.id), candidate.model.model_name):
            scope_filters = [
                AIModelCallLog.tenant_id == tenant_id,
                AIModelCallLog.model_id == candidate.model.id,
                AIModelCallLog.currency == cand_currency,
            ]
        else:
            continue

        if q.daily_budget_amount is not None:
            daily_spent = Decimal(
                str(
                    await session.scalar(
                        select(func.coalesce(func.sum(AIModelCallLog.total_cost), 0)).where(
                            *scope_filters, AIModelCallLog.created_at >= day_start
                        )
                    )
                    or "0"
                )
            )
            if daily_spent >= Decimal(str(q.daily_budget_amount)):
                raise GatewayError(
                    f"Daily {cand_currency} budget exceeded for {q.scope_type} ({daily_spent:.6f}/{Decimal(str(q.daily_budget_amount)):.6f})",
                    category=GatewayErrorCategory.QUOTA_ERROR,
                    status_code=429,
                )

        if q.monthly_budget_amount is not None:
            monthly_spent = Decimal(
                str(
                    await session.scalar(
                        select(func.coalesce(func.sum(AIModelCallLog.total_cost), 0)).where(
                            *scope_filters, AIModelCallLog.created_at >= month_start
                        )
                    )
                    or "0"
                )
            )
            if monthly_spent >= Decimal(str(q.monthly_budget_amount)):
                raise GatewayError(
                    f"Monthly {cand_currency} budget exceeded for {q.scope_type} ({monthly_spent:.6f}/{Decimal(str(q.monthly_budget_amount)):.6f})",
                    category=GatewayErrorCategory.QUOTA_ERROR,
                    status_code=429,
                )


async def invoke_chat_completion(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    application_id: str,
    trace_id: str,
    messages: list[ChatMessage],
    model_name: str | None = None,
    model_id: UUID | None = None,
    routing_strategy: str = "EXPLICIT",
    policy_code: str | None = None,
    task_type: str | None = None,
    required_capabilities: list[str] | None = None,
    temperature: float = 0.2,
    max_tokens: int | None = None,
    tools: list[dict] | None = None,
    response_format: dict | None = None,
    preferred_currency: str | None = None,
    rate_limiter: GatewayRateLimiter | None = None,
    vault: KeyVault | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, object]:
    await apply_async_ai_rls_context(session, tenant_id)
    request_id = generate_request_id()
    t0 = time.perf_counter()

    req_caps = list(required_capabilities or [])
    if "chat" not in req_caps:
        req_caps.append("chat")
    if tools and "tool_calling" not in req_caps:
        req_caps.append("tool_calling")
    if response_format and "structured_output" not in req_caps:
        req_caps.append("structured_output")

    policy = await _load_policy(session, tenant_id=tenant_id, policy_code=policy_code, task_type=task_type)
    all_candidates = await _load_tenant_candidates(session, tenant_id)
    router = ModelRouterEngine()
    candidates = router.resolve_candidates(
        all_candidates=all_candidates,
        strategy=routing_strategy,
        explicit_model_name=model_name,
        explicit_model_id=model_id,
        model_type="CHAT",
        required_capabilities=req_caps,
        policy=policy,
        preferred_currency=preferred_currency,
    )

    await _enforce_budget_quotas(session, tenant_id=tenant_id, user_id=user_id, candidate=candidates[0])
    limiter = rate_limiter or get_rate_limiter()
    est_tokens = _estimate_input_tokens(messages) + (max_tokens or 256)
    quota_specs = await _build_quota_specs(session, tenant_id=tenant_id, user_id=user_id, model=candidates[0].model)
    conc_keys = await limiter.acquire(quota_specs, request_id=request_id, estimated_tokens=est_tokens)

    unified_req = UnifiedChatRequest(
        request_id=request_id,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=False,
        tools=tools,
        response_format=response_format,
    )

    chosen: RoutedCandidate = candidates[0]
    fallback_used = False
    try:
        async def _call_candidate(cand: RoutedCandidate) -> UnifiedChatResponse:
            api_key = await decrypt_active_provider_key(
                session,
                tenant_id=tenant_id,
                provider_id=cand.provider.id,
                actor_user_id=user_id,
                request_id=request_id,
                allow_missing_for_local=cand.provider.provider_type in ("mock", "ollama", "vllm"),
                vault=vault,
            )
            tcfg = cand.model.timeout_config or {}
            conn = ProviderConnectionConfig(
                provider_type=cand.provider.provider_type,
                endpoint=cand.model.endpoint,
                model_name=cand.model.model_name,
                api_key=api_key,
                default_headers=cand.provider.default_headers or {},
                connect_timeout=float(tcfg.get("connect_seconds", 5.0)),
                read_timeout=float(tcfg.get("read_seconds", policy.timeout_seconds if policy else 30.0)),
                http_transport=http_transport,
            )
            adapter = get_provider_adapter(cand.provider.provider_type)
            return await adapter.chat(conn, unified_req)

        max_retries = policy.max_retries if policy else 1
        response, chosen, fallback_used = await router.execute_with_failover(
            candidates=candidates,
            max_retries_per_model=max_retries,
            invoker=_call_candidate,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        new_ema = get_circuit_breaker().record_success(str(chosen.model.id), duration_ms)
        chosen.model.avg_latency_ms = new_ema
        chosen.model.health_status = "HEALTHY"

        cost = calculate_exact_cost(
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cached_tokens=response.usage.cached_tokens,
            pricing=chosen.pricing,
            fallback_pricing_config=chosen.model.pricing_config,
        )
        await limiter.reconcile_actual_tokens(
            quota_specs,
            request_id=request_id,
            estimated_tokens=est_tokens,
            actual_tokens=response.usage.total_tokens,
        )

        call_status = "FALLBACK_SUCCESS" if fallback_used else "SUCCESS"
        log_row = AIModelCallLog(
            tenant_id=tenant_id,
            user_id=user_id,
            application_id=application_id,
            model_id=chosen.model.id,
            provider_id=chosen.provider.id,
            model_name=chosen.model.model_name,
            request_id=request_id,
            trace_id=trace_id,
            routing_strategy=routing_strategy.upper(),
            is_streaming=False,
            fallback_used=fallback_used,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cached_tokens=response.usage.cached_tokens,
            total_tokens=response.usage.total_tokens,
            input_cost=cost.input_cost,
            output_cost=cost.output_cost,
            total_cost=cost.total_cost,
            currency=cost.currency,
            pricing_version=cost.pricing_version,
            request_duration=duration_ms,
            status=call_status,
        )
        session.add(log_row)
        await session.commit()
        record_gateway_call_metric(
            provider_type=chosen.provider.provider_type,
            model_name=chosen.model.model_name,
            status=call_status,
            currency=cost.currency,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cost_decimal=cost.total_cost,
            duration_ms=duration_ms,
        )

        return {
            "request_id": request_id,
            "trace_id": trace_id,
            "model_id": str(chosen.model.id),
            "provider_id": str(chosen.provider.id),
            "model_name": chosen.model.model_name,
            "provider_type": chosen.provider.provider_type,
            "routing_strategy": routing_strategy.upper(),
            "fallback_used": fallback_used,
            "content": response.content,
            "finish_reason": response.finish_reason,
            "tool_calls": response.tool_calls,
            "reasoning_content": response.reasoning_content,
            "usage": {
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "cached_tokens": response.usage.cached_tokens,
                "total_tokens": response.usage.total_tokens,
            },
            "cost": {
                "input_cost": f"{cost.input_cost:.6f}",
                "output_cost": f"{cost.output_cost:.6f}",
                "total_cost": f"{cost.total_cost:.6f}",
                "currency": cost.currency,
                "pricing_version": cost.pricing_version,
            },
            "request_duration_ms": duration_ms,
        }
    except GatewayError as err:
        duration_ms = int((time.perf_counter() - t0) * 1000)
        session.add(
            AIModelCallLog(
                tenant_id=tenant_id,
                user_id=user_id,
                application_id=application_id,
                model_id=chosen.model.id,
                provider_id=chosen.provider.id,
                model_name=chosen.model.model_name,
                request_id=request_id,
                trace_id=trace_id,
                routing_strategy=routing_strategy.upper(),
                is_streaming=False,
                fallback_used=fallback_used,
                input_tokens=0,
                output_tokens=0,
                cached_tokens=0,
                total_tokens=0,
                input_cost=ZERO_COST,
                output_cost=ZERO_COST,
                total_cost=ZERO_COST,
                currency=(chosen.pricing.currency if chosen.pricing else "USD"),
                request_duration=duration_ms,
                status="FAILED",
                error_category=str(err.category),
                error_message=redact_secrets_in_text(err.message)[:500],
            )
        )
        await session.commit()
        record_gateway_call_metric(
            provider_type=chosen.provider.provider_type,
            model_name=chosen.model.model_name,
            status="FAILED",
            currency=(chosen.pricing.currency if chosen.pricing else "USD"),
            input_tokens=0,
            output_tokens=0,
            cost_decimal=ZERO_COST,
            duration_ms=duration_ms,
        )
        raise
    finally:
        await limiter.release(conc_keys)


def _format_sse(event_name: str, data: dict[str, object]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream_chat_completion(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    application_id: str,
    trace_id: str,
    messages: list[ChatMessage],
    model_name: str | None = None,
    model_id: UUID | None = None,
    routing_strategy: str = "EXPLICIT",
    policy_code: str | None = None,
    task_type: str | None = None,
    required_capabilities: list[str] | None = None,
    temperature: float = 0.2,
    max_tokens: int | None = None,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
    rate_limiter: GatewayRateLimiter | None = None,
    vault: KeyVault | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[str]:
    """Unified 5-event SSE stream generator guaranteeing resource cleanup & final usage persistence."""
    await apply_async_ai_rls_context(session, tenant_id)
    request_id = generate_request_id()
    t0 = time.perf_counter()

    req_caps = sorted(set((required_capabilities or []) + ["chat", "streaming"]))
    policy = await _load_policy(session, tenant_id=tenant_id, policy_code=policy_code, task_type=task_type)
    all_candidates = await _load_tenant_candidates(session, tenant_id)
    router = ModelRouterEngine()
    candidates = router.resolve_candidates(
        all_candidates=all_candidates,
        strategy=routing_strategy,
        explicit_model_name=model_name,
        explicit_model_id=model_id,
        model_type="CHAT",
        required_capabilities=req_caps,
        policy=policy,
    )
    chosen = candidates[0]

    await _enforce_budget_quotas(session, tenant_id=tenant_id, user_id=user_id, candidate=chosen)
    limiter = rate_limiter or get_rate_limiter()
    est_tokens = _estimate_input_tokens(messages) + (max_tokens or 256)
    quota_specs = await _build_quota_specs(session, tenant_id=tenant_id, user_id=user_id, model=chosen.model)
    conc_keys = await limiter.acquire(quota_specs, request_id=request_id, estimated_tokens=est_tokens)

    unified_req = UnifiedChatRequest(
        request_id=request_id,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=True,
    )

    usage = TokenUsage(input_tokens=_estimate_input_tokens(messages), output_tokens=0)
    emitted_chars = 0
    final_status = "SUCCESS"
    err_cat: str | None = None
    err_msg: str | None = None
    saw_explicit_usage = False

    try:
        api_key = await decrypt_active_provider_key(
            session,
            tenant_id=tenant_id,
            provider_id=chosen.provider.id,
            actor_user_id=user_id,
            request_id=request_id,
            allow_missing_for_local=chosen.provider.provider_type in ("mock", "ollama", "vllm"),
            vault=vault,
        )
        tcfg = chosen.model.timeout_config or {}
        conn = ProviderConnectionConfig(
            provider_type=chosen.provider.provider_type,
            endpoint=chosen.model.endpoint,
            model_name=chosen.model.model_name,
            api_key=api_key,
            default_headers=chosen.provider.default_headers or {},
            connect_timeout=float(tcfg.get("connect_seconds", 5.0)),
            read_timeout=float(tcfg.get("read_seconds", policy.timeout_seconds if policy else 30.0)),
            http_transport=http_transport,
        )
        adapter = get_provider_adapter(chosen.provider.provider_type)
        stream_iter = adapter.stream_chat(conn, unified_req)

        async for evt in stream_iter:
            if is_disconnected is not None and await is_disconnected():
                final_status = "CANCELLED"
                err_cat = str(GatewayErrorCategory.STREAM_CANCELLED)
                err_msg = "Client disconnected during SSE stream"
                break

            if evt.event == "content_delta":
                emitted_chars += len(str(evt.data.get("delta") or ""))
                yield _format_sse("content_delta", evt.data)
            elif evt.event == "usage":
                saw_explicit_usage = True
                usage = TokenUsage(
                    input_tokens=int(evt.data.get("input_tokens", usage.input_tokens) or 0),
                    output_tokens=int(evt.data.get("output_tokens", 0) or 0),
                    cached_tokens=int(evt.data.get("cached_tokens", 0) or 0),
                )
                cost = calculate_exact_cost(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cached_tokens=usage.cached_tokens,
                    pricing=chosen.pricing,
                    fallback_pricing_config=chosen.model.pricing_config,
                )
                yield _format_sse(
                    "usage",
                    {
                        **evt.data,
                        "input_cost": f"{cost.input_cost:.6f}",
                        "output_cost": f"{cost.output_cost:.6f}",
                        "total_cost": f"{cost.total_cost:.6f}",
                        "currency": cost.currency,
                    },
                )
            else:
                yield _format_sse(evt.event, evt.data)

    except asyncio.CancelledError:
        final_status = "CANCELLED"
        err_cat = str(GatewayErrorCategory.STREAM_CANCELLED)
        err_msg = "SSE stream task cancelled"
        raise
    except GatewayError as err:
        final_status = "FAILED"
        err_cat = str(err.category)
        err_msg = redact_secrets_in_text(err.message)[:500]
        get_circuit_breaker().record_failure(str(chosen.model.id))
        yield _format_sse(
            "error",
            {
                "request_id": request_id,
                "category": str(err.category),
                "message": err_msg,
            },
        )
    except Exception as exc:
        final_status = "FAILED"
        err_cat = str(GatewayErrorCategory.INTERNAL_ERROR)
        err_msg = redact_secrets_in_text(str(exc))[:500]
        yield _format_sse(
            "error",
            {"request_id": request_id, "category": err_cat, "message": err_msg},
        )
    finally:
        # Always compute final usage (estimating partial output on abrupt disconnect/error) and persist ledger!
        if not saw_explicit_usage:
            usage = TokenUsage(
                input_tokens=usage.input_tokens,
                output_tokens=max(0, (emitted_chars + 3) // 4),
                cached_tokens=0,
            )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        cost = calculate_exact_cost(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_tokens=usage.cached_tokens,
            pricing=chosen.pricing,
            fallback_pricing_config=chosen.model.pricing_config,
        )
        if final_status == "SUCCESS":
            get_circuit_breaker().record_success(str(chosen.model.id), duration_ms)

        try:
            await apply_async_ai_rls_context(session, tenant_id)
            session.add(
                AIModelCallLog(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    application_id=application_id,
                    model_id=chosen.model.id,
                    provider_id=chosen.provider.id,
                    model_name=chosen.model.model_name,
                    request_id=request_id,
                    trace_id=trace_id,
                    routing_strategy=routing_strategy.upper(),
                    is_streaming=True,
                    fallback_used=False,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cached_tokens=usage.cached_tokens,
                    total_tokens=usage.total_tokens,
                    input_cost=cost.input_cost,
                    output_cost=cost.output_cost,
                    total_cost=cost.total_cost,
                    currency=cost.currency,
                    pricing_version=cost.pricing_version,
                    request_duration=duration_ms,
                    status=final_status,
                    error_category=err_cat,
                    error_message=err_msg,
                )
            )
            await session.commit()
        finally:
            await limiter.reconcile_actual_tokens(
                quota_specs,
                request_id=request_id,
                estimated_tokens=est_tokens,
                actual_tokens=usage.total_tokens,
            )
            await limiter.release(conc_keys)
            record_gateway_call_metric(
                provider_type=chosen.provider.provider_type,
                model_name=chosen.model.model_name,
                status=final_status,
                currency=cost.currency,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_decimal=cost.total_cost,
                duration_ms=duration_ms,
            )


async def invoke_embedding(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    application_id: str,
    trace_id: str,
    inputs: list[str],
    model_name: str | None = None,
    dimensions: int | None = None,
    rate_limiter: GatewayRateLimiter | None = None,
    vault: KeyVault | None = None,
) -> dict[str, object]:
    await apply_async_ai_rls_context(session, tenant_id)
    request_id = generate_request_id()
    t0 = time.perf_counter()
    all_candidates = await _load_tenant_candidates(session, tenant_id)
    candidates = ModelRouterEngine().resolve_candidates(
        all_candidates=all_candidates,
        strategy="EXPLICIT" if model_name else "AVAILABILITY",
        explicit_model_name=model_name,
        model_type="EMBEDDING",
        required_capabilities=["embedding"],
    )
    chosen = candidates[0]
    await _enforce_budget_quotas(session, tenant_id=tenant_id, user_id=user_id, candidate=chosen)
    limiter = rate_limiter or get_rate_limiter()
    est_tokens = max(4, sum(len(s) // 4 for s in inputs))
    specs = await _build_quota_specs(session, tenant_id=tenant_id, user_id=user_id, model=chosen.model)
    conc_keys = await limiter.acquire(specs, request_id=request_id, estimated_tokens=est_tokens)
    try:
        api_key = await decrypt_active_provider_key(
            session,
            tenant_id=tenant_id,
            provider_id=chosen.provider.id,
            actor_user_id=user_id,
            request_id=request_id,
            allow_missing_for_local=chosen.provider.provider_type in ("mock", "ollama", "vllm"),
            vault=vault,
        )
        conn = ProviderConnectionConfig(
            provider_type=chosen.provider.provider_type,
            endpoint=chosen.model.endpoint,
            model_name=chosen.model.model_name,
            api_key=api_key,
        )
        resp: UnifiedEmbeddingResponse = await get_provider_adapter(chosen.provider.provider_type).embed(
            conn, UnifiedEmbeddingRequest(request_id=request_id, inputs=inputs, dimensions=dimensions)
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        cost = calculate_exact_cost(
            input_tokens=resp.usage.input_tokens,
            output_tokens=0,
            pricing=chosen.pricing,
            fallback_pricing_config=chosen.model.pricing_config,
        )
        session.add(
            AIModelCallLog(
                tenant_id=tenant_id,
                user_id=user_id,
                application_id=application_id,
                model_id=chosen.model.id,
                provider_id=chosen.provider.id,
                model_name=chosen.model.model_name,
                request_id=request_id,
                trace_id=trace_id,
                routing_strategy="EXPLICIT" if model_name else "AVAILABILITY",
                is_streaming=False,
                input_tokens=resp.usage.input_tokens,
                output_tokens=0,
                total_tokens=resp.usage.total_tokens,
                input_cost=cost.input_cost,
                output_cost=ZERO_COST,
                total_cost=cost.total_cost,
                currency=cost.currency,
                pricing_version=cost.pricing_version,
                request_duration=duration_ms,
                status="SUCCESS",
            )
        )
        await session.commit()
        return {
            "request_id": request_id,
            "model_name": resp.model_name,
            "embeddings": resp.embeddings,
            "usage": {"input_tokens": resp.usage.input_tokens, "total_tokens": resp.usage.total_tokens},
            "cost": {"total_cost": f"{cost.total_cost:.6f}", "currency": cost.currency},
        }
    finally:
        await limiter.release(conc_keys)


async def invoke_rerank(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    application_id: str,
    trace_id: str,
    query: str,
    documents: list[str],
    top_n: int = 5,
    model_name: str | None = None,
    vault: KeyVault | None = None,
) -> dict[str, object]:
    await apply_async_ai_rls_context(session, tenant_id)
    request_id = generate_request_id()
    t0 = time.perf_counter()
    all_candidates = await _load_tenant_candidates(session, tenant_id)
    candidates = ModelRouterEngine().resolve_candidates(
        all_candidates=all_candidates,
        strategy="EXPLICIT" if model_name else "AVAILABILITY",
        explicit_model_name=model_name,
        model_type="RERANK",
        required_capabilities=["reranking"],
    )
    chosen = candidates[0]
    api_key = await decrypt_active_provider_key(
        session,
        tenant_id=tenant_id,
        provider_id=chosen.provider.id,
        actor_user_id=user_id,
        request_id=request_id,
        allow_missing_for_local=chosen.provider.provider_type in ("mock", "ollama", "vllm"),
        vault=vault,
    )
    conn = ProviderConnectionConfig(
        provider_type=chosen.provider.provider_type,
        endpoint=chosen.model.endpoint,
        model_name=chosen.model.model_name,
        api_key=api_key,
    )
    resp: UnifiedRerankResponse = await get_provider_adapter(chosen.provider.provider_type).rerank(
        conn, UnifiedRerankRequest(request_id=request_id, query=query, documents=documents, top_n=top_n)
    )
    duration_ms = int((time.perf_counter() - t0) * 1000)
    cost = calculate_exact_cost(
        input_tokens=resp.usage.input_tokens,
        output_tokens=0,
        pricing=chosen.pricing,
        fallback_pricing_config=chosen.model.pricing_config,
    )
    session.add(
        AIModelCallLog(
            tenant_id=tenant_id,
            user_id=user_id,
            application_id=application_id,
            model_id=chosen.model.id,
            provider_id=chosen.provider.id,
            model_name=chosen.model.model_name,
            request_id=request_id,
            trace_id=trace_id,
            routing_strategy="EXPLICIT" if model_name else "AVAILABILITY",
            is_streaming=False,
            input_tokens=resp.usage.input_tokens,
            output_tokens=0,
            total_tokens=resp.usage.total_tokens,
            input_cost=cost.input_cost,
            output_cost=ZERO_COST,
            total_cost=cost.total_cost,
            currency=cost.currency,
            pricing_version=cost.pricing_version,
            request_duration=duration_ms,
            status="SUCCESS",
        )
    )
    await session.commit()
    return {
        "request_id": request_id,
        "model_name": resp.model_name,
        "results": resp.results,
        "cost": {"total_cost": f"{cost.total_cost:.6f}", "currency": cost.currency},
    }
