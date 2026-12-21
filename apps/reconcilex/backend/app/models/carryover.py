"""V1.1 Cross-period rollover ledger model (T+1 / cross-month suspense settlement)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.decimal_utils import ZERO_DECIMAL
from app.db.base import Base, JSONType, MoneyNumeric, TenantScopedMixin, TimestampMixin


class CrossPeriodCarryover(Base, TenantScopedMixin, TimestampMixin):
    __tablename__ = "cross_period_carryovers"
    __table_args__ = (
        Index(
            "uq_carryover_active_tx_scope",
            "tenant_id",
            "origin_tx_id",
            "pair_scope",
            unique=True,
            sqlite_where=text("status = 'OPEN_CARRYOVER'"),
            postgresql_where=text("status = 'OPEN_CARRYOVER'"),
        ),
        Index(
            "ix_carryovers_open_lookup",
            "tenant_id",
            "status",
            "waiting_data_source_id",
            "match_business_key",
        ),
        Index("ix_carryovers_settled_job", "tenant_id", "settled_job_id"),
        Index(
            "ix_carryovers_settled_match_id",
            "settled_match_id",
            sqlite_where=text("settled_match_id IS NOT NULL"),
            postgresql_where=text("settled_match_id IS NOT NULL"),
        ),
    )

    origin_job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    origin_exception_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("reconciliation_exceptions.id"), nullable=False
    )
    origin_resolution_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("exception_resolutions.id"), nullable=True
    )
    origin_batch_resolution_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("batch_resolutions.id"), nullable=True
    )
    rule_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_rules.id"), nullable=False)
    recon_scope: Mapped[str] = mapped_column(String(32), nullable=False)
    pair_scope: Mapped[str] = mapped_column(String(32), nullable=False)  # LEFT_RIGHT | LEFT_THIRD
    anchor_side: Mapped[str] = mapped_column(String(16), nullable=False)  # LEFT | RIGHT | THIRD
    waiting_side: Mapped[str] = mapped_column(String(16), nullable=False)  # LEFT | RIGHT | THIRD
    anchor_data_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    waiting_data_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    origin_tx_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("standardized_transactions.id"), nullable=False)
    match_business_key: Mapped[str] = mapped_column(String(128), nullable=False)
    match_parent_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    match_external_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CNY")
    expected_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    origin_biz_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_settle_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN_CARRYOVER")
    settled_job_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("reconciliation_jobs.id"), nullable=True
    )
    settled_match_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("reconciliation_matches.id"), nullable=True
    )
    settled_tx_ids: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    settled_amount: Mapped[Decimal | None] = mapped_column(MoneyNumeric, nullable=True)
    settled_diff_amount: Mapped[Decimal | None] = mapped_column(MoneyNumeric, nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
