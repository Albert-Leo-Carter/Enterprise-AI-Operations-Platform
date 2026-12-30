"""Domain 2: Industrial Telemetry Ingestion (Idempotency-Key + Append-Only) & Deterministic Anomaly Alerts."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ConflictError, INDXErrorCode, NotFoundError
from app.core.iam_auth import INDXIdentity
from app.core.ids import canonical_sha256, new_uuid, utcnow
from app.core.money import to_decimal6
from app.core.rls import bind_rls_context
from app.models.indx_models import AnomalyAlert, EquipmentAsset, TelemetryRecord, TelemetryRule
from app.schemas.telemetry import AlertActionRequest, TelemetryIngestRequest, TelemetryRuleCreateRequest
from app.services.audit_service import record_audit_event
from app.services.equipment_service import assert_equipment_not_decommissioned
from app.telemetry.metrics import INDX_TELEMETRY_INGESTED_TOTAL


def serialize_telemetry_rule(rule: TelemetryRule) -> dict[str, Any]:
    return {
        "id": str(rule.id),
        "tenant_id": str(rule.tenant_id),
        "rule_code": rule.rule_code,
        "rule_name": rule.rule_name,
        "metric_type": rule.metric_type,
        "equipment_id": str(rule.equipment_id) if rule.equipment_id else None,
        "asset_type": rule.asset_type,
        "comparison_op": rule.comparison_op,
        "warning_threshold": str(rule.warning_threshold) if rule.warning_threshold is not None else None,
        "critical_threshold": str(rule.critical_threshold) if rule.critical_threshold is not None else None,
        "drift_pct_threshold": str(rule.drift_pct_threshold) if rule.drift_pct_threshold is not None else None,
        "severity": rule.severity,
        "is_active": rule.is_active,
        "version": rule.version,
        "created_by": str(rule.created_by),
        "created_at": rule.created_at.isoformat(),
    }


def serialize_telemetry_record(rec: TelemetryRecord, *, idempotent_replay: bool = False) -> dict[str, Any]:
    return {
        "id": str(rec.id),
        "tenant_id": str(rec.tenant_id),
        "equipment_id": str(rec.equipment_id),
        "equipment_code": rec.equipment_code,
        "metric_type": rec.metric_type,
        "metric_value": f"{Decimal(str(rec.metric_value)):.6f}",
        "unit": rec.unit,
        "baseline_value": f"{Decimal(str(rec.baseline_value)):.6f}" if rec.baseline_value is not None else None,
        "drift_pct": f"{Decimal(str(rec.drift_pct)):.4f}" if rec.drift_pct is not None else None,
        "idempotency_key": rec.idempotency_key,
        "payload_sha256": rec.payload_sha256,
        "anomaly_detected": rec.anomaly_detected,
        "evaluation_status": rec.evaluation_status,
        "triggered_rules": rec.triggered_rules_json,
        "idempotent_replay": idempotent_replay,
        "recorded_at": rec.recorded_at.isoformat(),
        "ingested_by": str(rec.ingested_by),
        "trace_id": rec.trace_id,
        "created_at": rec.created_at.isoformat(),
    }


def serialize_anomaly_alert(alert: AnomalyAlert) -> dict[str, Any]:
    return {
        "id": str(alert.id),
        "tenant_id": str(alert.tenant_id),
        "alert_number": alert.alert_number,
        "equipment_id": str(alert.equipment_id),
        "equipment_code": alert.equipment_code,
        "telemetry_record_id": str(alert.telemetry_record_id) if alert.telemetry_record_id else None,
        "rule_id": str(alert.rule_id) if alert.rule_id else None,
        "metric_type": alert.metric_type,
        "severity": alert.severity,
        "status": alert.status,
        "summary": alert.summary,
        "measured_value": f"{Decimal(str(alert.measured_value)):.6f}",
        "threshold_value": f"{Decimal(str(alert.threshold_value)):.6f}" if alert.threshold_value is not None else None,
        "acknowledged_by": str(alert.acknowledged_by) if alert.acknowledged_by else None,
        "acknowledged_at": alert.acknowledged_at.isoformat() if alert.acknowledged_at else None,
        "resolved_by": str(alert.resolved_by) if alert.resolved_by else None,
        "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
        "created_at": alert.created_at.isoformat(),
        "updated_at": alert.updated_at.isoformat(),
    }


def _compare_threshold(value: Decimal, threshold: Decimal, op: str) -> bool:
    if op == "GT":
        return value > threshold
    if op == "GTE":
        return value >= threshold
    if op == "LT":
        return value < threshold
    if op == "LTE":
        return value <= threshold
    return False


async def create_telemetry_rule(
    session: AsyncSession,
    identity: INDXIdentity,
    payload: TelemetryRuleCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    if (
        payload.warning_threshold is None
        and payload.critical_threshold is None
        and payload.drift_pct_threshold is None
    ):
        raise BadRequestError("At least one of warning_threshold, critical_threshold, or drift_pct_threshold is required")

    rule_code = payload.rule_code.strip().upper()
    existing_rules = (
        await session.execute(
            select(TelemetryRule).where(
                TelemetryRule.tenant_id == identity.tenant_id,
                TelemetryRule.rule_code == rule_code,
            )
        )
    ).scalars().all()
    next_ver = max((r.version for r in existing_rules), default=0) + 1
    for prev in existing_rules:
        if prev.is_active:
            prev.is_active = False

    rule = TelemetryRule(
        tenant_id=identity.tenant_id,
        rule_code=rule_code,
        rule_name=payload.rule_name.strip(),
        metric_type=payload.metric_type,
        equipment_id=payload.equipment_id,
        asset_type=payload.asset_type.strip().upper() if payload.asset_type else None,
        comparison_op=payload.comparison_op,
        warning_threshold=to_decimal6(payload.warning_threshold) if payload.warning_threshold is not None else None,
        critical_threshold=to_decimal6(payload.critical_threshold) if payload.critical_threshold is not None else None,
        drift_pct_threshold=(
            Decimal(str(payload.drift_pct_threshold)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
            if payload.drift_pct_threshold is not None
            else None
        ),
        severity=payload.severity,
        is_active=True,
        version=next_ver,
        created_by=identity.user_id,
        created_at=utcnow(),
    )
    session.add(rule)
    record_audit_event(
        session,
        identity,
        event_type="TELEMETRY_RULE_PUBLISHED",
        resource_type="telemetry_rule",
        resource_id=f"{rule_code}:v{next_ver}",
        details={"metric_type": rule.metric_type, "severity": rule.severity},
    )
    await session.commit()
    await session.refresh(rule)
    return serialize_telemetry_rule(rule)


async def list_telemetry_rules(
    session: AsyncSession,
    identity: INDXIdentity,
    *,
    metric_type: str | None = None,
    active_only: bool = True,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(TelemetryRule)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(TelemetryRule.tenant_id == identity.tenant_id)
    if metric_type:
        stmt = stmt.where(TelemetryRule.metric_type == metric_type.strip().upper())
    if active_only:
        stmt = stmt.where(TelemetryRule.is_active.is_(True))
    rows = (
        await session.execute(stmt.order_by(TelemetryRule.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_telemetry_rule(r) for r in rows]


async def ingest_telemetry(
    session: AsyncSession,
    identity: INDXIdentity,
    payload: TelemetryIngestRequest,
    *,
    header_idempotency_key: str | None = None,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    idem_key = (header_idempotency_key or payload.idempotency_key or "").strip()
    if not idem_key:
        raise BadRequestError("Idempotency-Key header or payload idempotency_key is required for telemetry ingestion")
    if len(idem_key) > 128:
        raise BadRequestError("Idempotency-Key must be <= 128 characters")

    val6 = to_decimal6(payload.metric_value)
    base6 = to_decimal6(payload.baseline_value) if payload.baseline_value is not None else None

    canonical_payload = {
        "equipment_id": str(payload.equipment_id),
        "metric_type": payload.metric_type,
        "metric_value": f"{val6:.6f}",
        "unit": payload.unit.strip(),
        "baseline_value": f"{base6:.6f}" if base6 is not None else None,
    }
    payload_hash = canonical_sha256(canonical_payload)

    # 1. Check Idempotency-Key dedup / conflict
    existing = (
        await session.execute(
            select(TelemetryRecord).where(
                TelemetryRecord.tenant_id == identity.tenant_id,
                TelemetryRecord.idempotency_key == idem_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.payload_sha256 != payload_hash:
            raise ConflictError(
                f"Idempotency-Key '{idem_key}' was already used with a different telemetry payload",
                code=INDXErrorCode.IDEMPOTENCY_CONFLICT,
                details={"idempotency_key": idem_key},
            )
        alerts = (
            await session.execute(
                select(AnomalyAlert).where(
                    AnomalyAlert.tenant_id == identity.tenant_id,
                    AnomalyAlert.telemetry_record_id == existing.id,
                )
            )
        ).scalars().all()
        result = serialize_telemetry_record(existing, idempotent_replay=True)
        result["generated_alerts"] = [serialize_anomaly_alert(a) for a in alerts]
        return result

    # 2. Validate equipment exists and is NOT decommissioned
    eq = (
        await session.execute(
            select(EquipmentAsset).where(
                EquipmentAsset.tenant_id == identity.tenant_id,
                EquipmentAsset.id == payload.equipment_id,
            )
        )
    ).scalar_one_or_none()
    if eq is None:
        raise NotFoundError("Equipment asset not found in tenant")
    assert_equipment_not_decommissioned(eq)

    # 3. Compute deterministic drift % relative to baseline_value (or previous reading)
    drift_pct: Decimal | None = None
    ref_baseline = base6
    if ref_baseline is None:
        prev_rec = (
            await session.execute(
                select(TelemetryRecord)
                .where(
                    TelemetryRecord.tenant_id == identity.tenant_id,
                    TelemetryRecord.equipment_id == eq.id,
                    TelemetryRecord.metric_type == payload.metric_type,
                )
                .order_by(TelemetryRecord.recorded_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if prev_rec is not None:
            ref_baseline = Decimal(str(prev_rec.metric_value))

    if ref_baseline is not None and ref_baseline != Decimal("0"):
        raw_drift = (abs(val6 - ref_baseline) / abs(ref_baseline)) * Decimal("100")
        drift_pct = raw_drift.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)

    # 4. Evaluate active deterministic threshold / drift rules
    active_rules = (
        await session.execute(
            select(TelemetryRule).where(
                TelemetryRule.tenant_id == identity.tenant_id,
                TelemetryRule.metric_type == payload.metric_type,
                TelemetryRule.is_active.is_(True),
            )
        )
    ).scalars().all()

    applicable_rules = [
        r
        for r in active_rules
        if (r.equipment_id is None or r.equipment_id == eq.id)
        and (r.asset_type is None or r.asset_type == eq.asset_type)
    ]

    triggered: list[dict[str, Any]] = []
    created_alerts: list[AnomalyAlert] = []
    now = utcnow()
    rec_id = new_uuid()
    worst_status = "NORMAL"

    for rule in applicable_rules:
        breach_reason: str | None = None
        breach_sev = rule.severity
        matched_threshold: Decimal | None = None

        if rule.critical_threshold is not None and _compare_threshold(
            val6, Decimal(str(rule.critical_threshold)), rule.comparison_op
        ):
            breach_reason = (
                f"{payload.metric_type}={val6} breached CRITICAL threshold "
                f"{rule.comparison_op} {rule.critical_threshold}"
            )
            breach_sev = "CRITICAL"
            matched_threshold = Decimal(str(rule.critical_threshold))
            worst_status = "CRITICAL"
        elif rule.warning_threshold is not None and _compare_threshold(
            val6, Decimal(str(rule.warning_threshold)), rule.comparison_op
        ):
            breach_reason = (
                f"{payload.metric_type}={val6} breached WARNING threshold "
                f"{rule.comparison_op} {rule.warning_threshold}"
            )
            matched_threshold = Decimal(str(rule.warning_threshold))
            if worst_status != "CRITICAL":
                worst_status = "WARNING"
        elif (
            rule.drift_pct_threshold is not None
            and drift_pct is not None
            and drift_pct >= Decimal(str(rule.drift_pct_threshold))
        ):
            breach_reason = (
                f"{payload.metric_type} drift {drift_pct}% exceeded drift limit {rule.drift_pct_threshold}%"
            )
            matched_threshold = Decimal(str(rule.drift_pct_threshold))
            if worst_status != "CRITICAL":
                worst_status = "DRIFT_ALERT"

        if breach_reason is not None:
            triggered.append(
                {
                    "rule_id": str(rule.id),
                    "rule_code": rule.rule_code,
                    "severity": breach_sev,
                    "reason": breach_reason,
                }
            )
            alert = AnomalyAlert(
                tenant_id=identity.tenant_id,
                alert_number=f"ALT-{new_uuid().hex[:10].upper()}",
                equipment_id=eq.id,
                equipment_code=eq.equipment_code,
                telemetry_record_id=rec_id,
                rule_id=rule.id,
                metric_type=payload.metric_type,
                severity=breach_sev,
                status="OPEN",
                summary=breach_reason,
                measured_value=val6,
                threshold_value=matched_threshold,
                created_at=now,
                updated_at=now,
            )
            created_alerts.append(alert)

    anomaly_detected = len(triggered) > 0
    rec = TelemetryRecord(
        id=rec_id,
        tenant_id=identity.tenant_id,
        equipment_id=eq.id,
        equipment_code=eq.equipment_code,
        metric_type=payload.metric_type,
        metric_value=val6,
        unit=payload.unit.strip(),
        baseline_value=ref_baseline,
        drift_pct=drift_pct,
        idempotency_key=idem_key,
        payload_sha256=payload_hash,
        anomaly_detected=anomaly_detected,
        evaluation_status=worst_status,
        triggered_rules_json=triggered,
        recorded_at=payload.recorded_at or now,
        ingested_by=identity.user_id,
        trace_id=identity.trace_id,
        created_at=now,
    )
    session.add(rec)
    await session.flush()

    for alert in created_alerts:
        session.add(alert)

    if anomaly_detected:
        penalty = Decimal("15.00") if worst_status == "CRITICAL" else Decimal("5.00")
        new_score = max(Decimal("0.00"), Decimal(str(eq.health_score)) - penalty).quantize(Decimal("0.01"))
        eq.health_score = new_score
        eq.updated_at = now
        eq.updated_by = identity.user_id

    INDX_TELEMETRY_INGESTED_TOTAL.labels(
        metric_type=payload.metric_type,
        anomaly_detected="true" if anomaly_detected else "false",
    ).inc()
    await session.commit()
    await session.refresh(rec)
    for alert in created_alerts:
        await session.refresh(alert)

    out = serialize_telemetry_record(rec, idempotent_replay=False)
    out["generated_alerts"] = [serialize_anomaly_alert(a) for a in created_alerts]
    return out


async def list_telemetry_records(
    session: AsyncSession,
    identity: INDXIdentity,
    *,
    equipment_id: UUID | None = None,
    metric_type: str | None = None,
    anomaly_only: bool = False,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(TelemetryRecord)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(TelemetryRecord.tenant_id == identity.tenant_id)
    if equipment_id is not None:
        stmt = stmt.where(TelemetryRecord.equipment_id == equipment_id)
    if metric_type:
        stmt = stmt.where(TelemetryRecord.metric_type == metric_type.strip().upper())
    if anomaly_only:
        stmt = stmt.where(TelemetryRecord.anomaly_detected.is_(True))
    rows = (
        await session.execute(stmt.order_by(TelemetryRecord.recorded_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_telemetry_record(r) for r in rows]


async def list_alerts(
    session: AsyncSession,
    identity: INDXIdentity,
    *,
    status: str | None = None,
    severity: str | None = None,
    equipment_id: UUID | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AnomalyAlert)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AnomalyAlert.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(AnomalyAlert.status == status.strip().upper())
    if severity:
        stmt = stmt.where(AnomalyAlert.severity == severity.strip().upper())
    if equipment_id is not None:
        stmt = stmt.where(AnomalyAlert.equipment_id == equipment_id)
    rows = (
        await session.execute(stmt.order_by(AnomalyAlert.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_anomaly_alert(r) for r in rows]


async def acknowledge_alert(
    session: AsyncSession,
    identity: INDXIdentity,
    alert_id: UUID,
    payload: AlertActionRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    alert = (
        await session.execute(
            select(AnomalyAlert).where(AnomalyAlert.tenant_id == identity.tenant_id, AnomalyAlert.id == alert_id)
        )
    ).scalar_one_or_none()
    if alert is None:
        raise NotFoundError("Anomaly alert not found")
    if alert.status == "RESOLVED":
        raise ConflictError("Alert is already RESOLVED", code=INDXErrorCode.INVALID_STATE_TRANSITION)
    now = utcnow()
    alert.status = "ACKNOWLEDGED"
    alert.acknowledged_by = identity.user_id
    alert.acknowledged_at = now
    alert.updated_at = now
    record_audit_event(
        session,
        identity,
        event_type="ALERT_ACKNOWLEDGED",
        resource_type="anomaly_alert",
        resource_id=alert.alert_number,
        details={"notes": payload.notes.strip()},
    )
    await session.commit()
    await session.refresh(alert)
    return serialize_anomaly_alert(alert)


async def resolve_alert(
    session: AsyncSession,
    identity: INDXIdentity,
    alert_id: UUID,
    payload: AlertActionRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    alert = (
        await session.execute(
            select(AnomalyAlert).where(AnomalyAlert.tenant_id == identity.tenant_id, AnomalyAlert.id == alert_id)
        )
    ).scalar_one_or_none()
    if alert is None:
        raise NotFoundError("Anomaly alert not found")
    now = utcnow()
    alert.status = "RESOLVED"
    alert.resolved_by = identity.user_id
    alert.resolved_at = now
    alert.updated_at = now
    record_audit_event(
        session,
        identity,
        event_type="ALERT_RESOLVED",
        resource_type="anomaly_alert",
        resource_id=alert.alert_number,
        details={"notes": payload.notes.strip()},
    )
    await session.commit()
    await session.refresh(alert)
    return serialize_anomaly_alert(alert)
