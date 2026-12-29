"""Multi-dimensional Token, multi-currency Decimal Cost, latency, and health analytics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import String, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rls import apply_async_ai_rls_context
from app.models.gateway import AIModel, AIModelCallLog, AIModelProvider
from app.routing.circuit_breaker import get_circuit_breaker
from app.services.pricing_service import ZERO_COST, quantize_cost


def _date_bucket_exprs(session: AsyncSession):
    dialect_name = getattr(getattr(session, "bind", None), "dialect", None)
    dname = getattr(dialect_name, "name", "") if dialect_name is not None else ""
    if dname == "postgresql":
        utc_ts = AIModelCallLog.created_at.op("AT TIME ZONE")("UTC")
        return func.to_char(utc_ts, "YYYY-MM-DD"), func.to_char(utc_ts, "YYYY-MM")
    return (
        func.substr(cast(AIModelCallLog.created_at, String), 1, 10),
        func.substr(cast(AIModelCallLog.created_at, String), 1, 7),
    )


async def get_usage_and_cost_analytics(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    days: int = 30,
) -> dict[str, object]:
    """Aggregate Token, multi-currency Decimal costs, failure rates, and trends via SQL GROUP BY (MGW-08).

    NEVER sums amounts across different currencies (USD, CNY, EUR, etc.).
    """
    await apply_async_ai_rls_context(session, tenant_id)
    since = datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 365)))
    base_filter = (AIModelCallLog.tenant_id == tenant_id, AIModelCallLog.created_at >= since)
    failed_case = case((AIModelCallLog.status == "FAILED", 1), else_=0)
    fallback_case = case((AIModelCallLog.fallback_used.is_(True), 1), else_=0)
    curr_expr = func.upper(func.coalesce(AIModelCallLog.currency, "USD"))

    # 1. Global summary (single SQL aggregation query)
    summary_row = (
        await session.execute(
            select(
                func.count(AIModelCallLog.id),
                func.coalesce(func.sum(failed_case), 0),
                func.coalesce(func.sum(fallback_case), 0),
                func.coalesce(func.sum(AIModelCallLog.input_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.output_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.cached_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.total_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.request_duration), 0),
            ).where(*base_filter)
        )
    ).one()

    total_calls = int(summary_row[0] or 0)
    failed_calls = int(summary_row[1] or 0)
    fallback_calls = int(summary_row[2] or 0)
    total_input = int(summary_row[3] or 0)
    total_output = int(summary_row[4] or 0)
    total_cached = int(summary_row[5] or 0)
    total_tokens = int(summary_row[6] or 0)
    total_duration = int(summary_row[7] or 0)
    avg_duration_ms = int(round(total_duration / total_calls)) if total_calls else 0
    failure_rate = round((failed_calls / total_calls) * 100.0, 2) if total_calls else 0.0

    # 2. Costs strictly grouped by currency
    curr_rows = (
        await session.execute(
            select(curr_expr.label("curr"), func.coalesce(func.sum(AIModelCallLog.total_cost), 0))
            .where(*base_filter)
            .group_by(curr_expr)
            .order_by(curr_expr.asc())
        )
    ).all()
    costs_by_currency = {
        str(c): f"{quantize_cost(Decimal(str(amt or '0'))):.6f}" for c, amt in curr_rows
    }

    # 3. By model + currency
    model_name_expr = func.coalesce(AIModelCallLog.model_name, "unknown")
    model_agg = (
        await session.execute(
            select(
                model_name_expr,
                curr_expr,
                func.count(AIModelCallLog.id),
                func.coalesce(func.sum(failed_case), 0),
                func.coalesce(func.sum(AIModelCallLog.input_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.output_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.total_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.total_cost), 0),
                func.coalesce(func.sum(AIModelCallLog.request_duration), 0),
            )
            .where(*base_filter)
            .group_by(model_name_expr, curr_expr)
        )
    ).all()
    model_rows = [
        {
            "model_name": str(mname),
            "currency": str(curr),
            "calls": int(cnt or 0),
            "failed": int(fcnt or 0),
            "input_tokens": int(in_tok or 0),
            "output_tokens": int(out_tok or 0),
            "total_tokens": int(tot_tok or 0),
            "total_cost": f"{quantize_cost(Decimal(str(cost_sum or '0'))):.6f}",
            "avg_latency_ms": int(round(int(dur_sum or 0) / max(1, int(cnt or 0)))),
        }
        for mname, curr, cnt, fcnt, in_tok, out_tok, tot_tok, cost_sum, dur_sum in model_agg
    ]

    # 4. By user + currency
    user_agg = (
        await session.execute(
            select(
                AIModelCallLog.user_id,
                curr_expr,
                func.count(AIModelCallLog.id),
                func.coalesce(func.sum(AIModelCallLog.total_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.total_cost), 0),
            )
            .where(*base_filter)
            .group_by(AIModelCallLog.user_id, curr_expr)
        )
    ).all()
    by_user = [
        {
            "user_id": str(uid),
            "currency": str(curr),
            "calls": int(cnt or 0),
            "total_tokens": int(tot_tok or 0),
            "total_cost": f"{quantize_cost(Decimal(str(cost_sum or '0'))):.6f}",
        }
        for uid, curr, cnt, tot_tok, cost_sum in user_agg
    ]

    # 5. By application + currency
    app_expr = func.coalesce(AIModelCallLog.application_id, "unknown")
    app_agg = (
        await session.execute(
            select(
                app_expr,
                curr_expr,
                func.count(AIModelCallLog.id),
                func.coalesce(func.sum(AIModelCallLog.total_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.total_cost), 0),
            )
            .where(*base_filter)
            .group_by(app_expr, curr_expr)
        )
    ).all()
    by_app = [
        {
            "application_id": str(app_id),
            "currency": str(curr),
            "calls": int(cnt or 0),
            "total_tokens": int(tot_tok or 0),
            "total_cost": f"{quantize_cost(Decimal(str(cost_sum or '0'))):.6f}",
        }
        for app_id, curr, cnt, tot_tok, cost_sum in app_agg
    ]

    # 6. Daily token trend & daily/monthly costs by currency
    day_expr, month_expr = _date_bucket_exprs(session)
    daily_tok_agg = (
        await session.execute(
            select(
                day_expr,
                func.count(AIModelCallLog.id),
                func.coalesce(func.sum(AIModelCallLog.input_tokens), 0),
                func.coalesce(func.sum(AIModelCallLog.output_tokens), 0),
                func.coalesce(func.sum(failed_case), 0),
            )
            .where(*base_filter)
            .group_by(day_expr)
            .order_by(day_expr.asc())
        )
    ).all()
    daily_token_trend = [
        {
            "date": str(d),
            "calls": int(cnt or 0),
            "input_tokens": int(in_tok or 0),
            "output_tokens": int(out_tok or 0),
            "failed": int(fcnt or 0),
        }
        for d, cnt, in_tok, out_tok, fcnt in daily_tok_agg
    ]

    daily_cost_agg = (
        await session.execute(
            select(day_expr, curr_expr, func.coalesce(func.sum(AIModelCallLog.total_cost), 0))
            .where(*base_filter)
            .group_by(day_expr, curr_expr)
            .order_by(day_expr.asc(), curr_expr.asc())
        )
    ).all()
    daily_costs_by_currency = [
        {"date": str(d), "currency": str(c), "total_cost": f"{quantize_cost(Decimal(str(amt or '0'))):.6f}"}
        for d, c, amt in daily_cost_agg
    ]

    monthly_cost_agg = (
        await session.execute(
            select(month_expr, curr_expr, func.coalesce(func.sum(AIModelCallLog.total_cost), 0))
            .where(*base_filter)
            .group_by(month_expr, curr_expr)
            .order_by(month_expr.asc(), curr_expr.asc())
        )
    ).all()
    monthly_costs_by_currency = [
        {"month": str(m), "currency": str(c), "total_cost": f"{quantize_cost(Decimal(str(amt or '0'))):.6f}"}
        for m, c, amt in monthly_cost_agg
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
            "costs_by_currency": costs_by_currency,
        },
        "by_model": model_rows,
        "by_user": by_user,
        "by_application": by_app,
        "daily_token_trend": daily_token_trend,
        "daily_costs_by_currency": daily_costs_by_currency,
        "monthly_costs_by_currency": monthly_costs_by_currency,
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
