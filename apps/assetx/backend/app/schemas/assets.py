"""Schemas for Domain 1: Fixed & Intangible Asset Lifecycle Ledger (`/api/v1/assetx/assets`)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

AssetType = Literal["FIXED", "INTANGIBLE"]
AssetStatus = Literal["IN_USE", "IDLE", "MAINTENANCE", "DISPOSED"]
DepreciationMethod = Literal["STRAIGHT_LINE", "DOUBLE_DECLINING"]


class AssetCreateRequest(BaseModel):
    asset_code: str = Field(..., min_length=2, max_length=64)
    barcode: str = Field(..., min_length=2, max_length=64)
    asset_name: str = Field(..., min_length=2, max_length=160)
    asset_type: AssetType = "FIXED"
    asset_category: str = Field(default="EQUIPMENT", min_length=2, max_length=64)
    department_code: str = Field(default="OPS-01", min_length=2, max_length=64)
    location: str = Field(default="", max_length=160)
    custodian_name: str = Field(default="", max_length=120)
    custodian_email: str = Field(default="", max_length=160)
    custodian_phone: str = Field(default="", max_length=64)
    currency: str = Field(default="CNY", min_length=3, max_length=8)
    acquisition_cost: str | int | float = Field(..., description="Exact Decimal(18,6) acquisition cost")
    salvage_rate: str | int | float = Field(default="0.05", description="Salvage rate in [0, 1)")
    useful_life_months: int = Field(default=60, ge=1, le=1200)
    depreciation_method: DepreciationMethod = "STRAIGHT_LINE"
    status: Literal["IN_USE", "IDLE", "MAINTENANCE"] = "IN_USE"
    metadata: dict[str, Any] = Field(default_factory=dict)


class AssetTransitionRequest(BaseModel):
    target_status: AssetStatus
    reason: str = Field(default="", max_length=512)


class AssetAssignRequest(BaseModel):
    department_code: str = Field(..., min_length=2, max_length=64)
    custodian_name: str = Field(..., min_length=1, max_length=120)
    custodian_email: str = Field(default="", max_length=160)
    purpose: str = Field(default="", max_length=256)
