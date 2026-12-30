"""Pydantic schemas for Domain 2: Industrial Telemetry & Anomaly Alerts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

MetricType = Literal["TEMPERATURE", "VIBRATION", "CURRENT", "OEE", "PRESSURE", "RPM"]
ComparisonOp = Literal["GT", "GTE", "LT", "LTE"]
AlertSeverity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class TelemetryRuleCreateRequest(BaseModel):
    rule_code: str = Field(..., min_length=2, max_length=64)
    rule_name: str = Field(..., min_length=2, max_length=160)
    metric_type: MetricType
    equipment_id: UUID | None = None
    asset_type: str | None = Field(default=None, max_length=48)
    comparison_op: ComparisonOp = "GT"
    warning_threshold: Decimal | None = None
    critical_threshold: Decimal | None = None
    drift_pct_threshold: Decimal | None = Field(default=None, gt=Decimal("0"))
    severity: AlertSeverity = "HIGH"


class TelemetryIngestRequest(BaseModel):
    equipment_id: UUID
    metric_type: MetricType
    metric_value: Decimal
    unit: str = Field(default="", max_length=24)
    baseline_value: Decimal | None = None
    recorded_at: datetime | None = None
    idempotency_key: str | None = Field(default=None, min_length=4, max_length=128)


class AlertActionRequest(BaseModel):
    notes: str = Field(default="", max_length=512)
