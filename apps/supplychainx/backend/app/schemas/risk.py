"""Pydantic v2 schemas for Supply Chain Risk & AI Attribution Analysis."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class RiskAssessmentCreateRequest(BaseModel):
    target_type: Literal["SUPPLIER", "PURCHASE_ORDER", "WAREHOUSE_SKU"]
    target_id: str = Field(..., min_length=1, max_length=128)
    event_category: Literal["DELIVERY_DELAY", "SUPPLY_DISRUPTION", "QUALITY_DEFECT", "PRICE_VOLATILITY"]
    delay_days: int = Field(default=0, ge=0, le=3650)
    defect_rate_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    context_notes: str = Field(default="", max_length=4000)
    extra_signals: dict[str, Any] = Field(default_factory=dict)
    use_model_gateway: bool = True
