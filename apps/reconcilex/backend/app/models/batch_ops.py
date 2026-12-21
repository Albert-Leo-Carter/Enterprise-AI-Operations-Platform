"""V1.1 Exception clustering, cluster AI attribution, batch resolution, and batch approval models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.decimal_utils import ZERO_DECIMAL
from app.db.base import Base, JSONType, MoneyNumeric, TenantScopedMixin, TimestampMixin, utc_now


class ExceptionCluster(Base, TenantScopedMixin, TimestampMixin):
    __tablename__ = "exception_clusters"
    __table_args__ = (
        UniqueConstraint("tenant_id", "job_id", "cluster_key", name="uq_exc_cluster_job_key"),
        Index("ix_exc_cluster_job_status", "tenant_id", "job_id", "status"),
    )

    job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    cluster_key: Mapped[str] = mapped_column(String(64), nullable=False)
    cluster_label: Mapped[str] = mapped_column(String(255), nullable=False)
    exception_type: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    diff_direction: Mapped[str] = mapped_column(String(16), nullable=False)  # POS | NEG | ZERO
    system_pattern: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CNY")
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_abs_diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    net_diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    sample_exception_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ExceptionClusterMember(Base, TenantScopedMixin):
    __tablename__ = "exception_cluster_members"
    __table_args__ = (
        UniqueConstraint("tenant_id", "cluster_id", "exception_id", name="uq_cluster_member_once"),
        Index("ix_cluster_member_exc", "tenant_id", "exception_id"),
    )

    job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    cluster_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("exception_clusters.id"), nullable=False)
    exception_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_exceptions.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AiClusterRun(Base, TenantScopedMixin):
    __tablename__ = "ai_cluster_runs"
    __table_args__ = (Index("ix_ai_cluster_runs_cluster", "tenant_id", "cluster_id"),)

    job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    cluster_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("exception_clusters.id"), nullable=True)
    langgraph_thread_id: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    sampled_exception_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    target_exception_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_abs_diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    root_cause_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    root_cause_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_chain: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    suggested_actions: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    guardrail_report: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    token_usage: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class BatchResolution(Base, TenantScopedMixin, TimestampMixin):
    __tablename__ = "batch_resolutions"
    __table_args__ = (Index("ix_batch_resolutions_status", "tenant_id", "status"),)

    job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    cluster_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("exception_clusters.id"), nullable=True)
    ai_cluster_run_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("ai_cluster_runs.id"), nullable=True)
    exception_type: Mapped[str] = mapped_column(String(32), nullable=False)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    adjustment_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_abs_diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    total_adjustment_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    attachments: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)
    required_approval_levels: Mapped[int] = mapped_column(Integer, nullable=False)
    current_approval_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_APPROVAL")
    proposer_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class BatchResolutionItem(Base, TenantScopedMixin):
    __tablename__ = "batch_resolution_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "batch_resolution_id", "exception_id", name="uq_batch_res_item_once"),
        Index("ix_batch_res_item_exc", "tenant_id", "exception_id"),
    )

    batch_resolution_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("batch_resolutions.id"), nullable=False)
    exception_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_exceptions.id"), nullable=False)
    before_diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
    adjustment_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    verify_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class BatchApprovalRecord(Base, TenantScopedMixin):
    """Append-only approval ledger for BatchResolution decisions."""

    __tablename__ = "batch_approval_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "batch_resolution_id", "approval_level", name="uq_batch_approval_level_once"),
        UniqueConstraint(
            "tenant_id", "batch_resolution_id", "approver_id", name="uq_batch_approval_distinct_approver"
        ),
    )

    batch_resolution_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("batch_resolutions.id"), nullable=False)
    approval_level: Mapped[int] = mapped_column(Integer, nullable=False)
    approver_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)  # APPROVED | REJECTED
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
