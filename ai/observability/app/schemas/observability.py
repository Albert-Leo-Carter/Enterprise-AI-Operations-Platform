"""Pydantic v2 request/response schemas for EAOP Phase 3 M7 AI Observability."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

SourceModule = Literal[
    "model_gateway",
    "agent_engine",
    "orchestration",
    "rag_engine",
    "memory",
    "tool_registry",
    "observability",
]
SpanStatus = Literal["OK", "ERROR", "TIMEOUT", "CANCELLED"]
AlertMetricType = Literal[
    "LATENCY_P95_MS",
    "LATENCY_P99_MS",
    "ERROR_RATE_PCT",
    "DAILY_COST_DECIMAL",
    "HALLUCINATION_RATE_PCT",
]
AlertSeverity = Literal["INFO", "WARNING", "CRITICAL"]


class TraceSpanIngestRequest(BaseModel):
    trace_id: str = Field(..., min_length=4, max_length=64)
    span_id: str | None = Field(default=None, max_length=64)
    parent_span_id: str | None = Field(default=None, max_length=64)
    source_module: SourceModule
    operation_name: str = Field(..., min_length=1, max_length=128)
    status: SpanStatus = "OK"
    application_id: str = Field(default="eaop_console", max_length=64)
    model_code: str | None = Field(default=None, max_length=96)
    provider_code: str | None = Field(default=None, max_length=64)
    agent_code: str | None = Field(default=None, max_length=96)
    latency_ms: int = Field(default=0, ge=0, le=3_600_000)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    input_cost: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0"))
    output_cost: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0"))
    total_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency: str = Field(default="USD", min_length=3, max_length=8)
    hallucination_score: float | None = Field(default=None, ge=0.0, le=1.0)
    attributes: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = Field(default=None, max_length=1024)
    started_at: datetime | None = None
    ended_at: datetime | None = None


class AlertRuleCreateRequest(BaseModel):
    rule_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    name: str = Field(..., min_length=2, max_length=128)
    description: str = Field(default="", max_length=1024)
    metric_type: AlertMetricType
    source_module: SourceModule | None = None
    threshold_value: Decimal = Field(..., ge=Decimal("0"))
    currency: str | None = Field(default=None, min_length=3, max_length=8)
    window_minutes: int = Field(default=60, ge=1, le=10080)
    severity: AlertSeverity = "WARNING"
    cooldown_seconds: int = Field(default=300, ge=1, le=86400)
    webhook_url: str | None = Field(default=None, max_length=512)
    enabled: bool = True


class AlertRuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    description: str | None = Field(default=None, max_length=1024)
    threshold_value: Decimal | None = Field(default=None, ge=Decimal("0"))
    window_minutes: int | None = Field(default=None, ge=1, le=10080)
    severity: AlertSeverity | None = None
    cooldown_seconds: int | None = Field(default=None, ge=1, le=86400)
    webhook_url: str | None = Field(default=None, max_length=512)
    enabled: bool | None = None


class GoldenCaseInput(BaseModel):
    input: str = Field(..., min_length=1, max_length=4000)
    expected_output: str = Field(..., min_length=1, max_length=4000)
    reference_context: str = Field(default="", max_length=4000)
    expected_keywords: list[str] = Field(default_factory=list)


class EvalDatasetCreateRequest(BaseModel):
    dataset_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    name: str = Field(..., min_length=2, max_length=128)
    description: str = Field(default="", max_length=1024)
    domain: str = Field(default="general", max_length=64)
    version: str = Field(default="v1", max_length=32)
    cases: list[GoldenCaseInput] = Field(..., min_length=1, max_length=200)


class EvalCaseObservation(BaseModel):
    case_index: int = Field(..., ge=0)
    actual_output: str = Field(..., max_length=4000)
    latency_ms: int = Field(default=120, ge=0, le=3_600_000)
    tokens: int = Field(default=100, ge=0)
    cost_decimal: Decimal = Field(default=Decimal("0.000100"), ge=Decimal("0"))


class EvalRunCreateRequest(BaseModel):
    dataset_id: UUID
    target_module: SourceModule = "rag_engine"
    model_code: str = Field(..., min_length=1, max_length=96)
    agent_code: str | None = Field(default=None, max_length=96)
    currency: str = Field(default="USD", min_length=3, max_length=8)
    pass_threshold: float = Field(default=0.6, ge=0.0, le=1.0)
    observations: list[EvalCaseObservation] = Field(default_factory=list)
