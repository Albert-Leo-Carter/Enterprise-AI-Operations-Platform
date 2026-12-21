"""V1.2.1 Cold Parquet archive ledger model (ZSTD archival + DuckDB exact verification)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.decimal_utils import ZERO_DECIMAL
from app.db.base import Base, MoneyNumeric, TenantScopedMixin, TimestampMixin


class ColdArchiveRecord(Base, TenantScopedMixin, TimestampMixin):
    __tablename__ = "cold_archive_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "batch_id", name="uq_cold_archive_tenant_batch"),
        Index(
            "ix_cold_archive_records_status_date",
            "tenant_id",
            "status",
            "business_date_end",
        ),
    )

    batch_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("import_batches.id"), nullable=False)
    data_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    archive_backend: Mapped[str] = mapped_column(String(20), nullable=False, default="LOCAL_COLD")
    archive_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    compression_codec: Mapped[str] = mapped_column(String(16), nullable=False, default="zstd")
    source_file_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    archived_file_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False, default=ZERO_DECIMAL)
    archive_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    business_date_start: Mapped[date] = mapped_column(Date, nullable=False)
    business_date_end: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ARCHIVING")  # ARCHIVING | VERIFIED | FAILED
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hot_source_pruned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    triggered_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
