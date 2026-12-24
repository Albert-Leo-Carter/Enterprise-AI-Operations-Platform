"""Category 2, 3, 4, 5 & 6: Model registration, all 8 routing strategies, safe failover, timeout & circuit breaker."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import ChatMessage
from app.core.errors import GatewayError, GatewayErrorCategory
from app.routing.circuit_breaker import ModelCircuitBreaker, get_circuit_breaker
from app.routing.rate_limiter import GatewayRateLimiter
from app.routing.router_engine import ModelRouterEngine, ROUTING_STRATEGIES
from app.services import invocation_service, registry_service


@pytest.mark.asyncio
async def test_all_eight_routing_strategies_and_capability_filtering(db_session: AsyncSession) -> None:
    assert len(ROUTING_STRATEGIES) == 8
    tid = uuid4()
    uid = uuid4()
    get_circuit_breaker().reset()

    prov, _ = await registry_service.create_provider(
        db_session, tenant_id=tid, actor_user_id=uid, code="mock-r", name="Mock Router", provider_type="mock", base_url="mock://router"
    )
    cheap, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=prov.id,
        model_name="mock-cheap",
        display_name="Mock Cheap",
        model_type="CHAT",
        endpoint=None,
        protocol=None,
        capabilities={"chat": True, "streaming": True, "vision": False, "tool_calling": False},
        context_window=32000,
        max_output_tokens=2048,
        currency="USD",
        input_price_per_1m=Decimal("0.500000"),
        output_price_per_1m=Decimal("1.000000"),
        cached_input_price_per_1m=Decimal("0.100000"),
    )
    cheap.avg_latency_ms = 220

    vision_fast, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=prov.id,
        model_name="mock-vision-fast",
        display_name="Mock Vision Fast",
        model_type="CHAT",
        endpoint=None,
        protocol=None,
        capabilities={"chat": True, "streaming": True, "vision": True, "tool_calling": True, "structured_output": True},
        context_window=128000,
        max_output_tokens=4096,
        currency="USD",
        input_price_per_1m=Decimal("5.000000"),
        output_price_per_1m=Decimal("15.000000"),
        cached_input_price_per_1m=Decimal("1.000000"),
    )
    vision_fast.avg_latency_ms = 35
    await db_session.commit()

    await registry_service.upsert_routing_policy(
        db_session,
        tenant_id=tid,
        policy_code="finance_analysis",
        name="Finance Task Policy",
        strategy="PRIORITY_FALLBACK",
        task_type="reconciliation_rca",
        required_capabilities=["tool_calling"],
        primary_model_id=vision_fast.id,
        fallback_model_ids=[str(cheap.id)],
        max_retries=1,
        timeout_seconds=15,
    )

    limiter = GatewayRateLimiter(redis_url="")
    # 1. EXPLICIT
    r_exp = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="test",
        trace_id="t1",
        messages=[ChatMessage(role="user", content="hello")],
        model_name="mock-cheap",
        routing_strategy="EXPLICIT",
        rate_limiter=limiter,
    )
    assert r_exp["model_name"] == "mock-cheap"

    # 2. LOWEST_COST -> picks mock-cheap
    r_cost = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="test",
        trace_id="t2",
        messages=[ChatMessage(role="user", content="hello")],
        routing_strategy="LOWEST_COST",
        preferred_currency="USD",
        rate_limiter=limiter,
    )
    assert r_cost["model_name"] == "mock-cheap"

    # 3. LOWEST_LATENCY -> picks mock-vision-fast (avg 35ms vs 220ms)
    get_circuit_breaker().reset()
    cheap.avg_latency_ms = 220
    vision_fast.avg_latency_ms = 35
    await db_session.commit()
    r_lat = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="test",
        trace_id="t3",
        messages=[ChatMessage(role="user", content="hello")],
        routing_strategy="LOWEST_LATENCY",
        rate_limiter=limiter,
    )
    assert r_lat["model_name"] == "mock-vision-fast"

    # 4. CAPABILITY (vision) -> rejects mock-cheap, selects mock-vision-fast
    r_cap = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="test",
        trace_id="t4",
        messages=[ChatMessage(role="user", content="analyze image")],
        routing_strategy="CAPABILITY",
        required_capabilities=["vision"],
        rate_limiter=limiter,
    )
    assert r_cap["model_name"] == "mock-vision-fast"

    # Explicit model missing required capability -> 400 CAPABILITY_UNSUPPORTED
    with pytest.raises(GatewayError) as exc_cap:
        await invocation_service.invoke_chat_completion(
            db_session,
            tenant_id=tid,
            user_id=uid,
            application_id="test",
            trace_id="t5",
            messages=[ChatMessage(role="user", content="analyze image")],
            model_name="mock-cheap",
            required_capabilities=["vision"],
            rate_limiter=limiter,
        )
    assert exc_cap.value.category == GatewayErrorCategory.CAPABILITY_UNSUPPORTED
    assert exc_cap.value.status_code == 400

    # 5. TASK_TYPE & 6. TENANT_POLICY
    r_task = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="reconcilex",
        trace_id="t6",
        messages=[ChatMessage(role="user", content="explain discrepancy")],
        routing_strategy="TASK_TYPE",
        task_type="reconciliation_rca",
        rate_limiter=limiter,
    )
    assert r_task["model_name"] == "mock-vision-fast"

    r_pol = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="reconcilex",
        trace_id="t7",
        messages=[ChatMessage(role="user", content="policy route")],
        routing_strategy="TENANT_POLICY",
        policy_code="finance_analysis",
        rate_limiter=limiter,
    )
    assert r_pol["model_name"] == "mock-vision-fast"

    # 7. AVAILABILITY
    r_avail = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="test",
        trace_id="t8",
        messages=[ChatMessage(role="user", content="avail")],
        routing_strategy="AVAILABILITY",
        rate_limiter=limiter,
    )
    assert r_avail["model_name"] in {"mock-cheap", "mock-vision-fast"}


@pytest.mark.asyncio
async def test_failover_avoids_blind_retry_and_trips_circuit_breaker(db_session: AsyncSession) -> None:
    tid = uuid4()
    uid = uuid4()
    get_circuit_breaker().reset()

    # Primary provider always returns simulated 401 AUTH_ERROR; backup succeeds
    p_fail, _ = await registry_service.create_provider(
        db_session, tenant_id=tid, actor_user_id=uid, code="mock-fail", name="Failing Primary", provider_type="mock", base_url="mock://fail-auth"
    )
    p_ok, _ = await registry_service.create_provider(
        db_session, tenant_id=tid, actor_user_id=uid, code="mock-ok", name="Healthy Backup", provider_type="mock", base_url="mock://healthy"
    )
    m_fail, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=p_fail.id,
        model_name="primary-auth-fail",
        display_name="Primary",
        model_type="CHAT",
        endpoint="mock://fail-auth",
        protocol="mock",
        capabilities={"chat": True},
        context_window=32000,
        max_output_tokens=2048,
        currency="USD",
        input_price_per_1m=Decimal("1"),
        output_price_per_1m=Decimal("1"),
        cached_input_price_per_1m=Decimal("0"),
    )
    m_ok, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=p_ok.id,
        model_name="backup-healthy",
        display_name="Backup",
        model_type="CHAT",
        endpoint="mock://healthy",
        protocol="mock",
        capabilities={"chat": True},
        context_window=32000,
        max_output_tokens=2048,
        currency="USD",
        input_price_per_1m=Decimal("1"),
        output_price_per_1m=Decimal("1"),
        cached_input_price_per_1m=Decimal("0"),
    )
    await registry_service.upsert_routing_policy(
        db_session,
        tenant_id=tid,
        policy_code="ha_fallback",
        name="HA Fallback",
        strategy="PRIORITY_FALLBACK",
        task_type="ha_chat",
        required_capabilities=[],
        primary_model_id=m_fail.id,
        fallback_model_ids=[str(m_ok.id)],
        max_retries=2,
        timeout_seconds=10,
    )

    limiter = GatewayRateLimiter(redis_url="")
    # 1. Auth error on primary -> trips circuit breaker immediately and fails over to backup-healthy
    res = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="test",
        trace_id="tf1",
        messages=[ChatMessage(role="user", content="failover please")],
        routing_strategy="TENANT_POLICY",
        policy_code="ha_fallback",
        rate_limiter=limiter,
    )
    assert res["model_name"] == "backup-healthy"
    assert res["fallback_used"] is True
    assert get_circuit_breaker().is_open(str(m_fail.id)) is True

    # 2. Invalid parameter (400) MUST NOT retry or fail over!
    p_inv, _ = await registry_service.create_provider(
        db_session, tenant_id=tid, actor_user_id=uid, code="mock-inv", name="Invalid Param", provider_type="mock", base_url="mock://fail-invalid"
    )
    m_inv, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=p_inv.id,
        model_name="primary-invalid",
        display_name="Invalid",
        model_type="CHAT",
        endpoint="mock://fail-invalid",
        protocol="mock",
        capabilities={"chat": True},
        context_window=32000,
        max_output_tokens=2048,
        currency="USD",
        input_price_per_1m=Decimal("1"),
        output_price_per_1m=Decimal("1"),
        cached_input_price_per_1m=Decimal("0"),
    )
    await registry_service.upsert_routing_policy(
        db_session,
        tenant_id=tid,
        policy_code="inv_policy",
        name="Inv Policy",
        strategy="PRIORITY_FALLBACK",
        task_type=None,
        required_capabilities=[],
        primary_model_id=m_inv.id,
        fallback_model_ids=[str(m_ok.id)],
        max_retries=2,
        timeout_seconds=10,
    )
    with pytest.raises(GatewayError) as exc_400:
        await invocation_service.invoke_chat_completion(
            db_session,
            tenant_id=tid,
            user_id=uid,
            application_id="test",
            trace_id="tf2",
            messages=[ChatMessage(role="user", content="bad param")],
            routing_strategy="TENANT_POLICY",
            policy_code="inv_policy",
            rate_limiter=limiter,
        )
    assert exc_400.value.category == GatewayErrorCategory.INVALID_REQUEST_ERROR
    assert exc_400.value.status_code == 400


@pytest.mark.asyncio
async def test_read_timeout_blocks_same_model_retry_to_prevent_double_billing() -> None:
    cb = ModelCircuitBreaker(failure_threshold=3, open_seconds=30)
    router = ModelRouterEngine(circuit_breaker=cb)

    class _Dummy:
        def __init__(self, mid: str) -> None:
            self.model = type("M", (), {"id": mid})()

    attempts: dict[str, int] = {"m1": 0, "m2": 0}

    async def _invoker(cand):
        mid = str(cand.model.id)
        attempts[mid] += 1
        if mid == "m1":
            raise GatewayError(
                "read timeout",
                category=GatewayErrorCategory.TIMEOUT_ERROR,
                status_code=504,
                retryable_same_model=False,
                allow_failover=True,
            )
        return "backup-ok"

    result, chosen, fallback = await router.execute_with_failover(
        candidates=[_Dummy("m1"), _Dummy("m2")],  # type: ignore[list-item]
        max_retries_per_model=3,
        invoker=_invoker,
    )
    assert result == "backup-ok"
    assert str(chosen.model.id) == "m2"
    assert fallback is True
    # Crucial anti-double-billing proof: m1 was attempted EXACTLY ONCE despite max_retries=3!
    assert attempts["m1"] == 1
    assert attempts["m2"] == 1
