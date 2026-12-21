"""ReconciliationException, AiAnalysisRun, ExceptionResolution, and ApprovalRecord models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.decimal_utils import ZERO_DECIMAL
from app.db.base import Base, JSONType, MoneyNumeric, TenantScopedMixin, TimestampMixin, utc_now


class ReconciliationException(Base, TenantScopedMixin, TimestampMixin):
    __tablename__ = "reconciliation_exceptions"
    __table_args__ = (
        Index("ix_recon_exc_filter", "tenant_id", "job_id", "status", "exception_type"),
        Index(
            "ix_recon_exceptions_match_id",
            "match_id",
            sqlite_where=text("match_id IS NOT NULL"),
            postgresql_where=text("match_id IS NOT NULL"),
        ),
    )

    job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    match_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("reconciliation_matches.id"), nullable=True)
    exception_type: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    primary_business_key: Mapped[str] = mapped_column(String(128), nullable=False)
    related_tx_ids: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    expected_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    actual_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    diff_detail: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    assigned_to: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class AiAnalysisRun(Base, TenantScopedMixin):
    __tablename__ = "ai_analysis_runs"

    exception_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_exceptions.id"), nullable=False)
    langgraph_thread_id: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    root_cause_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    root_cause_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_chain: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    suggested_actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    guardrail_report: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    token_usage: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ExceptionResolution(Base, TenantScopedMixin):
    __tablename__ = "exception_resolutions"

    exception_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_exceptions.id"), nullable=False)
    ai_analysis_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("ai_analysis_runs.id"), nullable=True)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    adjustment_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    attachments: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    required_approval_levels: Mapped[int] = mapped_column(Integer, nullable=False)
    current_approval_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_APPROVAL")
    proposer_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ApprovalRecord(Base, TenantScopedMixin):
    __tablename__ = "approval_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "resolution_id", "approval_level", name="uq_approval_level_once"),
        UniqueConstraint("tenant_id", "resolution_id", "approver_id", name="uq_approval_distinct_approver"),
    )

    resolution_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("exception_resolutions.id"), nullable=False)
    approval_level: Mapped[int] = mapped_column(Integer, nullable=False)
    approver_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)  # APPROVED | REJECTED
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
