"""Pydantic v2 schemas for `data/quality/`."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

QualityRuleType = Literal["COMPLETENESS", "UNIQUENESS", "RANGE", "REGEX", "DECIMAL_PRECISION"]


class QualityRuleCreateRequest(BaseModel):
    rule_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=128)
    asset_qualified_name: str = Field(..., min_length=3, max_length=256)
    field_name: str = Field(..., min_length=1, max_length=128, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    rule_type: QualityRuleType
    params: dict[str, Any] = Field(default_factory=dict)
    threshold: Decimal = Field(default=Decimal("1.000000"), ge=Decimal("0"), le=Decimal("1"))
    severity: Literal["WARN", "ERROR", "CRITICAL"] = "ERROR"


class QualityRuleResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    rule_code: str
    name: str
    asset_qualified_name: str
    field_name: str
    rule_type: str
    params: dict[str, Any]
    threshold: str
    severity: str
    enabled: bool
    created_by: UUID
    created_at: datetime


class QualityProfileExecuteRequest(BaseModel):
    asset_qualified_name: str = Field(..., min_length=3, max_length=256)
    records: list[dict[str, Any]] = Field(..., max_length=10000)
    rule_codes: list[str] | None = None


class QualityRunLogResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    asset_qualified_name: str
    engine_name: str
    total_rows: int
    rules_evaluated: int
    rules_passed: int
    overall_score: str
    status: str
    rule_results: list[dict[str, Any]]
    triggered_by: UUID
    trace_id: str
    created_at: datetime
