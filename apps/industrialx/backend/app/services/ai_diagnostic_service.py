"""Domain 4: AI Industrial Fault Root-Cause Diagnostics (Short-Txn Commit + PII Redaction + SSRF + Deterministic Fallback).

Safety & Transaction Discipline:
1. Phase 1: Short read transaction gathers equipment, telemetry, alert, and work-order context and executes `commit()`.
2. Phase 2: Mandatory `eaop_platform_core.redaction` PII/secret scrubbing + SSRF validation before M3 Model Gateway call.
   Uses `httpx.AsyncClient(trust_env=False, follow_redirects=False)`.
   If M3 is unconfigured, unreachable, or returns non-200 -> seamless `DETERMINISTIC_FALLBACK`.
3. Phase 3: Short write transaction persists `indx_ai_diagnostics` and append-only `indx_work_order_audit_events`.
"""

from __future__ import annotations

from decimal import Decimal
import json
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import BadRequestError, INDXErrorCode
from app.core.iam_auth import INDXIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.models.indx_models import (
    AIDiagnostic,
    AnomalyAlert,
    EquipmentAsset,
    MaintenanceWorkOrder,
    TelemetryRecord,
)
from app.schemas.ai_diagnostics import AIDiagnosticCreateRequest
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import INDX_AI_DIAGNOSTICS_TOTAL

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict, redact_sensitive_text  # noqa: E402
from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402

_model_gateway_transport_override: httpx.AsyncBaseTransport | None = None


def set_model_gateway_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _model_gateway_transport_override
    _model_gateway_transport_override = transport


def serialize_ai_diagnostic(d: AIDiagnostic) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "tenant_id": str(d.tenant_id),
        "target_type": d.target_type,
        "target_id": d.target_id,
        "diagnostic_type": d.diagnostic_type,
        "severity": d.severity,
        "confidence_score": f"{Decimal(str(d.confidence_score)):.2f}",
        "root_cause_category": d.root_cause_category,
        "source_mode": d.source_mode,
        "model_used": d.model_used,
        "redacted_prompt_summary": d.redacted_prompt_summary,
        "diagnostic_summary": d.diagnostic_summary,
        "root_cause_report": d.root_cause_report_json,
        "recommendations": d.recommendations_json,
        "telemetry_snapshot": d.telemetry_snapshot_json,
        "created_by": str(d.created_by),
        "trace_id": d.trace_id,
        "created_at": d.created_at.isoformat(),
    }


def _deterministic_indx_engine(
    payload: AIDiagnosticCreateRequest,
    redacted_context: dict[str, Any],
) -> tuple[Decimal, str, str, str, dict[str, Any], list[str]]:
    """Offline deterministic industrial fault root-cause diagnostic engine."""
    confidence = Decimal("72.00")
    severity = "LOW"
    root_cause_category = "NOMINAL_OPERATION"
    findings: list[str] = []
    recs: list[str] = []

    recent_anomalies = redacted_context.get("recent_anomaly_metrics") or []
    metric_types = {str(m.get("metric_type") or "").upper() for m in recent_anomalies}

    if "VIBRATION" in metric_types and "TEMPERATURE" in metric_types:
        root_cause_category = "BEARING_WEAR_AND_OVERHEATING"
        severity = "CRITICAL"
        confidence = Decimal("92.50")
        findings.append("Concurrent VIBRATION and TEMPERATURE anomalies indicate severe bearing wear or misalignment")
        recs.append("Schedule immediate line-stoppage bearing inspection and lubrication flush")
    elif "VIBRATION" in metric_types:
        root_cause_category = "MECHANICAL_IMBALANCE"
        severity = "HIGH"
        confidence = Decimal("85.00")
        findings.append("Elevated VIBRATION telemetry detected across sensor baseline")
        recs.append("Perform spindle alignment check and tighten mounting fasteners")
    elif "TEMPERATURE" in metric_types:
        root_cause_category = "THERMAL_OVERLOAD"
        severity = "HIGH"
        confidence = Decimal("84.00")
        findings.append("Sustained TEMPERATURE excursion detected above safe thermal envelope")
        recs.append("Inspect coolant circulation pump, heat exchanger, and thermal sensors")
    elif "CURRENT" in metric_types:
        root_cause_category = "ELECTRICAL_OVERLOAD"
        severity = "HIGH"
        confidence = Decimal("83.00")
        findings.append("Abnormal CURRENT draw indicates motor winding stress or mechanical binding")
        recs.append("Check drive inverter harmonics, motor insulation resistance, and load torque")
    elif "OEE" in metric_types:
        root_cause_category = "OEE_EFFICIENCY_LOSS"
        severity = "MEDIUM"
        confidence = Decimal("78.00")
        findings.append("OEE drop below target threshold indicates micro-stoppages or cycle-time drift")
        recs.append("Review changeover cycle times and feeder sensor calibration")

    health_str = redacted_context.get("equipment_health_score")
    if health_str is not None:
        h_val = Decimal(str(health_str))
        if h_val < Decimal("50.00"):
            severity = "CRITICAL"
            confidence = max(confidence, Decimal("90.00"))
            findings.append(f"Equipment health score critically degraded ({h_val:.2f}/100)")
            recs.append("Escalate to Group Approval Center for emergency preventive line stoppage")
        elif h_val < Decimal("75.00") and severity == "LOW":
            severity = "MEDIUM"
            findings.append(f"Equipment health score moderately degraded ({h_val:.2f}/100)")

    open_alerts = int(redacted_context.get("open_alerts_count", 0))
    if open_alerts > 0:
        findings.append(f"{open_alerts} unresolved anomaly alerts active for equipment/tenant")
        if severity == "LOW":
            severity = "MEDIUM"

    if not findings:
        findings.append(f"No critical industrial anomalies detected during {payload.diagnostic_type}")
    if not recs:
        recs.append("Continue standard predictive sensor polling and scheduled preventive maintenance")

    summary = (
        f"[Deterministic IndX Diagnostics | {severity} | {root_cause_category} | conf={confidence:.2f}%] "
        + "; ".join(findings)
    )
    report = {
        "diagnostic_type": payload.diagnostic_type,
        "root_cause_category": root_cause_category,
        "findings": findings,
        "signals_analyzed": sorted(metric_types) if metric_types else ["BASELINE_HEALTH"],
    }
    return confidence, severity, root_cause_category, summary, report, recs


async def _call_model_gateway(
    identity: INDXIdentity,
    redacted_prompt: str,
) -> tuple[str, str] | None:
    """Invoke M3 Model Gateway (`POST /api/v1/ai/chat/completions`) with strict SSRF & httpx safety."""
    settings = get_settings()
    base_url = (settings.MODEL_GATEWAY_BASE_URL or "").strip()
    if not base_url:
        return None
    try:
        clean_url, _ = validate_endpoint_url(
            base_url,
            allowed_hosts=settings.parsed_model_gateway_allowed_hosts(),
            resolve_dns=settings.OUTBOUND_SSRF_RESOLVE_DNS,
        )
    except SSRFBlockedError as exc:
        raise BadRequestError(
            f"Model Gateway URL blocked by SSRF policy: {exc}",
            code=INDXErrorCode.SSRF_BLOCKED,
        ) from exc

    headers = {
        "X-Trace-Id": identity.trace_id,
        "X-EAOP-App-Id": "eaop_industrialx",
    }
    if identity.bearer_token:
        headers["Authorization"] = f"Bearer {identity.bearer_token}"

    req_body = {
        "model": settings.MODEL_GATEWAY_DEFAULT_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an enterprise industrial reliability and predictive maintenance engineer. "
                    "Provide concise root-cause fault diagnosis and actionable maintenance recommendations."
                ),
            },
            {"role": "user", "content": redacted_prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 400,
    }

    client_kwargs: dict[str, Any] = {
        "timeout": settings.MODEL_GATEWAY_TIMEOUT_SECONDS,
        "trust_env": False,
        "follow_redirects": False,
    }
    if _model_gateway_transport_override is not None:
        client_kwargs["transport"] = _model_gateway_transport_override
        client_kwargs["base_url"] = clean_url
        url = "/api/v1/ai/chat/completions"
    else:
        url = f"{clean_url}/api/v1/ai/chat/completions"

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.post(url, json=req_body, headers=headers)
        if resp.status_code != 200:
            return None
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return None
        content = str((choices[0].get("message") or {}).get("content") or "").strip()
        model_used = str(data.get("model") or settings.MODEL_GATEWAY_DEFAULT_MODEL)
        if not content:
            return None
        return content, model_used
    except Exception:
        return None


async def create_ai_diagnostic(
    session: AsyncSession,
    identity: INDXIdentity,
    payload: AIDiagnosticCreateRequest,
) -> dict[str, Any]:
    """Run AI industrial fault diagnosis with short-txn commit + mandatory PII/secret redaction."""
    # Phase 1: Short read transaction
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    raw_context: dict[str, Any] = {
        "target_type": payload.target_type,
        "target_id": payload.target_id,
        "diagnostic_type": payload.diagnostic_type,
        "context_notes": payload.context_notes,
        "extra_signals": payload.extra_signals,
    }
    equipment_uuid: UUID | None = None

    if payload.target_type == "EQUIPMENT":
        try:
            equipment_uuid = UUID(payload.target_id)
        except ValueError:
            equipment_uuid = None
    elif payload.target_type == "ALERT":
        try:
            alert_uuid = UUID(payload.target_id)
            alert = (
                await session.execute(
                    select(AnomalyAlert).where(
                        AnomalyAlert.tenant_id == identity.tenant_id,
                        AnomalyAlert.id == alert_uuid,
                    )
                )
            ).scalar_one_or_none()
            if alert is not None:
                equipment_uuid = alert.equipment_id
                raw_context["alert_summary"] = alert.summary
                raw_context["alert_severity"] = alert.severity
                raw_context["alert_metric_type"] = alert.metric_type
        except ValueError:
            pass
    elif payload.target_type == "WORK_ORDER":
        try:
            wo_uuid = UUID(payload.target_id)
            wo = (
                await session.execute(
                    select(MaintenanceWorkOrder).where(
                        MaintenanceWorkOrder.tenant_id == identity.tenant_id,
                        MaintenanceWorkOrder.id == wo_uuid,
                    )
                )
            ).scalar_one_or_none()
            if wo is not None:
                equipment_uuid = wo.equipment_id
                raw_context["work_order_number"] = wo.work_order_number
                raw_context["work_order_status"] = wo.status
                raw_context["work_order_priority"] = wo.priority
        except ValueError:
            pass

    if equipment_uuid is not None:
        eq = (
            await session.execute(
                select(EquipmentAsset).where(
                    EquipmentAsset.tenant_id == identity.tenant_id,
                    EquipmentAsset.id == equipment_uuid,
                )
            )
        ).scalar_one_or_none()
        if eq is not None:
            raw_context.update(
                {
                    "equipment_code": eq.equipment_code,
                    "equipment_name": eq.equipment_name,
                    "asset_type": eq.asset_type,
                    "equipment_status": eq.status,
                    "equipment_health_score": str(eq.health_score),
                    "operator_email": eq.operator_email,
                    "operator_phone": eq.operator_phone,
                    "plc_credentials_ref": eq.plc_credentials_ref,
                }
            )
        recent_anoms = (
            await session.execute(
                select(TelemetryRecord)
                .where(
                    TelemetryRecord.tenant_id == identity.tenant_id,
                    TelemetryRecord.equipment_id == equipment_uuid,
                    TelemetryRecord.anomaly_detected.is_(True),
                )
                .order_by(TelemetryRecord.recorded_at.desc())
                .limit(10)
            )
        ).scalars().all()
        raw_context["recent_anomaly_metrics"] = [
            {
                "metric_type": r.metric_type,
                "metric_value": str(r.metric_value),
                "drift_pct": str(r.drift_pct) if r.drift_pct is not None else None,
                "evaluation_status": r.evaluation_status,
            }
            for r in recent_anoms
        ]

    open_alerts_stmt = select(AnomalyAlert).where(
        AnomalyAlert.tenant_id == identity.tenant_id,
        AnomalyAlert.status == "OPEN",
    )
    if equipment_uuid is not None:
        open_alerts_stmt = open_alerts_stmt.where(AnomalyAlert.equipment_id == equipment_uuid)
    open_alerts = (await session.execute(open_alerts_stmt)).scalars().all()
    raw_context["open_alerts_count"] = len(open_alerts)

    # Mandatory short-transaction commit BEFORE outbound HTTP I/O
    await session.commit()

    # Phase 2: Mandatory PII/secret redaction via `eaop_platform_core.redaction` BEFORE any AI egress
    redacted_context = mask_pii_dict(raw_context)
    redacted_prompt = redact_sensitive_text(
        f"Perform industrial fault root-cause diagnostic ({payload.diagnostic_type}) for "
        f"{payload.target_type}={payload.target_id}. "
        f"Redacted context: {json.dumps(redacted_context, ensure_ascii=False, sort_keys=True)}"
    )

    confidence, det_severity, root_cause_cat, det_summary, report, det_recs = _deterministic_indx_engine(
        payload, redacted_context
    )

    source_mode = "DETERMINISTIC_FALLBACK"
    model_used = "deterministic-indx-rules-v1"
    diagnostic_summary = det_summary

    if payload.use_model_gateway:
        gw_result = await _call_model_gateway(identity, redacted_prompt)
        if gw_result is not None:
            gw_content, gw_model = gw_result
            source_mode = "MODEL_GATEWAY"
            model_used = gw_model
            diagnostic_summary = redact_sensitive_text(gw_content)

    # Phase 3: Short write transaction
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    diag = AIDiagnostic(
        tenant_id=identity.tenant_id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        diagnostic_type=payload.diagnostic_type,
        severity=det_severity,
        confidence_score=confidence,
        root_cause_category=root_cause_cat,
        source_mode=source_mode,
        model_used=model_used,
        redacted_prompt_summary=redacted_prompt[:2000],
        diagnostic_summary=diagnostic_summary,
        root_cause_report_json=report,
        recommendations_json=det_recs,
        telemetry_snapshot_json=redacted_context,
        created_by=identity.user_id,
        trace_id=identity.trace_id,
        created_at=utcnow(),
    )
    session.add(diag)
    record_audit_event(
        session,
        identity,
        event_type="AI_DIAGNOSTIC_CREATED",
        resource_type="ai_diagnostic",
        resource_id=f"{payload.target_type}:{payload.target_id}",
        decision=root_cause_cat,
        details={
            "diagnostic_type": payload.diagnostic_type,
            "source_mode": source_mode,
            "severity": det_severity,
            "confidence_score": str(confidence),
        },
    )
    INDX_AI_DIAGNOSTICS_TOTAL.labels(source_mode=source_mode, severity=det_severity).inc()
    await session.commit()
    await session.refresh(diag)
    return serialize_ai_diagnostic(diag)


async def list_ai_diagnostics(
    session: AsyncSession,
    identity: INDXIdentity,
    *,
    target_type: str | None = None,
    severity: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AIDiagnostic)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AIDiagnostic.tenant_id == identity.tenant_id)
    if target_type:
        stmt = stmt.where(AIDiagnostic.target_type == target_type.strip().upper())
    if severity:
        stmt = stmt.where(AIDiagnostic.severity == severity.strip().upper())
    rows = (
        await session.execute(stmt.order_by(AIDiagnostic.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_ai_diagnostic(r) for r in rows]
