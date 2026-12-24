"""Category 8 & 9: Exact Decimal(18,6) Banker's Rounding, versioned effective pricing, and multi-currency separation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import ChatMessage
from app.services import analytics_service, invocation_service, registry_service
from app.services.pricing_service import calculate_exact_cost, quantize_cost, resolve_effective_pricing


def test_decimal_bankers_rounding_and_cached_token_pricing() -> None:
    # Verify ROUND_HALF_EVEN on exact midpoint at 7th decimal digit
    assert quantize_cost(Decimal("0.0000025")) == Decimal("0.000002")
    assert quantize_cost(Decimal("0.0000035")) == Decimal("0.000004")

    # 1,000 input tokens (400 cached @ $0.50/1M + 600 uncached @ $2.00/1M) + 500 output @ $8.00/1M
    # input = (600*2 + 400*0.5)/1e6 = 1400/1e6 = 0.001400
    # output = (500*8)/1e6 = 4000/1e6 = 0.004000 -> total = 0.005400 USD
    breakdown = calculate_exact_cost(
        input_tokens=1000,
        output_tokens=500,
        cached_tokens=400,
        fallback_pricing_config={
            "currency": "USD",
            "input_price_per_1m": "2.000000",
            "output_price_per_1m": "8.000000",
            "cached_input_price_per_1m": "0.500000",
            "version": 1,
        },
    )
    assert breakdown.input_cost == Decimal("0.001400")
    assert breakdown.output_cost == Decimal("0.004000")
    assert breakdown.total_cost == Decimal("0.005400")
    assert breakdown.currency == "USD"


@pytest.mark.asyncio
async def test_versioned_effective_time_pricing_and_multicurrency_analytics(db_session: AsyncSession) -> None:
    tid = uuid4()
    uid = uuid4()

    prov, _ = await registry_service.create_provider(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        code="mock-billing",
        name="Mock Billing Provider",
        provider_type="mock",
        base_url="mock://billing-test",
    )

    usd_model, v1 = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=prov.id,
        model_name="mock-usd-pro",
        display_name="Mock USD Pro",
        model_type="CHAT",
        endpoint=None,
        protocol=None,
        capabilities={"chat": True, "streaming": True},
        context_window=128000,
        max_output_tokens=4096,
        currency="USD",
        input_price_per_1m=Decimal("10.000000"),
        output_price_per_1m=Decimal("30.000000"),
        cached_input_price_per_1m=Decimal("2.500000"),
    )
    assert v1.version == 1

    # Add a future pricing version (effective tomorrow) -> must NOT override active pricing yet!
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    v2_future = await registry_service.add_pricing_version(
        db_session,
        tenant_id=tid,
        model_id=usd_model.id,
        actor_user_id=uid,
        currency="USD",
        input_price_per_1m=Decimal("99.000000"),
        output_price_per_1m=Decimal("99.000000"),
        cached_input_price_per_1m=Decimal("50.000000"),
        effective_from=tomorrow,
    )
    assert v2_future.version == 2

    active_now = await resolve_effective_pricing(db_session, tenant_id=tid, model_id=usd_model.id)
    assert active_now is not None and active_now.version == 1
    active_later = await resolve_effective_pricing(
        db_session, tenant_id=tid, model_id=usd_model.id, at_time=tomorrow + timedelta(hours=1)
    )
    assert active_later is not None and active_later.version == 2

    # Register a second model priced in CNY
    cny_model, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=prov.id,
        model_name="mock-qwen-cny",
        display_name="Mock Qwen CNY",
        model_type="CHAT",
        endpoint=None,
        protocol=None,
        capabilities={"chat": True, "streaming": True},
        context_window=128000,
        max_output_tokens=4096,
        currency="CNY",
        input_price_per_1m=Decimal("4.000000"),
        output_price_per_1m=Decimal("12.000000"),
        cached_input_price_per_1m=Decimal("1.000000"),
    )

    res_usd = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="reconcilex",
        trace_id="tr-usd",
        messages=[ChatMessage(role="user", content="Calculate USD call billing accurately.")],
        model_name=usd_model.model_name,
    )
    res_cny = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="eaop_console",
        trace_id="tr-cny",
        messages=[ChatMessage(role="user", content="Calculate CNY call billing accurately.")],
        model_name=cny_model.model_name,
    )
    assert res_usd["cost"]["currency"] == "USD"
    assert res_cny["cost"]["currency"] == "CNY"

    analytics = await analytics_service.get_usage_and_cost_analytics(db_session, tenant_id=tid, days=7)
    summary = analytics["summary"]
    assert summary["total_calls"] == 2
    assert summary["total_tokens"] == res_usd["usage"]["total_tokens"] + res_cny["usage"]["total_tokens"]

    # Strict multi-currency invariant: USD and CNY totals MUST be stored independently, NEVER summed!
    costs_by_curr = summary["costs_by_currency"]
    assert set(costs_by_curr.keys()) == {"USD", "CNY"}
    assert Decimal(costs_by_curr["USD"]) == Decimal(res_usd["cost"]["total_cost"])
    assert Decimal(costs_by_curr["CNY"]) == Decimal(res_cny["cost"]["total_cost"])
    assert len(analytics["by_application"]) == 2
    assert len(analytics["by_user"]) == 2
    assert len(analytics["daily_costs_by_currency"]) == 2
    assert len(analytics["monthly_costs_by_currency"]) == 2
