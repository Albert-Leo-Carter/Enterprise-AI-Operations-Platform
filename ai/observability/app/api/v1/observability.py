"""FastAPI v1 routes for EAOP Phase 3 M7 Unified AI Observability Engine."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import ObsIdentity, require_permission
from app.schemas.observability import (
    AlertRuleCreateRequest,
    AlertRuleUpdateRequest,
    EvalDatasetCreateRequest,
    EvalRunCreateRequest,
    TraceSpanIngestRequest,
)
from app.services import alert_service, eval_service, observability_service

router = APIRouter(prefix="/api/v1/ai/observability", tags=["AI Observability (M7)"])


def _envelope(request: Request, data: Any) -> dict[str, Any]:
    return {
        "code": "OK",
        "message": "success",
        "data": data,
        "trace_id": getattr(request.state, "trace_id", ""),
    }


@router.get("/overview")
async def get_observability_overview(
    request: Request,
    window_hours: int = Query(default=24, ge=1, le=2160),
    target_tenant_id: UUID | None = Query(default=None),
    identity: ObsIdentity = Depends(require_permission("ai:obs:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await observability_service.get_overview(
        session,
        identity,
        window_hours=window_hours,
        target_tenant_id=target_tenant_id,
    )
    return _envelope(request, data)


@router.get("/cost-ledger")
async def get_cost_ledger(
    request: Request,
    currency: str | None = Query(default=None),
    source_module: str | None = Query(default=None),
    model_code: str | None = Query(default=None),
    application_id: str | None = Query(default=None),
    days: int = Query(default=30, ge=1, le=365),
    export_format: str = Query(default="json", pattern=r"^(json|csv)$"),
    target_tenant_id: UUID | None = Query(default=None),
    identity: ObsIdentity = Depends(require_permission("ai:obs:cost:read")),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    data = await observability_service.get_cost_ledger(
        session,
        identity,
        currency=currency,
        source_module=source_module,
        model_code=model_code,
        application_id=application_id,
        days=days,
        target_tenant_id=target_tenant_id,
    )
    if export_format == "csv":
        csv_body = observability_service.render_cost_ledger_csv(data)
        return PlainTextResponse(
            content=csv_body,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="eaop-ai-cost-ledger.csv"'},
        )
    return _envelope(request, data)


@router.post("/traces/ingest", status_code=201)
async def ingest_trace_span(
    request: Request,
    body: TraceSpanIngestRequest,
    identity: ObsIdentity = Depends(require_permission("ai:obs:trace:ingest")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await observability_service.ingest_trace_span(session, identity, body)
    return _envelope(request, data)


@router.get("/traces")
async def list_traces(
    request: Request,
    trace_id: str | None = Query(default=None),
    source_module: str | None = Query(default=None),
    status: str | None = Query(default=None),
    model_code: str | None = Query(default=None),
    min_latency_ms: int | None = Query(default=None, ge=0),
    target_tenant_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    identity: ObsIdentity = Depends(require_permission("ai:obs:trace:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await observability_service.list_traces(
        session,
        identity,
        trace_id=trace_id,
        source_module=source_module,
        status=status,
        model_code=model_code,
        min_latency_ms=min_latency_ms,
        target_tenant_id=target_tenant_id,
        limit=limit,
    )
    return _envelope(request, data)


@router.get("/traces/{trace_id}")
async def get_trace_detail(
    request: Request,
    trace_id: str,
    target_tenant_id: UUID | None = Query(default=None),
    identity: ObsIdentity = Depends(require_permission("ai:obs:trace:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await observability_service.get_trace_detail(
        session,
        identity,
        trace_id,
        target_tenant_id=target_tenant_id,
    )
    return _envelope(request, data)


@router.post("/alerts/rules", status_code=201)
async def create_alert_rule(
    request: Request,
    body: AlertRuleCreateRequest,
    identity: ObsIdentity = Depends(require_permission("ai:obs:alert:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await alert_service.create_alert_rule(session, identity, body)
    return _envelope(request, data)


@router.get("/alerts/rules")
async def list_alert_rules(
    request: Request,
    target_tenant_id: UUID | None = Query(default=None),
    identity: ObsIdentity = Depends(require_permission("ai:obs:alert:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await alert_service.list_alert_rules(session, identity, target_tenant_id=target_tenant_id)
    return _envelope(request, data)


@router.patch("/alerts/rules/{rule_id}")
async def update_alert_rule(
    request: Request,
    rule_id: UUID,
    body: AlertRuleUpdateRequest,
    identity: ObsIdentity = Depends(require_permission("ai:obs:alert:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await alert_service.update_alert_rule(session, identity, rule_id, body)
    return _envelope(request, data)


@router.post("/alerts/evaluate")
async def evaluate_alerts(
    request: Request,
    identity: ObsIdentity = Depends(require_permission("ai:obs:alert:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await alert_service.evaluate_alerts(session, identity)
    return _envelope(request, data)


@router.get("/alerts")
async def list_alert_events(
    request: Request,
    severity: str | None = Query(default=None),
    metric_type: str | None = Query(default=None),
    target_tenant_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    identity: ObsIdentity = Depends(require_permission("ai:obs:alert:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await alert_service.list_alert_events(
        session,
        identity,
        severity=severity,
        metric_type=metric_type,
        target_tenant_id=target_tenant_id,
        limit=limit,
    )
    return _envelope(request, data)


@router.post("/evaluations/datasets", status_code=201)
async def create_eval_dataset(
    request: Request,
    body: EvalDatasetCreateRequest,
    identity: ObsIdentity = Depends(require_permission("ai:obs:eval:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await eval_service.create_eval_dataset(session, identity, body)
    return _envelope(request, data)


@router.get("/evaluations/datasets")
async def list_eval_datasets(
    request: Request,
    target_tenant_id: UUID | None = Query(default=None),
    identity: ObsIdentity = Depends(require_permission("ai:obs:eval:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await eval_service.list_eval_datasets(session, identity, target_tenant_id=target_tenant_id)
    return _envelope(request, data)


@router.post("/evaluations", status_code=201)
async def create_eval_run(
    request: Request,
    body: EvalRunCreateRequest,
    identity: ObsIdentity = Depends(require_permission("ai:obs:eval:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await eval_service.run_evaluation(session, identity, body)
    return _envelope(request, data)


@router.get("/evaluations")
async def list_eval_runs(
    request: Request,
    target_tenant_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    identity: ObsIdentity = Depends(require_permission("ai:obs:eval:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await eval_service.list_eval_runs(session, identity, target_tenant_id=target_tenant_id, limit=limit)
    return _envelope(request, data)


@router.get("/evaluations/{run_id}")
async def get_eval_run_detail(
    request: Request,
    run_id: UUID,
    target_tenant_id: UUID | None = Query(default=None),
    identity: ObsIdentity = Depends(require_permission("ai:obs:eval:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await eval_service.get_eval_run_detail(
        session,
        identity,
        run_id,
        target_tenant_id=target_tenant_id,
    )
    return _envelope(request, data)
