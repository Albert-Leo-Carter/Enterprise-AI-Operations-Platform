"""Multi-dimensional Token, multi-currency Decimal Cost, latency, and health analytics."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rls import apply_async_ai_rls_context
from app.models.gateway import AIModel, AIModelCallLog, AIModelProvider
from app.routing.circuit_breaker import get_circuit_breaker
from app.services.pricing_service import ZERO_COST, quantize_cost


async def get_usage_and_cost_analytics(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    days: int = 30,
) -> dict[str, object]:
    """Aggregate Token, multi-currency Decimal costs, failure rates, and trends.

    NEVER sums amounts across different currencies (USD, CNY, EUR, etc.).
    """
    await apply_async_ai_rls_context(session, tenant_id)
    since = datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 365)))
    rows = (
        await session.scalars(
            select(AIModelCallLog)
            .where(AIModelCallLog.tenant_id == tenant_id, AIModelCallLog.created_at >= since)
            .order_by(AIModelCallLog.created_at.asc())
        )
    ).all()

    total_calls = len(rows)
    failed_calls = sum(1 for r in rows if r.status == "FAILED")
    fallback_calls = sum(1 for r in rows if r.fallback_used)
    total_input = sum(r.input_tokens for r in rows)
    total_output = sum(r.output_tokens for r in rows)
    total_cached = sum(r.cached_tokens for r in rows)
    total_tokens = sum(r.total_tokens for r in rows)
    avg_duration_ms = int(round(sum(r.request_duration for r in rows) / total_calls)) if total_calls else 0
    failure_rate = round((failed_calls / total_calls) * 100.0, 2) if total_calls else 0.0

    # Strictly grouped by currency (NEVER add USD + CNY!)
    costs_by_currency: dict[str, Decimal] = defaultdict(lambda: ZERO_COST)
    by_model: dict[tuple[str, str], dict[str, object]] = {}
    by_user: dict[tuple[str, str], dict[str, object]] = {}
    by_app: dict[tuple[str, str], dict[str, object]] = {}
    daily_tokens: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0, "failed": 0})
    daily_costs: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO_COST)
    monthly_costs: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO_COST)

    for r in rows:
        curr = (r.currency or "USD").upper()
        cost_dec = Decimal(str(r.total_cost or "0"))
        costs_by_currency[curr] = quantize_cost(costs_by_currency[curr] + cost_dec)

        day_key = r.created_at.strftime("%Y-%m-%d")
        month_key = r.created_at.strftime("%Y-%m")
        daily_tokens[day_key]["calls"] += 1
        daily_tokens[day_key]["input_tokens"] += r.input_tokens
        daily_tokens[day_key]["output_tokens"] += r.output_tokens
        if r.status == "FAILED":
            daily_tokens[day_key]["failed"] += 1
        daily_costs[(day_key, curr)] = quantize_cost(daily_costs[(day_key, curr)] + cost_dec)
        monthly_costs[(month_key, curr)] = quantize_cost(monthly_costs[(month_key, curr)] + cost_dec)

        m_key = (r.model_name or "unknown", curr)
        if m_key not in by_model:
            by_model[m_key] = {
                "model_name": m_key[0],
                "currency": curr,
                "calls": 0,
                "failed": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "total_cost": ZERO_COST,
                "duration_sum": 0,
            }
        bm = by_model[m_key]
        bm["calls"] = int(bm["calls"]) + 1
        bm["failed"] = int(bm["failed"]) + (1 if r.status == "FAILED" else 0)
        bm["input_tokens"] = int(bm["input_tokens"]) + r.input_tokens
        bm["output_tokens"] = int(bm["output_tokens"]) + r.output_tokens
        bm["total_tokens"] = int(bm["total_tokens"]) + r.total_tokens
        bm["total_cost"] = quantize_cost(Decimal(str(bm["total_cost"])) + cost_dec)
        bm["duration_sum"] = int(bm["duration_sum"]) + r.request_duration

        u_key = (str(r.user_id), curr)
        if u_key not in by_user:
            by_user[u_key] = {"user_id": u_key[0], "currency": curr, "calls": 0, "total_tokens": 0, "total_cost": ZERO_COST}
        by_user[u_key]["calls"] = int(by_user[u_key]["calls"]) + 1
        by_user[u_key]["total_tokens"] = int(by_user[u_key]["total_tokens"]) + r.total_tokens
        by_user[u_key]["total_cost"] = quantize_cost(Decimal(str(by_user[u_key]["total_cost"])) + cost_dec)

        a_key = (r.application_id or "unknown", curr)
        if a_key not in by_app:
            by_app[a_key] = {"application_id": a_key[0], "currency": curr, "calls": 0, "total_tokens": 0, "total_cost": ZERO_COST}
        by_app[a_key]["calls"] = int(by_app[a_key]["calls"]) + 1
        by_app[a_key]["total_tokens"] = int(by_app[a_key]["total_tokens"]) + r.total_tokens
        by_app[a_key]["total_cost"] = quantize_cost(Decimal(str(by_app[a_key]["total_cost"])) + cost_dec)

    model_rows = [
        {
            "model_name": v["model_name"],
            "currency": v["currency"],
            "calls": v["calls"],
            "failed": v["failed"],
            "input_tokens": v["input_tokens"],
            "output_tokens": v["output_tokens"],
            "total_tokens": v["total_tokens"],
            "total_cost": f"{v['total_cost']:.6f}",
            "avg_latency_ms": int(round(int(v["duration_sum"]) / max(1, int(v["calls"])))),
        }
        for v in by_model.values()
    ]

    return {
        "window_days": days,
        "summary": {
            "total_calls": total_calls,
            "failed_calls": failed_calls,
            "fallback_calls": fallback_calls,
            "failure_rate_pct": failure_rate,
            "avg_latency_ms": avg_duration_ms,
            "input_tokens": total_input,
            "output_tokens": total_output,
            "cached_tokens": total_cached,
            "total_tokens": total_tokens,
            "costs_by_currency": {k: f"{v:.6f}" for k, v in sorted(costs_by_currency.items())},
        },
        "by_model": model_rows,
        "by_user": [
            {**v, "total_cost": f"{v['total_cost']:.6f}"} for v in by_user.values()
        ],
        "by_application": [
            {**v, "total_cost": f"{v['total_cost']:.6f}"} for v in by_app.values()
        ],
        "daily_token_trend": [{"date": d, **vals} for d, vals in sorted(daily_tokens.items())],
        "daily_costs_by_currency": [
            {"date": d, "currency": c, "total_cost": f"{amt:.6f}"}
            for (d, c), amt in sorted(daily_costs.items())
        ],
        "monthly_costs_by_currency": [
            {"month": m, "currency": c, "total_cost": f"{amt:.6f}"}
            for (m, c), amt in sorted(monthly_costs.items())
        ],
    }


async def get_health_monitoring_snapshot(session: AsyncSession, *, tenant_id: UUID) -> dict[str, object]:
    await apply_async_ai_rls_context(session, tenant_id)
    providers = (await session.scalars(select(AIModelProvider).where(AIModelProvider.tenant_id == tenant_id))).all()
    models = (await session.scalars(select(AIModel).where(AIModel.tenant_id == tenant_id))).all()
    cb = get_circuit_breaker()
    return {
        "providers": [
            {
                "id": str(p.id),
                "code": p.code,
                "name": p.name,
                "provider_type": p.provider_type,
                "status": p.status,
                "health_status": p.health_status,
                "last_health_check_at": p.last_health_check_at.isoformat() if p.last_health_check_at else None,
                "last_health_message": p.last_health_message,
            }
            for p in providers
        ],
        "models": [
            {
                "id": str(m.id),
                "provider_id": str(m.provider_id),
                "model_name": m.model_name,
                "display_name": m.display_name,
                "model_type": m.model_type,
                "status": m.status,
                "health_status": m.health_status,
                "avg_latency_ms": m.avg_latency_ms,
                "circuit_breaker": cb.get_snapshot(str(m.id)),
            }
            for m in models
        ],
    }


async def list_call_logs(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    model_name: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, object]:
    await apply_async_ai_rls_context(session, tenant_id)
    stmt = select(AIModelCallLog).where(AIModelCallLog.tenant_id == tenant_id)
    count_stmt = select(func.count(AIModelCallLog.id)).where(AIModelCallLog.tenant_id == tenant_id)
    if model_name:
        stmt = stmt.where(AIModelCallLog.model_name == model_name)
        count_stmt = count_stmt.where(AIModelCallLog.model_name == model_name)
    if status:
        stmt = stmt.where(AIModelCallLog.status == status)
        count_stmt = count_stmt.where(AIModelCallLog.status == status)
    total = int(await session.scalar(count_stmt) or 0)
    rows = (
        await session.scalars(
            stmt.order_by(AIModelCallLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).all()
    return {
        "items": [
            {
                "id": str(r.id),
                "tenant_id": str(r.tenant_id),
                "user_id": str(r.user_id),
                "application_id": r.application_id,
                "model_id": str(r.model_id) if r.model_id else None,
                "provider_id": str(r.provider_id) if r.provider_id else None,
                "model_name": r.model_name,
                "request_id": r.request_id,
                "trace_id": r.trace_id,
                "routing_strategy": r.routing_strategy,
                "is_streaming": r.is_streaming,
                "fallback_used": r.fallback_used,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "cached_tokens": r.cached_tokens,
                "total_tokens": r.total_tokens,
                "input_cost": f"{r.input_cost:.6f}",
                "output_cost": f"{r.output_cost:.6f}",
                "total_cost": f"{r.total_cost:.6f}",
                "currency": r.currency,
                "pricing_version": r.pricing_version,
                "request_duration": r.request_duration,
                "status": r.status,
                "error_category": r.error_category,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
