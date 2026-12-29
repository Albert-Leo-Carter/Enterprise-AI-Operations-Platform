"""SQLAlchemy models for `data/quality/` (`data_quality_rules`, `data_quality_run_logs`)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Index, Integer, JSON, Numeric, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class QualityRule(Base):
    __tablename__ = "data_quality_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_code", name="uq_data_qr_tenant_code"),
        Index("ix_data_qr_tenant_asset", "tenant_id", "asset_qualified_name", "enabled"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_qualified_name: Mapped[str] = mapped_column(String(256), nullable=False)
    field_name: Mapped[str] = mapped_column(String(128), nullable=False)
    # COMPLETENESS | UNIQUENESS | RANGE | REGEX | DECIMAL_PRECISION
    rule_type: Mapped[str] = mapped_column(String(32), nullable=False)
    params_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    threshold: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("1.000000"))
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="ERROR")  # WARN | ERROR | CRITICAL
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class QualityRunLog(Base):
    """Strictly Append-Only data quality execution run log (PG16 trigger protected)."""

    __tablename__ = "data_quality_run_logs"
    __table_args__ = (
        Index("ix_data_qrun_tenant_asset_ts", "tenant_id", "asset_qualified_name", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    asset_qualified_name: Mapped[str] = mapped_column(String(256), nullable=False)
    engine_name: Mapped[str] = mapped_column(String(32), nullable=False, default="duckdb")
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rules_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rules_passed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overall_score: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PASSED")  # PASSED | FAILED | WARN
    rule_results_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    triggered_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
