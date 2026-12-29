"""Core Trace aggregation, multi-currency Decimal(18,6) Cost Ledger, and Overview service."""

from __future__ import annotations

from collections import defaultdict
import csv
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_EVEN
import io
import math
from typing import Any
from uuid import UUID

from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ForbiddenError, NotFoundError, ValidationError
from app.core.iam_auth import ObsIdentity
from app.core.ids import new_span_id, utcnow
from app.core.redaction import sanitize_obs_payload, sanitize_obs_text
from app.core.redis_client import get_redis_store
from app.core.rls import bind_rls_context
from app.models.observability import (
    AIObsAlertEvent,
    AIObsCostLedger,
    AIObsEvalRun,
    AIObsTraceSpan,
)
from app.schemas.observability import TraceSpanIngestRequest
from app.telemetry.metrics import SPAN_LATENCY_MS, SPANS_INGESTED_TOTAL, TOKENS_RECORDED_TOTAL

_Q6 = Decimal("0.000001")


def q6(value: Decimal | int | float | str) -> Decimal:
    """Quantize monetary values to Decimal(18, 6) with banker's rounding (ROUND_HALF_EVEN)."""
    return Decimal(str(value)).quantize(_Q6, rounding=ROUND_HALF_EVEN)


def compute_percentile(values: list[int | float], percentile: float) -> float:
    """Compute deterministic nearest-rank / linear interpolated percentile in ms."""
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (percentile / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 2)
    frac = rank - lo
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * frac, 2)


def resolve_scope_tenant_filter(identity: ObsIdentity, target_tenant_id: UUID | None) -> UUID | None:
    """Resolve effective tenant_id filter.

    - Standard subsidiary identity: strictly locked to `identity.tenant_id`; passing a
      different `target_tenant_id` raises 403 ForbiddenError.
    - HQ supervisory read-only identity: may pass `target_tenant_id` to inspect a specific
      subsidiary or omit it (`None`) for cross-subsidiary group-wide aggregation.
    """
    if identity.is_hq_supervisory:
        return target_tenant_id
    if target_tenant_id is not None and target_tenant_id != identity.tenant_id:
        raise ForbiddenError("Cross-tenant observability query is strictly forbidden for subsidiary sessions")
    return identity.tenant_id


def _serialize_span(span: AIObsTraceSpan) -> dict[str, Any]:
    return {
        "id": str(span.id),
        "tenant_id": str(span.tenant_id),
        "trace_id": span.trace_id,
        "span_id": span.span_id,
        "parent_span_id": span.parent_span_id,
        "source_module": span.source_module,
        "operation_name": span.operation_name,
        "status": span.status,
        "application_id": span.application_id,
        "model_code": span.model_code,
        "provider_code": span.provider_code,
        "agent_code": span.agent_code,
        "latency_ms": span.latency_ms,
        "input_tokens": span.input_tokens,
        "output_tokens": span.output_tokens,
        "cached_tokens": span.cached_tokens,
        "total_tokens": span.total_tokens,
        "cost_decimal": str(q6(span.cost_decimal)),
        "currency": span.currency,
        "hallucination_score": span.hallucination_score,
        "attributes_redacted": span.attributes_redacted,
        "error_message_redacted": span.error_message_redacted,
        "started_at": span.started_at.isoformat(),
        "ended_at": span.ended_at.isoformat(),
        "created_at": span.created_at.isoformat(),
    }


async def ingest_trace_span(
    session: AsyncSession,
    identity: ObsIdentity,
    req: TraceSpanIngestRequest,
) -> dict[str, Any]:
    if identity.is_hq_supervisory:
        raise ForbiddenError("HQ supervisory session is strictly read-only and cannot ingest spans")

    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=False)

    now = utcnow()
    started_at = req.started_at or now
    ended_at = req.ended_at or now
    currency = req.currency.strip().upper()
    input_cost = q6(req.input_cost)
    output_cost = q6(req.output_cost)
    total_cost = q6(req.total_cost) if req.total_cost is not None else q6(input_cost + output_cost)
    total_tokens = int(req.input_tokens) + int(req.output_tokens)
    span_id = (req.span_id or "").strip() or new_span_id()

    safe_attrs = sanitize_obs_payload(req.attributes)
    safe_err = sanitize_obs_text(req.error_message, max_len=512) if req.error_message else None

    span = AIObsTraceSpan(
        tenant_id=identity.tenant_id,
        trace_id=req.trace_id.strip(),
        span_id=span_id,
        parent_span_id=req.parent_span_id,
        source_module=req.source_module,
        operation_name=req.operation_name.strip(),
        status=req.status,
        application_id=req.application_id.strip() or identity.application_id,
        model_code=req.model_code,
        provider_code=req.provider_code,
        agent_code=req.agent_code,
        user_id=identity.user_id,
        latency_ms=int(req.latency_ms),
        input_tokens=int(req.input_tokens),
        output_tokens=int(req.output_tokens),
        cached_tokens=int(req.cached_tokens),
        total_tokens=total_tokens,
        cost_decimal=total_cost,
        currency=currency,
        hallucination_score=req.hallucination_score,
        attributes_redacted=safe_attrs if isinstance(safe_attrs, dict) else {},
        error_message_redacted=safe_err,
        started_at=started_at,
        ended_at=ended_at,
        created_at=now,
    )
    session.add(span)

    ledger = AIObsCostLedger(
        tenant_id=identity.tenant_id,
        trace_id=span.trace_id,
        span_id=span.span_id,
        source_module=span.source_module,
        application_id=span.application_id,
        model_code=span.model_code or "unknown",
        provider_code=span.provider_code or "unknown",
        agent_code=span.agent_code,
        user_id=identity.user_id,
        input_tokens=span.input_tokens,
        output_tokens=span.output_tokens,
        cached_tokens=span.cached_tokens,
        total_tokens=span.total_tokens,
        input_cost=input_cost,
        output_cost=output_cost,
        total_cost=total_cost,
        currency=currency,
        billing_date=started_at.date(),
        created_at=now,
    )
    session.add(ledger)

    # Record live sliding-window counter in Redis under `eaop:ai:obs:` (Fail-Closed)
    prefix = get_settings().REDIS_KEY_PREFIX
    hour_bucket = now.strftime("%Y%m%d%H")
    counter_key = f"{prefix}counter:{identity.tenant_id}:{span.source_module}:{hour_bucket}"
    await get_redis_store().increment_window_counter(counter_key, amount=1, ttl_seconds=7200)

    await session.commit()
    await session.refresh(span)

    SPANS_INGESTED_TOTAL.labels(source_module=span.source_module, status=span.status).inc()
    SPAN_LATENCY_MS.labels(source_module=span.source_module).observe(float(span.latency_ms))
    if span.input_tokens:
        TOKENS_RECORDED_TOTAL.labels(source_module=span.source_module, token_type="input").inc(span.input_tokens)
    if span.output_tokens:
        TOKENS_RECORDED_TOTAL.labels(source_module=span.source_module, token_type="output").inc(span.output_tokens)

    return _serialize_span(span)


async def get_overview(
    session: AsyncSession,
    identity: ObsIdentity,
    *,
    window_hours: int = 24,
    target_tenant_id: UUID | None = None,
) -> dict[str, Any]:
    if window_hours < 1 or window_hours > 24 * 90:
        raise ValidationError("window_hours must be between 1 and 2160")

    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    since = utcnow() - timedelta(hours=window_hours)

    span_stmt = select(AIObsTraceSpan).where(AIObsTraceSpan.created_at >= since)
    if effective_tid is not None:
        span_stmt = span_stmt.where(AIObsTraceSpan.tenant_id == effective_tid)
    spans = list((await session.execute(span_stmt)).scalars().all())

    total_requests = len(spans)
    error_requests = sum(1 for s in spans if s.status != "OK")
    error_rate_pct = round((error_requests / total_requests) * 100.0, 2) if total_requests else 0.0
    latencies = [s.latency_ms for s in spans]

    cost_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.000000"))
    module_stats: dict[str, dict[str, Any]] = {}
    hallucination_samples: list[float] = []
    total_input_tokens = 0
    total_output_tokens = 0
    total_cached_tokens = 0
    total_tokens = 0
    unique_traces: set[str] = set()
    unique_tenants: set[str] = set()

    for s in spans:
        unique_traces.add(s.trace_id)
        unique_tenants.add(str(s.tenant_id))
        total_input_tokens += s.input_tokens
        total_output_tokens += s.output_tokens
        total_cached_tokens += s.cached_tokens
        total_tokens += s.total_tokens
        cost_by_currency[s.currency] = q6(cost_by_currency[s.currency] + q6(s.cost_decimal))
        if s.hallucination_score is not None:
            hallucination_samples.append(float(s.hallucination_score))

        mod = module_stats.setdefault(
            s.source_module,
            {
                "source_module": s.source_module,
                "request_count": 0,
                "error_count": 0,
                "latencies": [],
                "total_tokens": 0,
                "cost_by_currency": defaultdict(lambda: Decimal("0.000000")),
            },
        )
        mod["request_count"] += 1
        if s.status != "OK":
            mod["error_count"] += 1
        mod["latencies"].append(s.latency_ms)
        mod["total_tokens"] += s.total_tokens
        mod["cost_by_currency"][s.currency] = q6(mod["cost_by_currency"][s.currency] + q6(s.cost_decimal))

    by_module: list[dict[str, Any]] = []
    for mod_name in sorted(module_stats.keys()):
        m = module_stats[mod_name]
        req_cnt = m["request_count"]
        by_module.append(
            {
                "source_module": mod_name,
                "request_count": req_cnt,
                "error_count": m["error_count"],
                "error_rate_pct": round((m["error_count"] / req_cnt) * 100.0, 2) if req_cnt else 0.0,
                "p50_latency_ms": compute_percentile(m["latencies"], 50),
                "p95_latency_ms": compute_percentile(m["latencies"], 95),
                "p99_latency_ms": compute_percentile(m["latencies"], 99),
                "total_tokens": m["total_tokens"],
                "cost_by_currency": {c: str(q6(v)) for c, v in sorted(m["cost_by_currency"].items())},
            }
        )

    alert_stmt = select(AIObsAlertEvent).where(AIObsAlertEvent.created_at >= since)
    if effective_tid is not None:
        alert_stmt = alert_stmt.where(AIObsAlertEvent.tenant_id == effective_tid)
    alerts = list((await session.execute(alert_stmt)).scalars().all())

    eval_stmt = select(AIObsEvalRun).where(AIObsEvalRun.created_at >= since).order_by(desc(AIObsEvalRun.created_at))
    if effective_tid is not None:
        eval_stmt = eval_stmt.where(AIObsEvalRun.tenant_id == effective_tid)
    eval_runs = list((await session.execute(eval_stmt)).scalars().all())

    avg_eval_accuracy = (
        round(sum(r.accuracy_score for r in eval_runs) / len(eval_runs), 4) if eval_runs else None
    )
    avg_hallucination = (
        round(sum(hallucination_samples) / len(hallucination_samples), 4)
        if hallucination_samples
        else (round(sum(r.hallucination_rate for r in eval_runs) / len(eval_runs), 4) if eval_runs else 0.0)
    )

    return {
        "scope": "HQ_CROSS_TENANT_READONLY" if identity.is_hq_supervisory and effective_tid is None else "TENANT_SCOPED",
        "tenant_id": str(effective_tid) if effective_tid else None,
        "observed_tenant_count": len(unique_tenants),
        "window_hours": window_hours,
        "total_requests": total_requests,
        "unique_traces": len(unique_traces),
        "error_requests": error_requests,
        "error_rate_pct": error_rate_pct,
        "latency_ms": {
            "p50": compute_percentile(latencies, 50),
            "p95": compute_percentile(latencies, 95),
            "p99": compute_percentile(latencies, 99),
            "avg": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        },
        "tokens": {
            "input": total_input_tokens,
            "output": total_output_tokens,
            "cached": total_cached_tokens,
            "total": total_tokens,
        },
        "cost_by_currency": {c: str(q6(v)) for c, v in sorted(cost_by_currency.items())},
        "by_module": by_module,
        "alerts_triggered_count": len(alerts),
        "critical_alerts_count": sum(1 for a in alerts if a.severity == "CRITICAL"),
        "eval_runs_count": len(eval_runs),
        "avg_eval_accuracy": avg_eval_accuracy,
        "avg_hallucination_rate": avg_hallucination,
    }


async def list_traces(
    session: AsyncSession,
    identity: ObsIdentity,
    *,
    trace_id: str | None = None,
    source_module: str | None = None,
    status: str | None = None,
    model_code: str | None = None,
    min_latency_ms: int | None = None,
    target_tenant_id: UUID | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    stmt = select(AIObsTraceSpan).order_by(desc(AIObsTraceSpan.created_at)).limit(min(max(limit * 5, 50), 1000))
    if effective_tid is not None:
        stmt = stmt.where(AIObsTraceSpan.tenant_id == effective_tid)
    if trace_id:
        stmt = stmt.where(AIObsTraceSpan.trace_id == trace_id.strip())
    if source_module:
        stmt = stmt.where(AIObsTraceSpan.source_module == source_module.strip())
    if status:
        stmt = stmt.where(AIObsTraceSpan.status == status.strip())
    if model_code:
        stmt = stmt.where(AIObsTraceSpan.model_code == model_code.strip())
    if min_latency_ms is not None:
        stmt = stmt.where(AIObsTraceSpan.latency_ms >= int(min_latency_ms))

    spans = list((await session.execute(stmt)).scalars().all())
    grouped: dict[str, list[AIObsTraceSpan]] = defaultdict(list)
    for sp in spans:
        grouped[sp.trace_id].append(sp)

    items: list[dict[str, Any]] = []
    for tid_key, group in grouped.items():
        costs: dict[str, Decimal] = defaultdict(lambda: Decimal("0.000000"))
        for g in group:
            costs[g.currency] = q6(costs[g.currency] + q6(g.cost_decimal))
        modules = sorted({g.source_module for g in group})
        has_err = any(g.status != "OK" for g in group)
        items.append(
            {
                "trace_id": tid_key,
                "tenant_id": str(group[0].tenant_id),
                "span_count": len(group),
                "modules": modules,
                "status": "ERROR" if has_err else "OK",
                "total_latency_ms": sum(g.latency_ms for g in group),
                "total_tokens": sum(g.total_tokens for g in group),
                "cost_by_currency": {c: str(q6(v)) for c, v in sorted(costs.items())},
                "latest_at": max(g.created_at for g in group).isoformat(),
            }
        )
    items.sort(key=lambda x: x["latest_at"], reverse=True)
    return {"total": len(items), "items": items[: max(1, min(limit, 200))]}


async def _probe_cross_module_eaop_ai_refs(
    session: AsyncSession,
    trace_id: str,
) -> dict[str, int]:
    """Read-only correlation probe against co-located M3/M4/M5/M6 tables in `eaop_ai` (PG16 only)."""
    bind = session.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return {}

    candidates = (
        ("model_gateway", "ai_model_call_logs"),
        ("agent_engine", "agent_runs"),
        ("orchestration", "orch_runs"),
        ("rag_engine", "ai_rag_query_audits"),
        ("memory", "ai_memory_audits"),
        ("tool_registry", "ai_tool_invoke_audits"),
    )
    refs: dict[str, int] = {}
    for mod, tbl in candidates:
        exists = (await session.execute(text("SELECT to_regclass(:tbl)"), {"tbl": f"public.{tbl}"})).scalar_one()
        if exists is None:
            continue
        cnt = (
            await session.execute(
                text(f"SELECT COUNT(*) FROM {tbl} WHERE trace_id = :trace_id"),
                {"trace_id": trace_id},
            )
        ).scalar_one()
        if int(cnt) > 0:
            refs[mod] = int(cnt)
    return refs


async def get_trace_detail(
    session: AsyncSession,
    identity: ObsIdentity,
    trace_id: str,
    *,
    target_tenant_id: UUID | None = None,
) -> dict[str, Any]:
    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    stmt = select(AIObsTraceSpan).where(AIObsTraceSpan.trace_id == trace_id.strip()).order_by(AIObsTraceSpan.started_at)
    if effective_tid is not None:
        stmt = stmt.where(AIObsTraceSpan.tenant_id == effective_tid)
    spans = list((await session.execute(stmt)).scalars().all())
    if not spans:
        raise NotFoundError(f"Trace '{trace_id}' not found in authorized scope")

    cost_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.000000"))
    for s in spans:
        cost_by_currency[s.currency] = q6(cost_by_currency[s.currency] + q6(s.cost_decimal))

    cross_module_refs = await _probe_cross_module_eaop_ai_refs(session, trace_id.strip())
    return {
        "trace_id": trace_id.strip(),
        "tenant_id": str(spans[0].tenant_id),
        "span_count": len(spans),
        "modules": sorted({s.source_module for s in spans}),
        "total_latency_ms": sum(s.latency_ms for s in spans),
        "total_tokens": sum(s.total_tokens for s in spans),
        "cost_by_currency": {c: str(q6(v)) for c, v in sorted(cost_by_currency.items())},
        "cross_module_eaop_ai_refs": cross_module_refs,
        "spans": [_serialize_span(s) for s in spans],
    }


async def get_cost_ledger(
    session: AsyncSession,
    identity: ObsIdentity,
    *,
    currency: str | None = None,
    source_module: str | None = None,
    model_code: str | None = None,
    application_id: str | None = None,
    days: int = 30,
    target_tenant_id: UUID | None = None,
) -> dict[str, Any]:
    if days < 1 or days > 365:
        raise ValidationError("days must be between 1 and 365")

    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    since_date = (utcnow() - timedelta(days=days)).date()
    stmt = select(AIObsCostLedger).where(AIObsCostLedger.billing_date >= since_date)
    if effective_tid is not None:
        stmt = stmt.where(AIObsCostLedger.tenant_id == effective_tid)
    if currency:
        stmt = stmt.where(AIObsCostLedger.currency == currency.strip().upper())
    if source_module:
        stmt = stmt.where(AIObsCostLedger.source_module == source_module.strip())
    if model_code:
        stmt = stmt.where(AIObsCostLedger.model_code == model_code.strip())
    if application_id:
        stmt = stmt.where(AIObsCostLedger.application_id == application_id.strip())

    rows = list((await session.execute(stmt)).scalars().all())

    totals_by_currency: dict[str, dict[str, Any]] = {}
    breakdown_map: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    for r in rows:
        curr = r.currency
        c_entry = totals_by_currency.setdefault(
            curr,
            {
                "currency": curr,
                "record_count": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_tokens": 0,
                "total_tokens": 0,
                "input_cost": Decimal("0.000000"),
                "output_cost": Decimal("0.000000"),
                "total_cost": Decimal("0.000000"),
            },
        )
        c_entry["record_count"] += 1
        c_entry["input_tokens"] += r.input_tokens
        c_entry["output_tokens"] += r.output_tokens
        c_entry["cached_tokens"] += r.cached_tokens
        c_entry["total_tokens"] += r.total_tokens
        c_entry["input_cost"] = q6(c_entry["input_cost"] + q6(r.input_cost))
        c_entry["output_cost"] = q6(c_entry["output_cost"] + q6(r.output_cost))
        c_entry["total_cost"] = q6(c_entry["total_cost"] + q6(r.total_cost))

        b_key = (r.billing_date.isoformat(), curr, r.source_module, r.model_code)
        b_entry = breakdown_map.setdefault(
            b_key,
            {
                "billing_date": r.billing_date.isoformat(),
                "currency": curr,
                "source_module": r.source_module,
                "model_code": r.model_code,
                "record_count": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "total_cost": Decimal("0.000000"),
            },
        )
        b_entry["record_count"] += 1
        b_entry["input_tokens"] += r.input_tokens
        b_entry["output_tokens"] += r.output_tokens
        b_entry["total_tokens"] += r.total_tokens
        b_entry["total_cost"] = q6(b_entry["total_cost"] + q6(r.total_cost))

    currency_summary = [
        {
            **v,
            "input_cost": str(q6(v["input_cost"])),
            "output_cost": str(q6(v["output_cost"])),
            "total_cost": str(q6(v["total_cost"])),
        }
        for _, v in sorted(totals_by_currency.items())
    ]
    breakdown = [
        {**v, "total_cost": str(q6(v["total_cost"]))}
        for _, v in sorted(breakdown_map.items(), reverse=True)
    ]

    return {
        "days": days,
        "rounding_mode": "ROUND_HALF_EVEN",
        "precision": "Decimal(18,6)",
        "totals_by_currency": currency_summary,
        "breakdown": breakdown,
    }


def render_cost_ledger_csv(ledger_data: dict[str, Any]) -> str:
    """Export redacted multi-currency cost ledger breakdown as CSV (zero raw prompts/tokens)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "billing_date",
            "currency",
            "source_module",
            "model_code",
            "record_count",
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "total_cost",
        ]
    )
    for row in ledger_data.get("breakdown", []):
        writer.writerow(
            [
                row["billing_date"],
                row["currency"],
                row["source_module"],
                sanitize_obs_text(row["model_code"], max_len=96),
                row["record_count"],
                row["input_tokens"],
                row["output_tokens"],
                row["total_tokens"],
                row["total_cost"],
            ]
        )
    return buf.getvalue()
