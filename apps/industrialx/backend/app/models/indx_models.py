"""SQLAlchemy 2.0 ORM models for EAOP IndustrialX (`eaop_industrialx`, 9 tables, PG16 FORCE RLS).

Append-Only tables (protected by PG16 BEFORE UPDATE OR DELETE triggers):
- `indx_telemetry_records`
- `indx_work_order_audit_events`
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class ProductionLine(Base):
    __tablename__ = "indx_production_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "line_code", name="uq_indx_line_tenant_code"),
        Index("ix_indx_line_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_code: Mapped[str] = mapped_column(String(64), nullable=False)
    line_name: Mapped[str] = mapped_column(String(160), nullable=False)
    plant_code: Mapped[str] = mapped_column(String(64), nullable=False, default="PLANT-01")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    oee_target_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("85.00"))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    updated_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class EquipmentAsset(Base):
    __tablename__ = "indx_equipment_assets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "equipment_code", name="uq_indx_equip_tenant_code"),
        Index("ix_indx_equip_tenant_status", "tenant_id", "status", "line_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_production_lines.id", ondelete="SET NULL"), nullable=True
    )
    equipment_code: Mapped[str] = mapped_column(String(64), nullable=False)
    equipment_name: Mapped[str] = mapped_column(String(160), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(48), nullable=False, default="CNC_MACHINE")
    manufacturer: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    serial_number: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    health_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("100.00"))
    decommission_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    decommissioned_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decommissioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    operator_email: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    operator_phone: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    plc_credentials_ref: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    updated_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TelemetryRule(Base):
    __tablename__ = "indx_telemetry_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_code", "version", name="uq_indx_rule_tenant_code_ver"),
        Index("ix_indx_rule_tenant_metric_active", "tenant_id", "metric_type", "is_active"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_name: Mapped[str] = mapped_column(String(160), nullable=False)
    metric_type: Mapped[str] = mapped_column(String(32), nullable=False)
    equipment_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_equipment_assets.id", ondelete="CASCADE"), nullable=True
    )
    asset_type: Mapped[str | None] = mapped_column(String(48), nullable=True)
    comparison_op: Mapped[str] = mapped_column(String(8), nullable=False, default="GT")
    warning_threshold: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    critical_threshold: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    drift_pct_threshold: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="HIGH")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TelemetryRecord(Base):
    """Append-only industrial sensor telemetry record (PG16 BEFORE UPDATE OR DELETE trigger)."""

    __tablename__ = "indx_telemetry_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_indx_telemetry_tenant_idem"),
        Index("ix_indx_telemetry_tenant_equip_ts", "tenant_id", "equipment_id", "metric_type", "recorded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    equipment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_equipment_assets.id", ondelete="RESTRICT"), nullable=False
    )
    equipment_code: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_type: Mapped[str] = mapped_column(String(32), nullable=False)
    metric_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit: Mapped[str] = mapped_column(String(24), nullable=False, default="")
    baseline_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    drift_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    anomaly_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evaluation_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NORMAL")
    triggered_rules_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    ingested_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AnomalyAlert(Base):
    __tablename__ = "indx_anomaly_alerts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "alert_number", name="uq_indx_alert_tenant_num"),
        Index("ix_indx_alert_tenant_status_sev", "tenant_id", "status", "severity"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    alert_number: Mapped[str] = mapped_column(String(64), nullable=False)
    equipment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_equipment_assets.id", ondelete="RESTRICT"), nullable=False
    )
    equipment_code: Mapped[str] = mapped_column(String(64), nullable=False)
    telemetry_record_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_telemetry_records.id", ondelete="SET NULL"), nullable=True
    )
    rule_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_telemetry_rules.id", ondelete="SET NULL"), nullable=True
    )
    metric_type: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="HIGH")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    summary: Mapped[str] = mapped_column(String(512), nullable=False)
    measured_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    threshold_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    acknowledged_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class MaintenanceWorkOrder(Base):
    __tablename__ = "indx_work_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "work_order_number", name="uq_indx_wo_tenant_num"),
        Index("ix_indx_wo_tenant_status_prio", "tenant_id", "status", "priority"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    work_order_number: Mapped[str] = mapped_column(String(64), nullable=False)
    equipment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_equipment_assets.id", ondelete="RESTRICT"), nullable=False
    )
    equipment_code: Mapped[str] = mapped_column(String(64), nullable=False)
    alert_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_anomaly_alerts.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    maintenance_type: Mapped[str] = mapped_column(String(32), nullable=False, default="PREDICTIVE")
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    requires_line_stoppage: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_group_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    estimated_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    estimated_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    submitted_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approval_snapshot_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_decision_notes: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    completion_receipt_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    completion_receipt_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    completion_receipt_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    completion_verified_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    completion_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closure_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkOrderSparePart(Base):
    __tablename__ = "indx_work_order_spare_parts"
    __table_args__ = (
        Index("ix_indx_wo_part_tenant_wo", "tenant_id", "work_order_id", "currency"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    work_order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("indx_work_orders.id", ondelete="CASCADE"), nullable=False
    )
    part_code: Mapped[str] = mapped_column(String(64), nullable=False)
    part_name: Mapped[str] = mapped_column(String(160), nullable=False)
    cost_category: Mapped[str] = mapped_column(String(32), nullable=False, default="SPARE_PART")
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIDiagnostic(Base):
    __tablename__ = "indx_ai_diagnostics"
    __table_args__ = (
        Index("ix_indx_ai_diag_tenant_target", "tenant_id", "target_type", "target_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    diagnostic_type: Mapped[str] = mapped_column(String(48), nullable=False, default="ROOT_CAUSE_ANALYSIS")
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    root_cause_category: Mapped[str] = mapped_column(String(48), nullable=False)
    source_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    model_used: Mapped[str] = mapped_column(String(128), nullable=False, default="deterministic-indx-rules-v1")
    redacted_prompt_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    diagnostic_summary: Mapped[str] = mapped_column(Text, nullable=False)
    root_cause_report_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    recommendations_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    telemetry_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkOrderAuditEvent(Base):
    """Append-only work-order & security audit log (PG16 BEFORE UPDATE OR DELETE trigger)."""

    __tablename__ = "indx_work_order_audit_events"
    __table_args__ = (
        Index("ix_indx_audit_tenant_ts", "tenant_id", "event_type", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    work_order_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False, default="RECORDED")
    details_redacted_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
