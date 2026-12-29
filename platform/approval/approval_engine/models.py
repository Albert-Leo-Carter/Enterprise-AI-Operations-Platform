"""SQLAlchemy ORM models for EAOP Group Multi-Level Approval Center (`eaop_workflow`)."""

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


class ApprTemplate(Base):
    """Cross-application approval template (ReconcileX, IAM, M4/M5 HITL, general)."""

    __tablename__ = "appr_templates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "template_code", name="uq_appr_tpl_tenant_code"),
        Index("ix_appr_tpl_tenant_app", "tenant_id", "source_app", "enabled"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    template_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_app: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    require_sod: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    require_snapshot_hash: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_delegation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=86400)
    callback_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    currency_tiers_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    default_stages_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ApprRequest(Base):
    """Approval request master record with Decimal(18,6) amount & SHA-256 snapshot digest."""

    __tablename__ = "appr_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_appr_req_tenant_idemp"),
        Index("ix_appr_req_tenant_status", "tenant_id", "status", "created_at"),
        Index("ix_appr_req_tenant_app", "tenant_id", "source_app", "business_key"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    template_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("appr_templates.id", ondelete="RESTRICT"), nullable=False
    )
    template_code: Mapped[str] = mapped_column(String(64), nullable=False)
    source_app: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    business_key: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    workflow_instance_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    matched_tier_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    snapshot_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # PENDING | APPROVED | REJECTED | CANCELLED | TIMEOUT
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    current_stage_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    total_stages: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    requested_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    requested_by_email: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    callback_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    callback_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NONE")
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApprTask(Base):
    """Per-stage approval task (supports SERIAL and COUNTERSIGN会签 + anti-escalation delegation)."""

    __tablename__ = "appr_tasks"
    __table_args__ = (
        UniqueConstraint("request_id", "stage_order", name="uq_appr_task_req_stage"),
        Index("ix_appr_task_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    request_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("appr_requests.id", ondelete="CASCADE"), nullable=False
    )
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False)
    stage_name: Mapped[str] = mapped_column(String(128), nullable=False)
    stage_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="SERIAL")  # SERIAL | COUNTERSIGN
    required_approvals: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    approved_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approver_roles_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    assignee_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    delegated_from_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    delegation_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    # WAITING | PENDING | APPROVED | REJECTED | CANCELLED | TIMEOUT
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="WAITING")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApprDecision(Base):
    """Strictly Append-Only approval decision & delegation ledger."""

    __tablename__ = "appr_decisions"
    __table_args__ = (
        Index("ix_appr_dec_tenant_req", "tenant_id", "request_id", "created_at"),
        Index("ix_appr_dec_reviewer", "tenant_id", "reviewed_by"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    request_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("appr_requests.id", ondelete="RESTRICT"), nullable=False
    )
    task_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("appr_tasks.id", ondelete="RESTRICT"), nullable=False
    )
    stage_order: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)  # APPROVE | REJECT | DELEGATE | CANCEL
    requested_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reviewed_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reviewed_by_roles_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    snapshot_sha256_verified: Mapped[str] = mapped_column(String(64), nullable=False)
    comment: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    delegate_to_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
