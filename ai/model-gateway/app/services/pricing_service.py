"""Versioned effective-time multi-currency Decimal(18,6) cost accounting engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_EVEN
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gateway import AIModel, AIModelPricingVersion

QUANT_6 = Decimal("0.000001")
ONE_MILLION = Decimal("1000000")
ZERO_COST = Decimal("0.000000")


def quantize_cost(val: Decimal) -> Decimal:
    return val.quantize(QUANT_6, rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class CostBreakdown:
    input_cost: Decimal
    output_cost: Decimal
    total_cost: Decimal
    currency: str
    pricing_version: int


async def resolve_effective_pricing(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    model_id: UUID,
    at_time: datetime | None = None,
) -> AIModelPricingVersion | None:
    ref_time = at_time or datetime.now(timezone.utc)
    stmt = (
        select(AIModelPricingVersion)
        .where(
            AIModelPricingVersion.tenant_id == tenant_id,
            AIModelPricingVersion.model_id == model_id,
            AIModelPricingVersion.effective_from <= ref_time,
        )
        .order_by(AIModelPricingVersion.effective_from.desc(), AIModelPricingVersion.version.desc())
        .limit(1)
    )
    return await session.scalar(stmt)


def calculate_exact_cost(
    *,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    pricing: AIModelPricingVersion | None = None,
    fallback_pricing_config: dict | None = None,
) -> CostBreakdown:
    """Compute exact Decimal(18,6) cost with Banker's Rounding; never mixes currencies."""
    if pricing is not None:
        currency = pricing.currency.upper()
        in_price = Decimal(str(pricing.input_price_per_1m))
        out_price = Decimal(str(pricing.output_price_per_1m))
        cached_price = Decimal(str(pricing.cached_input_price_per_1m))
        version = pricing.version
    else:
        cfg = fallback_pricing_config or {}
        currency = str(cfg.get("currency", "USD")).upper()
        in_price = Decimal(str(cfg.get("input_price_per_1m", "0")))
        out_price = Decimal(str(cfg.get("output_price_per_1m", "0")))
        cached_price = Decimal(str(cfg.get("cached_input_price_per_1m", cfg.get("input_price_per_1m", "0"))))
        version = int(cfg.get("version", 1))

    billable_cached = max(0, min(cached_tokens, input_tokens))
    billable_uncached = max(0, input_tokens - billable_cached)

    raw_in = (Decimal(billable_uncached) * in_price + Decimal(billable_cached) * cached_price) / ONE_MILLION
    raw_out = (Decimal(max(0, output_tokens)) * out_price) / ONE_MILLION

    input_cost = quantize_cost(raw_in)
    output_cost = quantize_cost(raw_out)
    total_cost = quantize_cost(input_cost + output_cost)

    return CostBreakdown(
        input_cost=input_cost,
        output_cost=output_cost,
        total_cost=total_cost,
        currency=currency,
        pricing_version=version,
    )
