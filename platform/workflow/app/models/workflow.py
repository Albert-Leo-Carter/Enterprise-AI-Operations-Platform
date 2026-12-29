"""SQLAlchemy ORM models for EAOP Group Common Workflow Engine (`eaop_workflow`)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class WFDefinition(Base):
    __tablename__ = "wf_definitions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "workflow_code", "version", name="uq_wf_def_tenant_code_ver"),
        Index("ix_wf_def_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workflow_code: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    engine_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="DAG")  # FSM | DAG
    source_app: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PUBLISHED")  # DRAFT|PUBLISHED|DEPRECATED
    nodes_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    edges_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    default_timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WFInstance(Base):
    __tablename__ = "wf_instances"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_wf_inst_tenant_idemp"),
        Index("ix_wf_inst_tenant_status", "tenant_id", "status"),
        Index("ix_wf_inst_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    definition_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("wf_definitions.id", ondelete="RESTRICT"), nullable=False
    )
    workflow_code: Mapped[str] = mapped_column(String(64), nullable=False)
    workflow_version: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    source_app: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    business_key: Mapped[str] = mapped_column(String(128), nullable=False)
    # 8-state FSM: DRAFT|PENDING|RUNNING|WAITING_APPROVAL|SUCCEEDED|REJECTED|CANCELLED|TIMEOUT
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    current_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    completed_nodes_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    waiting_approval_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fencing_token: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    timeout_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    started_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WFCheckpoint(Base):
    __tablename__ = "wf_checkpoints"
    __table_args__ = (
        UniqueConstraint("instance_id", "step_index", name="uq_wf_chk_inst_step"),
        Index("ix_wf_chk_tenant_inst", "tenant_id", "instance_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    instance_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("wf_instances.id", ondelete="CASCADE"), nullable=False
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status_at_checkpoint: Mapped[str] = mapped_column(String(24), nullable=False)
    fencing_token: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    state_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WFStateEvent(Base):
    """Strictly Append-Only workflow state transition audit ledger."""

    __tablename__ = "wf_state_events"
    __table_args__ = (
        Index("ix_wf_evt_tenant_inst", "tenant_id", "instance_id", "created_at"),
        Index("ix_wf_evt_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    instance_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("wf_instances.id", ondelete="RESTRICT"), nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    fencing_token: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    actor_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    payload_redacted: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
