"""Pydantic schemas for Domain 1: Production Lines & Equipment Asset Ledger."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

EquipmentStatus = Literal["RUNNING", "MAINTENANCE", "STOPPED", "DECOMMISSIONED"]
LineStatus = Literal["RUNNING", "MAINTENANCE", "STOPPED"]


class ProductionLineCreateRequest(BaseModel):
    line_code: str = Field(..., min_length=2, max_length=64)
    line_name: str = Field(..., min_length=2, max_length=160)
    plant_code: str = Field(default="PLANT-01", min_length=1, max_length=64)
    oee_target_pct: Decimal = Field(default=Decimal("85.00"), ge=Decimal("0.00"), le=Decimal("100.00"))
    metadata: dict[str, Any] = Field(default_factory=dict)


class EquipmentCreateRequest(BaseModel):
    equipment_code: str = Field(..., min_length=2, max_length=64)
    equipment_name: str = Field(..., min_length=2, max_length=160)
    line_id: UUID | None = None
    asset_type: str = Field(default="CNC_MACHINE", min_length=2, max_length=48)
    manufacturer: str = Field(default="", max_length=120)
    serial_number: str = Field(default="", max_length=120)
    status: Literal["RUNNING", "MAINTENANCE", "STOPPED"] = "RUNNING"
    health_score: Decimal = Field(default=Decimal("100.00"), ge=Decimal("0.00"), le=Decimal("100.00"))
    operator_email: str = Field(default="", max_length=160)
    operator_phone: str = Field(default="", max_length=64)
    plc_credentials_ref: str = Field(default="", max_length=160)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EquipmentTransitionRequest(BaseModel):
    target_status: EquipmentStatus
    reason: str = Field(default="", max_length=512)
    health_score: Decimal | None = Field(default=None, ge=Decimal("0.00"), le=Decimal("100.00"))
