"""Pydantic v2 schemas for Purchase Orders, Approval Contract, and 3-Way Match Receipts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class POLineCreateRequest(BaseModel):
    sku_code: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    item_name: str = Field(..., min_length=1, max_length=160)
    currency: str | None = Field(default=None, min_length=3, max_length=8)
    ordered_qty: Decimal = Field(..., gt=Decimal("0"))
    unit_price: Decimal = Field(..., ge=Decimal("0"))
    tax_rate: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0"), le=Decimal("1"))


class PurchaseOrderCreateRequest(BaseModel):
    po_number: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    supplier_id: UUID
    currency: str = Field(..., min_length=3, max_length=8)
    expected_delivery_date: datetime | None = None
    notes: str = Field(default="", max_length=2000)
    submit_immediately: bool = False
    lines: list[POLineCreateRequest] = Field(..., min_length=1, max_length=200)


class PurchaseOrderApprovalDecisionRequest(BaseModel):
    action: Literal["APPROVE", "REJECT"]
    snapshot_sha256: str = Field(..., min_length=64, max_length=64)
    comment: str = Field(default="", max_length=512)


class ReceiptLineCreateRequest(BaseModel):
    po_line_id: UUID
    received_qty: Decimal = Field(..., gt=Decimal("0"))


class ReceiptCreateRequest(BaseModel):
    receipt_number: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    po_id: UUID
    warehouse_code: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    currency: str = Field(..., min_length=3, max_length=8)
    invoice_number: str = Field(..., min_length=1, max_length=64)
    invoice_amount: Decimal = Field(..., ge=Decimal("0"))
    lines: list[ReceiptLineCreateRequest] = Field(..., min_length=1, max_length=200)
