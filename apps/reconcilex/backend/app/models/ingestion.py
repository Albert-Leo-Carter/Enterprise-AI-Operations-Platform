"""DataSource, FieldMappingTemplate, ImportBatch, and StandardizedTransaction models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.decimal_utils import ZERO_DECIMAL
from app.db.base import Base, JSONType, MoneyNumeric, TenantScopedMixin, utc_now


class DataSource(Base, TenantScopedMixin):
    __tablename__ = "data_sources"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_data_sources_tenant_code"),)

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    system_type: Mapped[str] = mapped_column(String(20), nullable=False)  # ORDER | PAYMENT | ERP
    ingest_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="FILE")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Shanghai")
    default_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CNY")
    connection_config_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class FieldMappingTemplate(Base, TenantScopedMixin):
    __tablename__ = "field_mapping_templates"

    data_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    file_format: Mapped[str] = mapped_column(String(20), nullable=False)  # CSV | XLSX | JSON
    header_row_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    column_mappings: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    status_mappings: Mapped[dict[str, str]] = mapped_column(JSONType, nullable=False, default=dict)
    sign_rules: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ImportBatch(Base, TenantScopedMixin):
    __tablename__ = "import_batches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_import_batches_idempotency"),
        Index("ix_import_batches_sha256", "tenant_id", "data_source_id", "file_sha256"),
        Index("ix_import_batches_archive_scan", "tenant_id", "status", "business_date_end"),
    )

    data_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    mapping_template_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("field_mapping_templates.id"), nullable=True
    )
    mapping_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    business_date_start: Mapped[date] = mapped_column(Date, nullable=False)
    business_date_end: Mapped[date] = mapped_column(Date, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    parquet_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="UPLOADED")
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    error_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    created_by: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class StandardizedTransaction(Base, TenantScopedMixin):
    __tablename__ = "standardized_transactions"
    __table_args__ = (
        Index("ix_std_tx_batch", "tenant_id", "batch_id", "system_type"),
        Index("ix_std_tx_bkey", "tenant_id", "business_key"),
        Index("ix_std_tx_pbkey", "tenant_id", "parent_business_key"),
        Index("ix_std_tx_extkey", "tenant_id", "external_ref_key"),
        Index("ix_std_tx_dedup", "tenant_id", "data_source_id", "dedup_hash"),
    )

    batch_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("import_batches.id"), nullable=False)
    data_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    system_type: Mapped[str] = mapped_column(String(20), nullable=False)  # ORDER | PAYMENT | ERP
    business_key: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_business_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    external_ref_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    trans_type: Mapped[str] = mapped_column(String(24), nullable=False)  # SALE | REFUND | FEE | ADJUSTMENT
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CNY")
    gross_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
    fee_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    net_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
    standard_status: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_status: Mapped[str] = mapped_column(String(64), nullable=False)
    biz_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    biz_date: Mapped[date] = mapped_column(Date, nullable=False)
    counterparty_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    dedup_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    duplicate_flag: Mapped[str] = mapped_column(String(24), nullable=False, default="NONE")
    raw_row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ImportRowError(Base, TenantScopedMixin):
    """Append-only persistence for ALL rejected rows during standardization (M7 auditability)."""

    __tablename__ = "import_row_errors"
    __table_args__ = (Index("ix_import_row_errors_batch", "tenant_id", "batch_id", "row_number"),)

    batch_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("import_batches.id"), nullable=False)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
