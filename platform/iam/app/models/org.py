"""Tenant membership and hierarchical organization tree models (PG16 FORCE RLS scoped)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantScopedMixin, TimestampMixin, utc_now


class IAMTenantMembership(Base, TenantScopedMixin):
    __tablename__ = "iam_tenant_memberships"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_iam_tenant_membership"),
        Index("ix_iam_tenant_memberships_status", "tenant_id", "status"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_users.id", ondelete="CASCADE"), nullable=False)
    employee_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")  # ACTIVE | SUSPENDED | REMOVED
    authz_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class IAMOrgUnit(Base, TenantScopedMixin, TimestampMixin):
    __tablename__ = "iam_org_units"
    __table_args__ = (
        UniqueConstraint("tenant_id", "org_code", name="uq_iam_org_code"),
        Index("ix_iam_org_units_parent", "tenant_id", "parent_id"),
        Index("ix_iam_org_units_path", "tenant_id", "org_path"),
    )

    parent_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("iam_org_units.id", ondelete="RESTRICT"), nullable=True
    )
    org_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    org_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default="DEPARTMENT"
    )  # GROUP | SUBSIDIARY | LEGAL_ENTITY | DEPARTMENT | COST_CENTER
    org_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    leader_user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("iam_users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")  # ACTIVE | ARCHIVED


class IAMUserOrgUnit(Base, TenantScopedMixin):
    __tablename__ = "iam_user_org_units"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "org_unit_id", name="uq_iam_user_org"),
        Index(
            "uq_iam_user_primary_org",
            "tenant_id",
            "user_id",
            unique=True,
            sqlite_where=text("is_primary = 1"),
            postgresql_where=text("is_primary IS TRUE"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("iam_users.id", ondelete="CASCADE"), nullable=False)
    org_unit_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("iam_org_units.id", ondelete="CASCADE"), nullable=False
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    position_title: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
