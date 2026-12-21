"""ReverificationRun, AuditLog, and TaskCheckpoint models."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, INETType, JSONType, MoneyNumeric, TenantScopedMixin, utc_now


class ReverificationRun(Base, TenantScopedMixin):
    __tablename__ = "reverification_runs"

    job_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("reconciliation_jobs.id"), nullable=False)
    exception_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("reconciliation_exceptions.id"), nullable=True
    )
    resolution_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("exception_resolutions.id"), nullable=True
    )
    before_diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
    after_diff_amount: Mapped[Decimal] = mapped_column(MoneyNumeric, nullable=False)
    verify_result: Mapped[str] = mapped_column(String(16), nullable=False)  # PASSED | FAILED
    verify_detail: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    triggered_by: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AuditLog(Base, TenantScopedMixin):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_tenant_created", "tenant_id", "created_at"),)

    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)  # USER | SYSTEM | AI_AGENT
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_ip: Mapped[str | None] = mapped_column(INETType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class TaskCheckpoint(Base, TenantScopedMixin):
    __tablename__ = "task_checkpoints"
    __table_args__ = (Index("ix_task_checkpoints_biz", "tenant_id", "task_type", "business_id"),)

    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    business_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    celery_task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    stage_status: Mapped[str] = mapped_column(String(24), nullable=False)
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkpoint_payload: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
