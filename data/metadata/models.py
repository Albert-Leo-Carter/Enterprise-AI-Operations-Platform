"""SQLAlchemy models for `data/metadata/` (`data_assets`, `data_asset_fields`, `data_asset_versions`)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class DataAsset(Base):
    __tablename__ = "data_assets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "asset_qualified_name", name="uq_data_asset_tenant_qname"),
        Index("ix_data_asset_tenant_domain", "tenant_id", "domain", "pii_level"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    asset_qualified_name: Mapped[str] = mapped_column(String(256), nullable=False)  # e.g. eaop_finance.public.orders
    database_name: Mapped[str] = mapped_column(String(128), nullable=False)
    schema_name: Mapped[str] = mapped_column(String(128), nullable=False, default="public")
    table_name: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(24), nullable=False, default="TABLE")  # TABLE | VIEW | DATASET
    domain: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    business_owner: Mapped[str] = mapped_column(String(128), nullable=False)
    pii_level: Mapped[str] = mapped_column(String(24), nullable=False, default="INTERNAL")  # PUBLIC|INTERNAL|CONFIDENTIAL|RESTRICTED_PII
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DataAssetField(Base):
    __tablename__ = "data_asset_fields"
    __table_args__ = (
        UniqueConstraint("asset_id", "field_name", name="uq_data_field_asset_name"),
        Index("ix_data_field_tenant_pii", "tenant_id", "pii_tag", "sensitivity_level"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String(128), nullable=False)
    data_type: Mapped[str] = mapped_column(String(64), nullable=False)
    nullable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_primary_key: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pii_tag: Mapped[str] = mapped_column(String(32), nullable=False, default="NONE")  # NONE|PHONE|EMAIL|ID_CARD|BANK_CARD|NAME|ADDRESS
    sensitivity_level: Mapped[str] = mapped_column(String(24), nullable=False, default="INTERNAL")
    description: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DataAssetVersion(Base):
    __tablename__ = "data_asset_versions"
    __table_args__ = (
        UniqueConstraint("asset_id", "version_number", name="uq_data_asset_ver_num"),
        Index("ix_data_asset_ver_tenant", "tenant_id", "asset_id", "version_number"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    asset_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    change_summary: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    schema_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    changed_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
