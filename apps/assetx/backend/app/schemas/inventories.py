"""Schemas for Domain 4A: Physical Inventory Counts & Discrepancies (`/api/v1/assetx/inventories`)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

DiscrepancyType = Literal["MATCHED", "SURPLUS", "SHORTAGE", "DAMAGED"]


class InventoryCountCreateRequest(BaseModel):
    count_number: str = Field(..., min_length=2, max_length=64)
    fiscal_period: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    location: str = Field(..., min_length=1, max_length=160)
    asset_id: UUID | None = None
    asset_code: str = Field(default="", max_length=64)
    barcode: str = Field(default="", max_length=64)
    expected_status: str = Field(default="IN_USE", max_length=24)
    observed_status: str = Field(default="IN_USE", max_length=24)
    discrepancy_type: DiscrepancyType = "MATCHED"
    book_value: str | int | float = Field(default="0.000000")
    currency: str = Field(default="CNY", min_length=3, max_length=8)
    notes: str = Field(default="", max_length=2000)
