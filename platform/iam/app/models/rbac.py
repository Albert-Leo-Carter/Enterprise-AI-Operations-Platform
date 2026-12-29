"""RBAC roles, role-permission mappings, user-role bindings, and static SoD policy models."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantScopedMixin, TimestampMixin, utc_now


class IAMRole(Base, TenantScopedMixin, TimestampMixin):
    __tablename__ = "iam_roles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_iam_roles_tenant_code"),
        Index("ix_iam_roles_tenant_app", "tenant_id", "app_code"),
    )

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    role_scope: Mapped[str] = mapped_column(
        String(20), nullable=False, default="TENANT"
    )  # PLATFORM | TENANT | APPLICATION
    app_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_human_assignable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")


class IAMRolePermission(Base, TenantScopedMixin):
    __tablename__ = "iam_role_permissions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "role_id", "permission_id", name="uq_iam_role_perm"),
        Index("ix_iam_role_permissions_role", "tenant_id", "role_id"),
    )

    role_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_roles.id", ondelete="CASCADE"), nullable=False)
    permission_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("iam_permissions.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class IAMUserRole(Base, TenantScopedMixin):
    __tablename__ = "iam_user_roles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "role_id", "org_scope_key", name="uq_iam_user_role_binding"),
        Index("ix_iam_user_roles_user", "tenant_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_users.id", ondelete="CASCADE"), nullable=False)
    role_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_roles.id", ondelete="CASCADE"), nullable=False)
    org_unit_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("iam_org_units.id", ondelete="CASCADE"), nullable=True
    )
    # Deterministic uniqueness key ("*" when org_unit_id is NULL, else str(org_unit_id))
    org_scope_key: Mapped[str] = mapped_column(String(36), nullable=False, default="*")
    data_scope: Mapped[str] = mapped_column(
        String(24), nullable=False, default="ALL_TENANT"
    )  # ALL_TENANT | ORG_AND_CHILDREN | ORG_ONLY | SELF_ONLY
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    granted_by: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    grant_source: Mapped[str] = mapped_column(String(32), nullable=False, default="MANUAL", server_default="MANUAL")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class IAMSodPolicy(Base, TenantScopedMixin):
    __tablename__ = "iam_sod_policies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_type", "left_code", "right_code", name="uq_iam_sod_policy"),
    )

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    rule_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # MUTUALLY_EXCLUSIVE_ROLES | MUTUALLY_EXCLUSIVE_PERMS
    left_code: Mapped[str] = mapped_column(String(128), nullable=False)
    right_code: Mapped[str] = mapped_column(String(128), nullable=False)
    enforcement: Mapped[str] = mapped_column(String(16), nullable=False, default="BLOCK")  # BLOCK | WARN
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
