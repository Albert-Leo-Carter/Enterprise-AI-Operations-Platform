"""Pydantic schemas for V1.2.1 cold Parquet archive governance API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class ColdArchiveRunRequest(BaseModel):
    batch_id: UUID | None = None
    retention_days: int | None = Field(default=None, ge=0, le=3650)
    dry_run: bool = False
    prune_hot_files: bool | None = None
    limit: int = Field(default=50, ge=1, le=200)


class ColdArchiveRecordResponse(BaseModel):
    id: UUID
    batch_id: UUID
    data_source_id: UUID
    archive_backend: str
    archive_uri: str
    compression_codec: str
    source_file_bytes: int
    archived_file_bytes: int
    saved_bytes: int
    compression_ratio: float
    row_count: int
    total_amount: str
    archive_sha256: str
    business_date_start: date
    business_date_end: date
    status: str
    verified_at: datetime | None = None
    hot_source_pruned: bool
    error_message: str | None = None
    triggered_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class ColdArchiveListResponse(BaseModel):
    items: list[ColdArchiveRecordResponse]
    total: int
    verified_count: int
    total_source_bytes: int
    total_archived_bytes: int
    total_saved_bytes: int


class ColdArchiveRunResponse(BaseModel):
    dry_run: bool
    scanned: int
    archived: int
    skipped: int
    failed: int
    details: list[dict[str, Any]]


class ColdArchiveVerifyResponse(BaseModel):
    archive_id: UUID
    batch_id: UUID
    verified: bool
    sha256_match: bool
    row_count_match: bool
    amount_exact_zero: bool
    expected_amount: str
    actual_amount: str
    diff_amount: str
    verified_at: datetime


class OpsArchivePolicySnapshot(BaseModel):
    enabled: bool
    retention_days: int
    zstd_level: int
    prune_hot_files_default: bool
    backend: str


class OpsTenantArchiveSummary(BaseModel):
    total_records: int
    verified_count: int
    failed_count: int
    completed_batches_total: int
    unarchived_completed_batches: int
    total_source_bytes: int
    total_archived_bytes: int
    total_saved_bytes: int
    compression_ratio: float


class OpsHealthSnapshotResponse(BaseModel):
    service: str
    version: str
    app_env: str
    overall_status: str  # healthy | degraded
    database: str  # ok | error
    redis: str  # ok | error | optional_offline
    metrics_external_isolated: bool
    db_pool: dict[str, int]
    celery_queues: dict[str, int]
    cold_archive_policy: OpsArchivePolicySnapshot
    tenant_archive_summary: OpsTenantArchiveSummary
    checked_at: datetime

