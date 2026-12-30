"""Schemas for Domain 4: AI Financial Risk Assessment & Compliance Report."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AIAssessmentCreateRequest(BaseModel):
    target_type: Literal["CREDIT_LIMIT", "TRANSACTION", "CASE", "CUSTOMER"]
    target_id: str = Field(..., min_length=1, max_length=128)
    assessment_type: Literal["ANTI_FRAUD", "CREDIT_REVIEW", "AML_COMPLIANCE", "EXPOSURE_AUDIT"] = "ANTI_FRAUD"
    context_notes: str = Field(default="", max_length=2000)
    extra_signals: dict[str, Any] = Field(default_factory=dict)
    use_model_gateway: bool = True
