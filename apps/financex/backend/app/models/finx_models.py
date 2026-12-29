"""SQLAlchemy 2.0 ORM models for EAOP FinanceX (`eaop_financex`, 10 tables, PG16 FORCE RLS).

Append-Only tables (protected by PG16 `BEFORE UPDATE OR DELETE` trigger):
- `finx_credit_limit_ledger`
- `finx_audit_events`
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


class CreditLimit(Base):
    __tablename__ = "finx_credit_limits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "customer_code", "currency", name="uq_finx_credit_tenant_cust_ccy"),
        Index("ix_finx_credit_tenant_status", "tenant_id", "status", "currency"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    customer_code: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    credit_limit: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    utilized_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    reserved_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    risk_rating: Mapped[str] = mapped_column(String(16), nullable=False, default="LOW")
    freeze_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    frozen_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    frozen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    unfreeze_requested_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approval_snapshot_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    contact_email: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    contact_phone: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    bank_account: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    updated_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CreditLimitLedger(Base):
    """Append-only credit limit movement ledger (PG16 BEFORE UPDATE OR DELETE trigger)."""

    __tablename__ = "finx_credit_limit_ledger"
    __table_args__ = (
        Index("ix_finx_credit_ledger_tenant_cust_ts", "tenant_id", "customer_code", "currency", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    credit_limit_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("finx_credit_limits.id", ondelete="RESTRICT"), nullable=False
    )
    customer_code: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_delta: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    utilized_after: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    reserved_after: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    available_after: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False, default="MANUAL")
    reference_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CreditDrawdown(Base):
    __tablename__ = "finx_credit_drawdowns"
    __table_args__ = (
        UniqueConstraint("tenant_id", "drawdown_number", name="uq_finx_drawdown_tenant_num"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_finx_drawdown_tenant_idemp"),
        Index("ix_finx_drawdown_tenant_limit", "tenant_id", "credit_limit_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    drawdown_number: Mapped[str] = mapped_column(String(64), nullable=False)
    credit_limit_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("finx_credit_limits.id", ondelete="RESTRICT"), nullable=False
    )
    customer_code: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class RiskRule(Base):
    __tablename__ = "finx_risk_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_code", "version", name="uq_finx_rule_tenant_code_ver"),
        Index("ix_finx_rule_tenant_active", "tenant_id", "is_active", "rule_type"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(40), nullable=False)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    threshold_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    window_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_count_in_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("30.00"))
    action_on_hit: Mapped[str] = mapped_column(String(24), nullable=False, default="MANUAL_REVIEW")
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class BlacklistEntry(Base):
    __tablename__ = "finx_blacklist_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "entity_type", "entity_value", name="uq_finx_blacklist_tenant_entity"),
        Index("ix_finx_blacklist_tenant_active", "tenant_id", "is_active", "entity_type"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_value: Mapped[str] = mapped_column(String(160), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="CRITICAL")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TransactionEvaluation(Base):
    __tablename__ = "finx_transaction_evaluations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_finx_txn_eval_tenant_idemp"),
        Index("ix_finx_txn_eval_tenant_cust_ts", "tenant_id", "customer_code", "evaluated_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    transaction_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_code: Mapped[str] = mapped_column(String(64), nullable=False)
    counterparty_code: Mapped[str] = mapped_column(String(64), nullable=False)
    counterparty_country: Mapped[str] = mapped_column(String(8), nullable=False, default="CN")
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="WIRE")
    risk_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    matched_rules_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    credit_limit_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    alert_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    evaluated_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class RiskAlert(Base):
    __tablename__ = "finx_risk_alerts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "alert_number", name="uq_finx_alert_tenant_num"),
        Index("ix_finx_alert_tenant_status", "tenant_id", "status", "severity"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    alert_number: Mapped[str] = mapped_column(String(64), nullable=False)
    alert_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    transaction_eval_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    customer_code: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    message: Mapped[str] = mapped_column(String(512), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RiskCase(Base):
    __tablename__ = "finx_risk_cases"
    __table_args__ = (
        UniqueConstraint("tenant_id", "case_number", name="uq_finx_case_tenant_num"),
        Index("ix_finx_case_tenant_status", "tenant_id", "status", "severity"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_number: Mapped[str] = mapped_column(String(64), nullable=False)
    transaction_eval_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    alert_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    customer_code: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    risk_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="HIGH")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    disposition_action: Mapped[str] = mapped_column(String(32), nullable=False, default="NONE")
    receipt_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    receipt_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    receipt_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    receipt_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approval_snapshot_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    submitted_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIAssessment(Base):
    __tablename__ = "finx_ai_assessments"
    __table_args__ = (Index("ix_finx_ai_tenant_target", "tenant_id", "target_type", "target_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    assessment_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    risk_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    compliance_status: Mapped[str] = mapped_column(String(24), nullable=False)
    source_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    model_used: Mapped[str] = mapped_column(String(128), nullable=False, default="deterministic-finx-rules-v1")
    redacted_prompt_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    assessment_summary: Mapped[str] = mapped_column(Text, nullable=False)
    compliance_report_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    recommendations_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    metrics_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class FINXAuditEvent(Base):
    """Append-only redacted audit log (PG16 BEFORE UPDATE OR DELETE trigger)."""

    __tablename__ = "finx_audit_events"
    __table_args__ = (Index("ix_finx_audit_tenant_ts", "tenant_id", "event_type", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False, default="RECORDED")
    details_redacted_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
