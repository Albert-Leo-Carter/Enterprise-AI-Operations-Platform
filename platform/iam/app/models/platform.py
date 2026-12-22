"""Platform-level control models: Applications, SigningKeys, Tenants, TenantApplications, Permissions, and Users."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.uuid_utils import generate_uuid7
from app.db.base import Base, JSONType, TimestampMixin, utc_now


class IAMApplication(Base, TimestampMixin):
    __tablename__ = "iam_applications"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=generate_uuid7)
    app_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_type: Mapped[str] = mapped_column(String(24), nullable=False, default="FIRST_PARTY")
    callback_urls: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")


class IAMSigningKey(Base):
    __tablename__ = "iam_signing_keys"
    __table_args__ = (Index("ix_iam_signing_keys_status", "status"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=generate_uuid7)
    kid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    algorithm: Mapped[str] = mapped_column(String(16), nullable=False, default="RS256")
    public_jwk: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    encrypted_private_pem: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")  # ACTIVE | VERIFY_ONLY | RETIRED
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    retire_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class IAMTenant(Base, TimestampMixin):
    __tablename__ = "iam_tenants"
    __table_args__ = (
        Index("ix_iam_tenants_status", "status"),
        Index("ix_iam_tenants_parent", "parent_tenant_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=generate_uuid7)
    tenant_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    # PLATFORM | GROUP_HQ | SUBSIDIARY
    tenant_type: Mapped[str] = mapped_column(String(24), nullable=False, default="SUBSIDIARY")
    parent_tenant_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("iam_tenants.id", ondelete="RESTRICT"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    is_system_tenant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    security_policy: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        nullable=False,
        default=lambda: {
            "password_min_length": 8,
            "password_require_upper": True,
            "password_require_lower": True,
            "password_require_digit": True,
            "password_require_special": False,
            "access_token_expire_minutes": 15,
            "refresh_token_expire_days": 7,
            "login_max_attempts": 5,
            "account_lock_minutes": 15,
        },
    )


class IAMTenantApplication(Base):
    __tablename__ = "iam_tenant_applications"
    __table_args__ = (UniqueConstraint("tenant_id", "app_id", name="uq_iam_tenant_app"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    app_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_applications.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")
    app_config: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class IAMPermission(Base):
    __tablename__ = "iam_permissions"
    __table_args__ = (Index("ix_iam_permissions_app_res", "app_id", "resource"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=generate_uuid7)
    app_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_applications.id", ondelete="CASCADE"), nullable=False)
    code: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    resource: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class IAMUser(Base, TimestampMixin):
    __tablename__ = "iam_users"
    __table_args__ = (Index("ix_iam_users_home_tenant", "home_tenant_id"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=generate_uuid7)
    username: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    identity_type: Mapped[str] = mapped_column(String(24), nullable=False, default="HUMAN")
    home_tenant_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("iam_tenants.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")  # ACTIVE | LOCKED | DISABLED
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
