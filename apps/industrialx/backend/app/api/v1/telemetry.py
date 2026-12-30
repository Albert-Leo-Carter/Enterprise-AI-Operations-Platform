"""API routes for Domain 2: Industrial Telemetry (`/api/v1/indx/telemetry`) & Anomaly Alerts (`/api/v1/indx/alerts`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import INDXIdentity, require_permission
from app.schemas.telemetry import AlertActionRequest, TelemetryIngestRequest, TelemetryRuleCreateRequest
from app.services.telemetry_service import (
    acknowledge_alert,
    create_telemetry_rule,
    ingest_telemetry,
    list_alerts,
    list_telemetry_records,
    list_telemetry_rules,
    resolve_alert,
)

router = APIRouter(prefix="/api/v1/indx", tags=["IndustrialX Telemetry & Alerts"])


@router.post("/telemetry/rules", status_code=201)
async def api_create_telemetry_rule(
    payload: TelemetryRuleCreateRequest,
    identity: INDXIdentity = Depends(require_permission("indx:telemetry:rule_manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await create_telemetry_rule(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("/telemetry/rules")
async def api_list_telemetry_rules(
    metric_type: str | None = Query(default=None),
    active_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
    identity: INDXIdentity = Depends(require_permission("indx:telemetry:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await list_telemetry_rules(
        session, identity, metric_type=metric_type, active_only=active_only, limit=limit
    )
    return {"code": "OK", "data": {"items": items, "count": len(items)}, "trace_id": identity.trace_id}


@router.post("/telemetry/ingest", status_code=201)
async def api_ingest_telemetry(
    payload: TelemetryIngestRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: INDXIdentity = Depends(require_permission("indx:telemetry:ingest")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await ingest_telemetry(session, identity, payload, header_idempotency_key=idempotency_key)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("/telemetry")
async def api_list_telemetry(
    equipment_id: UUID | None = Query(default=None),
    metric_type: str | None = Query(default=None),
    anomaly_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    identity: INDXIdentity = Depends(require_permission("indx:telemetry:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await list_telemetry_records(
        session,
        identity,
        equipment_id=equipment_id,
        metric_type=metric_type,
        anomaly_only=anomaly_only,
        limit=limit,
    )
    return {"code": "OK", "data": {"items": items, "count": len(items)}, "trace_id": identity.trace_id}


@router.get("/alerts")
async def api_list_alerts(
    status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    equipment_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: INDXIdentity = Depends(require_permission("indx:alert:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await list_alerts(
        session, identity, status=status, severity=severity, equipment_id=equipment_id, limit=limit
    )
    return {"code": "OK", "data": {"items": items, "count": len(items)}, "trace_id": identity.trace_id}


@router.post("/alerts/{alert_id}/acknowledge")
async def api_acknowledge_alert(
    alert_id: UUID,
    payload: AlertActionRequest,
    identity: INDXIdentity = Depends(require_permission("indx:alert:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await acknowledge_alert(session, identity, alert_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/alerts/{alert_id}/resolve")
async def api_resolve_alert(
    alert_id: UUID,
    payload: AlertActionRequest,
    identity: INDXIdentity = Depends(require_permission("indx:alert:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await resolve_alert(session, identity, alert_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
