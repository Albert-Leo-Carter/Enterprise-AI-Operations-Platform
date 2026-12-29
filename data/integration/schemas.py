"""Pydantic v2 schemas for `data/integration/`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ConnectorCreateRequest(BaseModel):
    connector_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    name: str = Field(..., min_length=2, max_length=128)
    connector_type: Literal["SFTP", "HTTP", "DB"]
    endpoint_url: str = Field(..., min_length=3, max_length=512)
    sftp_host_key_fingerprint: str | None = Field(default=None, max_length=128)
    db_driver: str | None = Field(default=None, max_length=32)
    config: dict[str, Any] = Field(default_factory=dict)
    credentials: dict[str, Any] | None = Field(default=None)


class ConnectorResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    connector_code: str
    name: str
    connector_type: str
    endpoint_url: str
    sftp_host_key_fingerprint: str | None
    db_driver: str | None
    config: dict[str, Any]
    has_credentials: bool
    enabled: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class SyncExecuteRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    presented_sftp_fingerprint: str | None = Field(default=None, max_length=128)
    http_method: Literal["GET", "POST"] = "GET"
    request_params: dict[str, Any] = Field(default_factory=dict)
    sample_records: list[dict[str, Any]] | None = Field(default=None)


class SyncJobRunResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    connector_id: UUID
    idempotency_key: str
    status: str
    records_fetched: int
    records_loaded: int
    checksum_sha256: str
    http_status_code: int | None
    error_message: str | None
    trace_id: str
    triggered_by: UUID
    started_at: datetime
    completed_at: datetime | None
    created_at: datetime
    idempotent_replay: bool = False
