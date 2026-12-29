"""SQLAlchemy models for `data/governance/` (`data_classification_policies`, `data_masking_rules`, `data_share_policies`, `data_governance_audit_events`)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Index, JSON, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class ClassificationPolicy(Base):
    __tablename__ = "data_classification_policies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "policy_code", name="uq_data_cls_tenant_code"),
        Index("ix_data_cls_tenant_level", "tenant_id", "sensitivity_level", "enabled"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    policy_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    field_pattern: Mapped[str] = mapped_column(String(256), nullable=False)  # regex matched against field_name
    sensitivity_level: Mapped[str] = mapped_column(String(24), nullable=False)  # PUBLIC|INTERNAL|CONFIDENTIAL|RESTRICTED_PII
    pii_tag: Mapped[str] = mapped_column(String(32), nullable=False, default="NONE")
    default_masking_strategy: Mapped[str] = mapped_column(String(24), nullable=False, default="REDACT_PII")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class MaskingRule(Base):
    __tablename__ = "data_masking_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rule_code", name="uq_data_mask_tenant_code"),
        Index("ix_data_mask_tenant_field", "tenant_id", "target_field", "enabled"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    target_field: Mapped[str] = mapped_column(String(128), nullable=False)
    strategy: Mapped[str] = mapped_column(String(24), nullable=False)  # REDACT_PII | FULL_MASK | PARTIAL_MASK | HASH_SHA256
    exempt_roles_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class CrossTenantSharePolicy(Base):
    __tablename__ = "data_share_policies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "policy_code", name="uq_data_share_tenant_code"),
        Index("ix_data_share_tenant_target", "tenant_id", "target_tenant_id", "asset_qualified_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)  # owner tenant
    policy_code: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_qualified_name: Mapped[str] = mapped_column(String(256), nullable=False)
    target_tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    allowed_fields_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    require_masking: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    purpose: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")  # ACTIVE | REVOKED
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class GovernanceAuditEvent(Base):
    """Strictly Append-Only governance change & access evaluation audit trail (PG16 trigger protected)."""

    __tablename__ = "data_governance_audit_events"
    __table_args__ = (
        Index("ix_data_gov_audit_tenant_ts", "tenant_id", "event_type", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False, default="RECORDED")
    details_redacted_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
