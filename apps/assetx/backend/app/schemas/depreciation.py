"""Schemas for Domain 2: Deterministic Depreciation Engine (`/api/v1/assetx/depreciation`)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

DepreciationMethod = Literal["STRAIGHT_LINE", "DOUBLE_DECLINING"]


class DepreciationRunRequest(BaseModel):
    fiscal_period: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="Fiscal period YYYY-MM")
    method_filter: DepreciationMethod | None = None
    asset_ids: list[UUID] | None = Field(default=None, description="Optional explicit list of assets to depreciate")
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=128)
