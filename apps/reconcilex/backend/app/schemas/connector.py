from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DataConnectorCreate(BaseModel):
    data_source_id: UUID
    mapping_template_id: UUID
    name: str = Field(..., min_length=2, max_length=128)
    connector_type: Literal["SFTP", "HTTP_API", "WEBHOOK"]
    config_json: dict[str, Any] = Field(default_factory=dict)
    credentials: dict[str, Any] = Field(default_factory=dict)
    schedule_cron: str | None = Field(default=None, max_length=64)
    schedule_enabled: bool = False


class DataConnectorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    mapping_template_id: UUID | None = None
    config_json: dict[str, Any] | None = None
    credentials: dict[str, Any] | None = None
    rotate_webhook_secret: bool = False
    schedule_cron: str | None = Field(default=None, max_length=64)
    schedule_enabled: bool | None = None
    is_active: bool | None = None


class DataConnectorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    data_source_id: UUID
    mapping_template_id: UUID
    name: str
    connector_type: str
    config_json: dict[str, Any]
    credentials_summary: dict[str, Any] = Field(default_factory=dict)
    webhook_token: str | None = None
    webhook_ingest_path: str | None = None
    webhook_secret_once: str | None = None
    schedule_cron: str | None
    schedule_enabled: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_run_status: str | None
    is_active: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class ConnectorTriggerRequest(BaseModel):
    business_date_start: date | None = None
    business_date_end: date | None = None
    resume_from_run_id: UUID | None = None


class ConnectorTestResponse(BaseModel):
    ok: bool
    connector_type: str
    detail: dict[str, Any] = Field(default_factory=dict)


class ConnectorRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    connector_id: UUID
    trigger_mode: str
    idempotency_key: str
    status: str
    files_discovered: int
    files_ingested: int
    files_skipped: int
    batches_created: list[str] = Field(default_factory=list)
    checkpoint_before: dict[str, Any] | None = None
    checkpoint_after: dict[str, Any] | None = None
    error_message: str | None = None
    triggered_by: UUID | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class WebhookIngestReceipt(BaseModel):
    run_id: UUID
    batch_id: UUID
    event_id: str
    deduplicated: bool = False
    status: str
