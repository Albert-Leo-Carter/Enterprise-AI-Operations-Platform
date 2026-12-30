"""Pydantic schemas for Domain 4: AI Industrial Fault Root-Cause Diagnostics."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

DiagnosticTargetType = Literal["EQUIPMENT", "ALERT", "WORK_ORDER"]
DiagnosticType = Literal["ROOT_CAUSE_ANALYSIS", "VIBRATION_SPECTRUM", "THERMAL_DRIFT", "OEE_LOSS_ATTRIBUTION"]


class AIDiagnosticCreateRequest(BaseModel):
    target_type: DiagnosticTargetType
    target_id: str = Field(..., min_length=1, max_length=128)
    diagnostic_type: DiagnosticType = "ROOT_CAUSE_ANALYSIS"
    use_model_gateway: bool = True
    context_notes: str = Field(default="", max_length=2000)
    extra_signals: dict[str, Any] = Field(default_factory=dict)
