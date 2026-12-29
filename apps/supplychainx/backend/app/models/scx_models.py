"""11-table SQLAlchemy 2.0 ORM schema for EAOP SupplyChainX (`eaop_supplychainx`).

All 11 tables carry `tenant_id` and enforce PG16 `FORCE ROW LEVEL SECURITY`
(with HQ supervisory read-only visibility and strict subsidiary write isolation).
`scx_inventory_ledger` and `scx_audit_events` additionally enforce PG16
`BEFORE UPDATE OR DELETE` Append-Only immutability triggers.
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


class Supplier(Base):
    __tablename__ = "scx_suppliers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "supplier_code", name="uq_scx_supplier_tenant_code"),
        Index("ix_scx_supplier_tenant_status", "tenant_id", "status", "risk_tier"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    supplier_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="GENERAL")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    qualification_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("80.00"))
    risk_tier: Mapped[str] = mapped_column(String(16), nullable=False, default="LOW")
    country_code: Mapped[str] = mapped_column(String(8), nullable=False, default="CN")
    default_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    contact_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    contact_email: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    contact_phone: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    bank_account: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    blacklist_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    blacklisted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    updated_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class PurchaseOrder(Base):
    __tablename__ = "scx_purchase_orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "po_number", name="uq_scx_po_tenant_number"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_scx_po_tenant_idemp"),
        Index("ix_scx_po_tenant_status", "tenant_id", "status", "currency"),
        Index("ix_scx_po_tenant_supplier", "tenant_id", "supplier_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    po_number: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("scx_suppliers.id", ondelete="RESTRICT"), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_request_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approval_snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    expected_delivery_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class PurchaseOrderLine(Base):
    __tablename__ = "scx_purchase_order_lines"
    __table_args__ = (
        UniqueConstraint("po_id", "line_no", name="uq_scx_po_line_no"),
        Index("ix_scx_po_line_tenant_po", "tenant_id", "po_id", "sku_code"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    po_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("scx_purchase_orders.id", ondelete="CASCADE"), nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False)
    item_name: Mapped[str] = mapped_column(String(160), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    ordered_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False, default=Decimal("0.000000"))
    line_subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    line_tax: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Receipt(Base):
    __tablename__ = "scx_receipts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "receipt_number", name="uq_scx_receipt_tenant_num"),
        Index("ix_scx_receipt_tenant_po", "tenant_id", "po_id", "match_status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    receipt_number: Mapped[str] = mapped_column(String(64), nullable=False)
    po_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("scx_purchase_orders.id", ondelete="RESTRICT"), nullable=False
    )
    warehouse_code: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False)
    invoice_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    receipt_subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    receipt_tax: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    receipt_total: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    match_status: Mapped[str] = mapped_column(String(32), nullable=False)
    variance_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    match_details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    received_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ReceiptLine(Base):
    __tablename__ = "scx_receipt_lines"
    __table_args__ = (Index("ix_scx_receipt_line_tenant", "tenant_id", "receipt_id", "po_line_id"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    receipt_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("scx_receipts.id", ondelete="CASCADE"), nullable=False
    )
    po_line_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("scx_purchase_order_lines.id", ondelete="RESTRICT"), nullable=False
    )
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(8, 6), nullable=False, default=Decimal("0.000000"))
    line_total: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Warehouse(Base):
    __tablename__ = "scx_warehouses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_code", name="uq_scx_wh_tenant_code"),
        Index("ix_scx_wh_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    region: Mapped[str] = mapped_column(String(64), nullable=False, default="CN-EAST")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class InventoryBalance(Base):
    __tablename__ = "scx_inventory_balances"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_code", "sku_code", name="uq_scx_inv_bal_tenant_wh_sku"),
        Index("ix_scx_inv_bal_tenant_sku", "tenant_id", "sku_code", "warehouse_code"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_code: Mapped[str] = mapped_column(String(64), nullable=False)
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False)
    item_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    on_hand_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    reserved_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    safety_stock_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    reorder_point_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_movement_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class InventoryLedger(Base):
    """APPEND-ONLY immutable inventory movement ledger (PG16 BEFORE UPDATE OR DELETE trigger)."""

    __tablename__ = "scx_inventory_ledger"
    __table_args__ = (
        Index("ix_scx_inv_ledger_tenant_wh_sku_ts", "tenant_id", "warehouse_code", "sku_code", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_code: Mapped[str] = mapped_column(String(64), nullable=False)
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(32), nullable=False)
    qty_delta: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False, default="MANUAL")
    reference_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class InventoryAlert(Base):
    __tablename__ = "scx_inventory_alerts"
    __table_args__ = (
        Index("ix_scx_alert_tenant_status", "tenant_id", "status", "alert_type"),
        Index("ix_scx_alert_tenant_wh_sku", "tenant_id", "warehouse_code", "sku_code"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_code: Mapped[str] = mapped_column(String(64), nullable=False)
    sku_code: Mapped[str] = mapped_column(String(64), nullable=False)
    alert_type: Mapped[str] = mapped_column(String(32), nullable=False)  # STOCKOUT / BELOW_SAFETY_STOCK / SLOW_MOVING
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # CRITICAL / WARNING / INFO
    current_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    threshold_qty: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    days_since_movement: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    message: Mapped[str] = mapped_column(String(512), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RiskAssessment(Base):
    __tablename__ = "scx_risk_assessments"
    __table_args__ = (Index("ix_scx_risk_tenant_target", "tenant_id", "target_type", "target_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)  # SUPPLIER / PURCHASE_ORDER / WAREHOUSE_SKU
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_category: Mapped[str] = mapped_column(String(32), nullable=False)  # DELIVERY_DELAY / SUPPLY_DISRUPTION / ...
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    risk_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    source_mode: Mapped[str] = mapped_column(String(32), nullable=False)  # MODEL_GATEWAY / DETERMINISTIC_FALLBACK
    model_used: Mapped[str] = mapped_column(String(128), nullable=False, default="deterministic-rules-v1")
    redacted_prompt_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    attribution_summary: Mapped[str] = mapped_column(Text, nullable=False)
    recommendations_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    metrics_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class SCXAuditEvent(Base):
    """APPEND-ONLY immutable audit log (PG16 BEFORE UPDATE OR DELETE trigger)."""

    __tablename__ = "scx_audit_events"
    __table_args__ = (Index("ix_scx_audit_tenant_ts", "tenant_id", "event_type", "created_at"),)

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
