"""V1.2 Automated Data Ingestion Connector models (SFTP / HTTP API / Signed Webhook)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, TenantScopedMixin, utc_now


class DataConnector(Base, TenantScopedMixin):
    __tablename__ = "data_connectors"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_data_connectors_tenant_name"),
        UniqueConstraint("tenant_id", "webhook_token", name="uq_data_connectors_tenant_webhook_token"),
        Index("ix_data_connectors_schedule", "tenant_id", "schedule_enabled", "is_active", "next_run_at"),
    )

    data_source_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_sources.id"), nullable=False)
    mapping_template_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("field_mapping_templates.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    connector_type: Mapped[str] = mapped_column(String(20), nullable=False)  # SFTP | HTTP_API | WEBHOOK
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    credentials_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    webhook_token: Mapped[str | None] = mapped_column(String(96), nullable=True)
    schedule_cron: Mapped[str | None] = mapped_column(String(64), nullable=True)
    schedule_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class ConnectorRun(Base, TenantScopedMixin):
    __tablename__ = "connector_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_connector_runs_idempotency"),
        Index("ix_connector_runs_connector_created", "tenant_id", "connector_id", "created_at"),
    )

    connector_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_connectors.id"), nullable=False)
    trigger_mode: Mapped[str] = mapped_column(String(20), nullable=False)  # SCHEDULED | MANUAL | WEBHOOK | RETRY
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    files_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    files_ingested: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    files_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    batches_created: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    checkpoint_before: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    checkpoint_after: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    triggered_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ConnectorCheckpoint(Base, TenantScopedMixin):
    __tablename__ = "connector_checkpoints"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connector_id",
            "cursor_type",
            "cursor_key",
            name="uq_connector_checkpoint_key",
        ),
        Index("ix_connector_checkpoints_lookup", "tenant_id", "connector_id", "cursor_type"),
    )

    connector_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("data_connectors.id"), nullable=False)
    cursor_type: Mapped[str] = mapped_column(String(24), nullable=False)  # SFTP_FILE | API_CURSOR | WEBHOOK_EVENT
    cursor_key: Mapped[str] = mapped_column(String(255), nullable=False)
    cursor_state: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    last_run_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("connector_runs.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
