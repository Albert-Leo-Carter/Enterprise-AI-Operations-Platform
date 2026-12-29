"""Pydantic v2 schemas for Multi-Warehouse Inventory & Alert Detection."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class WarehouseCreateRequest(BaseModel):
    warehouse_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    name: str = Field(..., min_length=1, max_length=128)
    region: str = Field(default="CN-EAST", min_length=1, max_length=64)


class InventoryUpsertThresholdRequest(BaseModel):
    warehouse_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    sku_code: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    item_name: str = Field(default="", max_length=160)
    safety_stock_qty: Decimal = Field(..., ge=Decimal("0"))
    reorder_point_qty: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    initial_inbound_qty: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))


class InventoryMovementRequest(BaseModel):
    warehouse_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    sku_code: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    movement_type: Literal["INBOUND_RECEIPT", "OUTBOUND_DEDUCT", "RESERVE", "RELEASE", "ADJUSTMENT"]
    quantity: Decimal = Field(..., gt=Decimal("0"))
    reference_type: str = Field(default="MANUAL", min_length=1, max_length=32)
    reference_id: str = Field(default="", max_length=128)


class AlertScanRequest(BaseModel):
    warehouse_code: str | None = Field(default=None, max_length=64)
    slow_moving_days: int | None = Field(default=None, ge=1, le=3650)


class AlertStatusUpdateRequest(BaseModel):
    status: Literal["ACKNOWLEDGED", "RESOLVED"]
