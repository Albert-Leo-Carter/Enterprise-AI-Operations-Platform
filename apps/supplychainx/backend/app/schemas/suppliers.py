"""Pydantic v2 schemas for Supplier & Master Data Governance (`/api/v1/scx/suppliers`)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

SupplierStatus = Literal["PENDING_REVIEW", "ACTIVE", "SUSPENDED", "BLACKLISTED", "DEACTIVATED"]
RiskTier = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class SupplierCreateRequest(BaseModel):
    supplier_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_\-\.]+$")
    name: str = Field(..., min_length=1, max_length=160)
    category: str = Field(default="GENERAL", min_length=1, max_length=64)
    status: Literal["PENDING_REVIEW", "ACTIVE"] = "ACTIVE"
    qualification_score: Decimal = Field(default=Decimal("80.00"), ge=Decimal("0.00"), le=Decimal("100.00"))
    risk_tier: RiskTier = "LOW"
    country_code: str = Field(default="CN", min_length=2, max_length=8)
    default_currency: str = Field(default="CNY", min_length=3, max_length=8)
    contact_name: str = Field(default="", max_length=128)
    contact_email: str = Field(default="", max_length=160)
    contact_phone: str = Field(default="", max_length=64)
    bank_account: str = Field(default="", max_length=128)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class SupplierQualificationUpdateRequest(BaseModel):
    qualification_score: Decimal = Field(..., ge=Decimal("0.00"), le=Decimal("100.00"))
    risk_tier: RiskTier | None = None
    reason: str = Field(default="", max_length=256)


class SupplierStatusTransitionRequest(BaseModel):
    target_status: SupplierStatus
    reason: str = Field(..., min_length=2, max_length=512)
