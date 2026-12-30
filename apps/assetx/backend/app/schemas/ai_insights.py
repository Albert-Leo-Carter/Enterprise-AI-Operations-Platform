"""Schemas for Domain 4B: AI Asset Utilization & Residual Value Insights (`/api/v1/assetx/ai-insights`)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AIInsightCreateRequest(BaseModel):
    target_type: Literal["ASSET", "PORTFOLIO"] = "ASSET"
    target_id: str = Field(..., min_length=1, max_length=128)
    insight_type: Literal["UTILIZATION_AND_RESIDUAL", "IDLE_OPTIMIZATION", "REPLACEMENT_PLANNING"] = (
        "UTILIZATION_AND_RESIDUAL"
    )
    context_notes: str = Field(default="", max_length=2000)
    extra_signals: dict[str, Any] = Field(default_factory=dict)
    use_model_gateway: bool = True
