"""Refresh token session & family rotation tracking model (PG16 FORCE RLS scoped)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, INETType, TenantScopedMixin, utc_now


class IAMRefreshSession(Base, TenantScopedMixin):
    __tablename__ = "iam_refresh_sessions"
    __table_args__ = (
        Index("ix_iam_refresh_sessions_user", "tenant_id", "user_id", "status"),
        Index("ix_iam_refresh_sessions_family", "tenant_id", "token_family_id"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_users.id", ondelete="CASCADE"), nullable=False)
    token_family_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    parent_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")  # ACTIVE | ROTATED | REVOKED
    device_info: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_ip: Mapped[str | None] = mapped_column(INETType, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
