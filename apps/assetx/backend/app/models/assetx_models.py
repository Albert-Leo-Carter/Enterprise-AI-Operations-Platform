"""SQLAlchemy 2.0 ORM models for EAOP AssetX (`eaop_assetx`, 9 tables, PG16 FORCE RLS)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class EnterpriseAsset(Base):
    """Domain 1: Fixed & Intangible Asset Master Ledger."""

    __tablename__ = "assetx_assets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "asset_code", name="uq_assetx_asset_tenant_code"),
        UniqueConstraint("tenant_id", "barcode", name="uq_assetx_asset_tenant_barcode"),
        Index("ix_assetx_asset_tenant_status_dept", "tenant_id", "status", "department_code"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    asset_code: Mapped[str] = mapped_column(String(64), nullable=False)
    barcode: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_name: Mapped[str] = mapped_column(String(160), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(24), nullable=False, default="FIXED")  # FIXED | INTANGIBLE
    asset_category: Mapped[str] = mapped_column(String(64), nullable=False, default="EQUIPMENT")
    department_code: Mapped[str] = mapped_column(String(64), nullable=False, default="OPS-01")
    location: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    custodian_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    custodian_email: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    custodian_phone: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    acquisition_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    salvage_rate: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False, default=Decimal("0.050000"))
    salvage_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    useful_life_months: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    depreciation_method: Mapped[str] = mapped_column(
        String(32), nullable=False, default="STRAIGHT_LINE"
    )  # STRAIGHT_LINE | DOUBLE_DECLINING
    accumulated_depreciation: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    net_book_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="IN_USE"
    )  # IN_USE | IDLE | MAINTENANCE | DISPOSED
    disposal_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    disposed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    disposed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    updated_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class AssetAssignment(Base):
    """Domain 1: Asset Checkout / Custodian Assignment History."""

    __tablename__ = "assetx_asset_assignments"
    __table_args__ = (Index("ix_assetx_assign_tenant_asset", "tenant_id", "asset_id", "assigned_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assetx_assets.id", ondelete="RESTRICT"), nullable=False
    )
    asset_code: Mapped[str] = mapped_column(String(64), nullable=False)
    department_code: Mapped[str] = mapped_column(String(64), nullable=False)
    custodian_name: Mapped[str] = mapped_column(String(120), nullable=False)
    custodian_email: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    purpose: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")  # ACTIVE | RETURNED
    assigned_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DepreciationRun(Base):
    """Domain 2: Idempotent Monthly Depreciation Accrual Run Header."""

    __tablename__ = "assetx_depreciation_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_assetx_dep_run_tenant_idem"),
        Index("ix_assetx_dep_run_tenant_period", "tenant_id", "fiscal_period", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fiscal_period: Mapped[str] = mapped_column(String(16), nullable=False)  # YYYY-MM
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    method_filter: Mapped[str | None] = mapped_column(String(32), nullable=True)
    assets_processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency_totals_json: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="COMPLETED")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DepreciationEntry(Base):
    """Domain 2: Immutable Append-Only Depreciation Ledger Entry (BEFORE UPDATE OR DELETE Trigger)."""

    __tablename__ = "assetx_depreciation_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "asset_id", "fiscal_period", name="uq_assetx_dep_entry_tenant_asset_period"),
        Index("ix_assetx_dep_entry_tenant_run", "tenant_id", "run_id", "currency"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assetx_depreciation_runs.id", ondelete="RESTRICT"), nullable=False
    )
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assetx_assets.id", ondelete="RESTRICT"), nullable=False
    )
    asset_code: Mapped[str] = mapped_column(String(64), nullable=False)
    fiscal_period: Mapped[str] = mapped_column(String(16), nullable=False)
    depreciation_method: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    opening_nbv: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    depreciation_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    accumulated_depreciation: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    closing_nbv: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AssetTransfer(Base):
    """Domain 3: Cross-Department Asset Transfer with Group Approval (SHA-256 + SoD) & Handover Receipt Gate."""

    __tablename__ = "assetx_transfers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "transfer_number", name="uq_assetx_transfer_tenant_num"),
        Index("ix_assetx_transfer_tenant_status", "tenant_id", "status", "asset_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    transfer_number: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assetx_assets.id", ondelete="RESTRICT"), nullable=False
    )
    asset_code: Mapped[str] = mapped_column(String(64), nullable=False)
    from_department: Mapped[str] = mapped_column(String(64), nullable=False)
    to_department: Mapped[str] = mapped_column(String(64), nullable=False)
    from_custodian: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    to_custodian: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    asset_nbv_snapshot: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    requires_group_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="DRAFT"
    )  # DRAFT | PENDING_APPROVAL | APPROVED | COMPLETED | REJECTED
    submitted_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approval_snapshot_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_decision_notes: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    handover_receipt_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    handover_receipt_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    handover_receipt_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    handover_verified_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    handover_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completion_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class AssetDisposal(Base):
    """Domain 3: Asset Disposal/Retirement with Group Approval (SHA-256 + SoD) & Disposal Receipt Gate."""

    __tablename__ = "assetx_disposals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "disposal_number", name="uq_assetx_disposal_tenant_num"),
        Index("ix_assetx_disposal_tenant_status", "tenant_id", "status", "asset_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    disposal_number: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assetx_assets.id", ondelete="RESTRICT"), nullable=False
    )
    asset_code: Mapped[str] = mapped_column(String(64), nullable=False)
    disposal_type: Mapped[str] = mapped_column(String(24), nullable=False, default="SCRAP")  # SCRAP | SALE | WRITE_OFF
    disposal_reason: Mapped[str] = mapped_column(String(512), nullable=False)
    net_book_value_snapshot: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    proceeds_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    gain_loss_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    requires_group_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="DRAFT"
    )  # DRAFT | PENDING_APPROVAL | APPROVED | COMPLETED | REJECTED
    submitted_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approval_snapshot_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_decision_notes: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    disposal_receipt_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    disposal_receipt_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    disposal_receipt_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    disposal_verified_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    disposal_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completion_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class InventoryCount(Base):
    """Domain 4: Physical Inventory Count & Surplus/Shortage Discrepancy Record."""

    __tablename__ = "assetx_inventory_counts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "count_number", name="uq_assetx_inv_tenant_num"),
        Index("ix_assetx_inv_tenant_period_disc", "tenant_id", "fiscal_period", "discrepancy_type"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    count_number: Mapped[str] = mapped_column(String(64), nullable=False)
    fiscal_period: Mapped[str] = mapped_column(String(16), nullable=False)
    location: Mapped[str] = mapped_column(String(160), nullable=False)
    asset_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assetx_assets.id", ondelete="SET NULL"), nullable=True
    )
    asset_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    barcode: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    expected_status: Mapped[str] = mapped_column(String(24), nullable=False, default="IN_USE")
    observed_status: Mapped[str] = mapped_column(String(24), nullable=False, default="IN_USE")
    discrepancy_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default="MATCHED"
    )  # MATCHED | SURPLUS | SHORTAGE | DAMAGED
    book_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reconciled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    counted_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    counted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    reconciled_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIInsight(Base):
    """Domain 4: AI Asset Utilization & Residual Value Analysis Report."""

    __tablename__ = "assetx_ai_insights"
    __table_args__ = (Index("ix_assetx_ai_insight_tenant_target", "tenant_id", "target_type", "target_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)  # ASSET | PORTFOLIO
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    insight_type: Mapped[str] = mapped_column(String(48), nullable=False, default="UTILIZATION_AND_RESIDUAL")
    utilization_rating: Mapped[str] = mapped_column(String(24), nullable=False)  # OPTIMAL | UNDERUTILIZED | IDLE_RISK | END_OF_LIFE
    estimated_residual_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    confidence_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    source_mode: Mapped[str] = mapped_column(String(32), nullable=False)  # MODEL_GATEWAY | DETERMINISTIC_FALLBACK
    model_used: Mapped[str] = mapped_column(String(128), nullable=False, default="deterministic-assetx-rules-v1")
    redacted_prompt_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    insight_summary: Mapped[str] = mapped_column(Text, nullable=False)
    analysis_report_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    recommendations_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    asset_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AssetAuditEvent(Base):
    """Append-Only Redacted Asset & Security Audit Event Log (BEFORE UPDATE OR DELETE Trigger)."""

    __tablename__ = "assetx_audit_events"
    __table_args__ = (Index("ix_assetx_audit_tenant_ts", "tenant_id", "event_type", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False, default="RECORDED")
    details_redacted_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
