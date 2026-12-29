"""SQLAlchemy 2.0 models for EAOP Phase 3 M7 Unified AI Observability Engine (`eaop_ai`)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class AIObsTraceSpan(Base):
    """Append-Only distributed trace span unified across M3/M4/M5/M6 modules."""

    __tablename__ = "ai_obs_trace_spans"
    __table_args__ = (
        Index("ix_ai_obs_spans_tenant_created", "tenant_id", "created_at"),
        Index("ix_ai_obs_spans_tenant_trace", "tenant_id", "trace_id"),
        Index("ix_ai_obs_spans_module_status", "tenant_id", "source_module", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    span_id: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_span_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_module: Mapped[str] = mapped_column(String(32), nullable=False)
    operation_name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OK")
    application_id: Mapped[str] = mapped_column(String(64), nullable=False, default="eaop_console")
    model_code: Mapped[str | None] = mapped_column(String(96), nullable=True)
    provider_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent_code: Mapped[str | None] = mapped_column(String(96), nullable=True)
    user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_decimal: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    hallucination_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    attributes_redacted: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_message_redacted: Mapped[str | None] = mapped_column(String(512), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIObsCostLedger(Base):
    """Append-Only multi-currency Decimal(18, 6) Token & Cost ledger across M3/M4/M5/M6."""

    __tablename__ = "ai_obs_cost_ledger"
    __table_args__ = (
        Index("ix_ai_obs_ledger_tenant_date_curr", "tenant_id", "billing_date", "currency"),
        Index("ix_ai_obs_ledger_tenant_module", "tenant_id", "source_module", "model_code"),
        Index("ix_ai_obs_ledger_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    span_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_module: Mapped[str] = mapped_column(String(32), nullable=False)
    application_id: Mapped[str] = mapped_column(String(64), nullable=False, default="eaop_console")
    model_code: Mapped[str] = mapped_column(String(96), nullable=False, default="unknown")
    provider_code: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    agent_code: Mapped[str | None] = mapped_column(String(96), nullable=True)
    user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    output_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    total_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    billing_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIObsAlertRule(Base):
    """Configurable latency, error rate, cost, and hallucination alert rules."""

    __tablename__ = "ai_obs_alert_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_code", name="uq_ai_obs_alert_rule_code"),
        Index("ix_ai_obs_alert_rules_tenant_enabled", "tenant_id", "enabled"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    metric_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_module: Mapped[str | None] = mapped_column(String(32), nullable=True)
    threshold_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    window_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="WARNING")
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    webhook_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class AIObsAlertEvent(Base):
    """Append-Only immutable alert trigger & audit log."""

    __tablename__ = "ai_obs_alert_events"
    __table_args__ = (
        Index("ix_ai_obs_alert_events_tenant_created", "tenant_id", "created_at"),
        Index("ix_ai_obs_alert_events_rule", "tenant_id", "rule_code"),
        Index("ix_ai_obs_alert_events_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rule_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_obs_alert_rules.id", ondelete="SET NULL"), nullable=True
    )
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    metric_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_module: Mapped[str | None] = mapped_column(String(32), nullable=True)
    observed_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    threshold_value: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="TRIGGERED")
    summary_redacted: Mapped[str] = mapped_column(String(512), nullable=False)
    details_redacted: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    triggered_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AIObsEvalDataset(Base):
    """Golden Dataset definitions for AI quality and hallucination benchmarking."""

    __tablename__ = "ai_obs_eval_datasets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "dataset_code", "version", name="uq_ai_obs_eval_dataset_ver"),
        Index("ix_ai_obs_eval_datasets_tenant", "tenant_id", "domain"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    dataset_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    domain: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    cases_redacted: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    case_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class AIObsEvalRun(Base):
    """Golden Dataset evaluation benchmark run summary."""

    __tablename__ = "ai_obs_eval_runs"
    __table_args__ = (
        Index("ix_ai_obs_eval_runs_tenant_created", "tenant_id", "created_at"),
        Index("ix_ai_obs_eval_runs_dataset", "tenant_id", "dataset_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    dataset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_obs_eval_datasets.id", ondelete="CASCADE"), nullable=False
    )
    dataset_code: Mapped[str] = mapped_column(String(64), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_module: Mapped[str] = mapped_column(String(32), nullable=False)
    model_code: Mapped[str] = mapped_column(String(96), nullable=False)
    agent_code: Mapped[str | None] = mapped_column(String(96), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="COMPLETED")
    total_cases: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passed_cases: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accuracy_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    faithfulness_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    hallucination_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    avg_latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    p95_latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    triggered_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AIObsEvalCaseResult(Base):
    """Per-case scoring breakdown for a Golden Dataset evaluation run."""

    __tablename__ = "ai_obs_eval_case_results"
    __table_args__ = (Index("ix_ai_obs_eval_cases_run", "tenant_id", "eval_run_id", "case_index"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    eval_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_obs_eval_runs.id", ondelete="CASCADE"), nullable=False
    )
    case_index: Mapped[int] = mapped_column(Integer, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    hallucination_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_decimal: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    input_preview_redacted: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    expected_preview_redacted: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    actual_preview_redacted: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    rationale_redacted: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
