"""SQLAlchemy ORM models for EAOP Multi-Agent Orchestration (6 PG16 FORCE RLS tables).

All 6 tables reside in shared logical DB `eaop_ai` with isolated Alembic table `alembic_version_orch`.
`orch_a2a_messages` and `orch_run_events` are protected by PostgreSQL BEFORE UPDATE OR DELETE triggers.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class OrchWorkflowDefinition(Base):
    __tablename__ = "orch_workflow_definitions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "workflow_code", name="uq_orch_wf_tenant_code"),
        Index("ix_orch_wf_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    application_id: Mapped[str] = mapped_column(String(64), nullable=False, default="eaop_console")
    workflow_code: Mapped[str] = mapped_column(String(64), nullable=False)
    workflow_name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    pattern: Mapped[str] = mapped_column(String(32), nullable=False, default="DAG_PIPELINE")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    graph_spec: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    model_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    policy_permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    budget_limit_decimal: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    budget_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    max_handoffs: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    max_replans: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    max_wall_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    require_plan_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class OrchRun(Base):
    __tablename__ = "orch_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_orch_runs_tenant_idem"),
        Index("ix_orch_runs_tenant_status", "tenant_id", "status", "created_at"),
        Index("ix_orch_runs_wf_created", "tenant_id", "workflow_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workflow_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orch_workflow_definitions.id", ondelete="CASCADE"), nullable=False
    )
    workflow_code: Mapped[str] = mapped_column(String(64), nullable=False)
    workflow_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    pattern: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    application_id: Mapped[str] = mapped_column(String(64), nullable=False, default="eaop_console")
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    waiting_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    waiting_approval_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    goal: Mapped[str] = mapped_column(Text, nullable=False, default="")
    input_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    plan_steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    completed_node_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    node_outputs: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    final_output: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    current_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    current_checkpoint_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    handoff_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_handoffs: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    replan_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_replans: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    max_wall_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    worker_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    fencing_token: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    budget_limit_decimal: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    budget_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    planner_cost_decimal: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    subtask_cost_decimal: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    total_cost_decimal: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    cost_by_currency: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_readonly_session: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    plan_approval_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NONE")
    plan_requested_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    plan_reviewed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    plan_review_comment: Mapped[str | None] = mapped_column(String(512), nullable=True)
    plan_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class OrchSubtaskLink(Base):
    __tablename__ = "orch_subtask_links"
    __table_args__ = (
        UniqueConstraint("tenant_id", "orch_run_id", "node_id", "attempt", name="uq_orch_subtasks_run_node_att"),
        Index("ix_orch_subtasks_tenant_run", "tenant_id", "orch_run_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    orch_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orch_runs.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    node_label: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    target_agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_agent_code: Mapped[str] = mapped_column(String(64), nullable=False)
    target_agent_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    m4_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    effective_permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    input_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    m4_approval_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cost_decimal: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class OrchCheckpoint(Base):
    __tablename__ = "orch_checkpoints"
    __table_args__ = (
        UniqueConstraint("tenant_id", "thread_id", "checkpoint_ns", "checkpoint_id", name="uq_orch_chk_thread_id"),
        Index("ix_orch_chk_tenant_run", "tenant_id", "orch_run_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    orch_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orch_runs.id", ondelete="CASCADE"), nullable=False
    )
    thread_id: Mapped[str] = mapped_column(String(96), nullable=False)
    checkpoint_ns: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    checkpoint_id: Mapped[str] = mapped_column(String(96), nullable=False)
    parent_checkpoint_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    node_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    step_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkpoint_blob: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    metadata_blob: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    state_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    pending_writes: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class OrchA2AMessage(Base):
    """Append-Only A2A Envelope audit table (PG16 BEFORE UPDATE OR DELETE trigger)."""

    __tablename__ = "orch_a2a_messages"
    __table_args__ = (
        Index("ix_orch_a2a_tenant_run", "tenant_id", "orch_run_id", "created_at"),
        Index("ix_orch_a2a_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    orch_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    from_node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    to_node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    to_agent_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message_type: Mapped[str] = mapped_column(String(32), nullable=False, default="TASK_DISPATCH")
    payload_schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    artifact_refs: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class OrchRunEvent(Base):
    """Append-Only orchestration event stream table (PG16 BEFORE UPDATE OR DELETE trigger)."""

    __tablename__ = "orch_run_events"
    __table_args__ = (
        Index("ix_orch_events_tenant_run", "tenant_id", "orch_run_id", "created_at"),
        Index("ix_orch_events_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    orch_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    workflow_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    step_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkpoint_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="INFO")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
