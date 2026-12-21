"""ReconciliationRule, ReconciliationJob, ReconciliationMatch, and ReconciliationMatchItem models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.decimal_utils import ZERO_DECIMAL
from app.db.base import Base, JSONType, MoneyNumeric, TenantScopedMixin, utc_now


class ReconciliationRule(Base, TenantScopedMixin):
    __tablename__ = "reconciliation_rules"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # V1.0 supports ORDER_PAYMENT, ORDER_ERP, PAYMENT_ERP, and THREE_WAY
    recon_scope: Mapped[str] = mapped_column(String(32), nullable=False)
    left_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    right_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    third_source_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=True)
    amount_field: Mapped[str] = mapped_column(String(32), nullable=False, default="gross_amount")
    amount_tolerance: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    enable_1_to_n: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enable_n_to_1: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enable_subset_match: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cross_period_days: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    carryover_window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=31)
    match_key_config: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    status_compatibility_matrix: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ReconciliationJob(Base, TenantScopedMixin):
    __tablename__ = "reconciliation_jobs"
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key", name="uq_recon_jobs_idempotency"),)

    rule_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_rules.id"), nullable=False)
    rule_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    input_batch_ids: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    biz_date_start: Mapped[date] = mapped_column(Date, nullable=False)
    biz_date_end: Mapped[date] = mapped_column(Date, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    current_stage: Mapped[str] = mapped_column(String(32), nullable=False, default="INIT")
    left_total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    right_total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    left_total_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    right_total_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    matched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    exception_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unresolved_exception_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    net_diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    carryover_settled_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    carryover_settled_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ReconciliationMatch(Base, TenantScopedMixin):
    __tablename__ = "reconciliation_matches"
    __table_args__ = (Index("ix_recon_matches_job_status", "tenant_id", "job_id", "match_status"),)

    job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    match_relation: Mapped[str] = mapped_column(String(24), nullable=False)
    match_stage: Mapped[str] = mapped_column(String(24), nullable=False)
    match_status: Mapped[str] = mapped_column(String(32), nullable=False)
    match_key_value: Mapped[str] = mapped_column(String(128), nullable=False)
    left_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
    right_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
    diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ReconciliationMatchItem(Base, TenantScopedMixin):
    __tablename__ = "reconciliation_match_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "job_id", "transaction_id", "side", name="uq_match_items_tx_once"),
        Index("ix_recon_match_items_match_id", "match_id"),
    )

    job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    match_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_matches.id"), nullable=False)
    transaction_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("standardized_transactions.id"), nullable=False
    )
    side: Mapped[str] = mapped_column(String(16), nullable=False)  # LEFT | RIGHT | THIRD
    allocated_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
