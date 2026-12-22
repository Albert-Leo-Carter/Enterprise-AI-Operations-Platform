"""Immutable Append-Only login logs and IAM security audit logs (PG16 FORCE RLS + DB triggers)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, INETType, JSONType, TenantScopedMixin, utc_now


class IAMLoginLog(Base, TenantScopedMixin):
    __tablename__ = "iam_login_logs"
    __table_args__ = (
        Index("ix_iam_login_logs_tenant_created", "tenant_id", "created_at"),
        Index("ix_iam_login_logs_user_created", "user_id", "created_at"),
        Index("ix_iam_login_logs_ip_created", "client_ip", "created_at"),
    )

    user_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    login_identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # LOGIN_SUCCESS | LOGIN_FAILED | TOKEN_REFRESH | TOKEN_REUSE_ALERT | LOGOUT | TENANT_SWITCH | SESSION_REVOKED
    failure_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    session_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    client_ip: Mapped[str | None] = mapped_column(INETType, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class IAMAuditLog(Base, TenantScopedMixin):
    __tablename__ = "iam_audit_logs"
    __table_args__ = (
        Index("ix_iam_audit_logs_tenant_created", "tenant_id", "created_at"),
        Index("ix_iam_audit_logs_resource", "tenant_id", "resource_type", "resource_id"),
    )

    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)  # USER | SYSTEM | SERVICE
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    client_ip: Mapped[str | None] = mapped_column(INETType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
