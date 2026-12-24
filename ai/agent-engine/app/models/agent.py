"""SQLAlchemy 2.0 ORM models for EAOP Unified Agent Engine (`eaop_ai` database, PG16 FORCE RLS)."""

from __future__ import annotations

from datetime import datetime, timezone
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
from app.core.ids import generate_uuid7


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AgentDefinition(Base):
    """Unified Agent Registry entry isolated per tenant via PG16 FORCE RLS."""

    __tablename__ = "agent_definitions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "agent_code", name="uq_agent_def_tenant_code"),
        Index("ix_agent_def_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    application_id: Mapped[str] = mapped_column(String(64), nullable=False, default="eaop_console")
    agent_code: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    agent_type: Mapped[str] = mapped_column(String(32), nullable=False, default="SINGLE_REACT")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    model_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    tool_permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    system_prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    configuration: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")  # DRAFT | ACTIVE | DISABLED
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class AgentVersion(Base):
    """Immutable version snapshot of every Agent definition change."""

    __tablename__ = "agent_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "agent_id", "version", name="uq_agent_versions_ver"),
        Index("ix_agent_versions_tenant_agent", "tenant_id", "agent_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    agent_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    system_prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    model_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    tool_permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    change_summary: Mapped[str] = mapped_column(String(255), nullable=False, default="initial version")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class AgentTool(Base):
    """Unified Tool Calling registry (FUNCTION_CALLING, INTERNAL_REST, MCP)."""

    __tablename__ = "agent_tools"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tool_name", name="uq_agent_tools_tenant_name"),
        Index("ix_agent_tools_tenant_enabled", "tenant_id", "enabled"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(96), nullable=False)
    tool_type: Mapped[str] = mapped_column(String(32), nullable=False, default="FUNCTION_CALLING")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0.0")
    permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="LOW")  # LOW | MEDIUM | HIGH
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    retry_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    execution_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class AgentRun(Base):
    """Persistent Agent execution task with strict 9-state FSM, idempotency, lease & fencing token."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_agent_runs_tenant_idem"),
        Index("ix_agent_runs_tenant_status", "tenant_id", "status", "created_at"),
        Index("ix_agent_runs_agent_created", "tenant_id", "agent_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    agent_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_definitions.id", ondelete="CASCADE"), nullable=False
    )
    agent_code: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    application_id: Mapped[str] = mapped_column(String(64), nullable=False, default="eaop_console")
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # Strict 9-state FSM: DRAFT | READY | QUEUED | RUNNING | WAITING | SUCCEEDED | FAILED | CANCELLED | TIMEOUT
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    input_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)

    current_node: Mapped[str | None] = mapped_column(String(64), nullable=True)
    current_checkpoint_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_steps: Mapped[int] = mapped_column(Integer, nullable=False, default=12)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=120)

    # Distributed lease & monotonic fencing token to reject stale-worker commits
    worker_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    fencing_token: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Aggregated model usage & Decimal(18,6) cost归集 from M3 Model Gateway
    total_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class AgentCheckpoint(Base):
    """Persistent LangGraph BaseCheckpointSaver snapshots for resume & worker crash recovery."""

    __tablename__ = "agent_checkpoints"
    __table_args__ = (
        UniqueConstraint("tenant_id", "thread_id", "checkpoint_ns", "checkpoint_id", name="uq_agent_chk_thread_id"),
        Index("ix_agent_chk_tenant_run", "tenant_id", "run_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    thread_id: Mapped[str] = mapped_column(String(96), nullable=False)
    checkpoint_ns: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    checkpoint_id: Mapped[str] = mapped_column(String(96), nullable=False)
    parent_checkpoint_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    node_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    step_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkpoint_type: Mapped[str] = mapped_column(String(32), nullable=False, default="langgraph")
    checkpoint_blob: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    metadata_blob: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    state_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    pending_writes: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class AgentRunEvent(Base):
    """Append-Only structured execution trace & observability log (PG16 immutability trigger)."""

    __tablename__ = "agent_run_events"
    __table_args__ = (
        Index("ix_agent_events_tenant_run", "tenant_id", "run_id", "created_at"),
        Index("ix_agent_events_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    node_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    step_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkpoint_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="INFO")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class AgentToolCall(Base):
    """Append-Only tool invocation audit ledger (PG16 immutability trigger)."""

    __tablename__ = "agent_tool_calls"
    __table_args__ = (
        Index("ix_agent_tool_calls_tenant_run", "tenant_id", "run_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tool_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    tool_name: Mapped[str] = mapped_column(String(96), nullable=False)
    tool_type: Mapped[str] = mapped_column(String(32), nullable=False, default="FUNCTION_CALLING")
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    step_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_args: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    approval_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class AgentApproval(Base):
    """Human-in-the-loop approval reservation enforcing Separation of Duties (requested_by != reviewed_by)."""

    __tablename__ = "agent_approvals"
    __table_args__ = (
        Index("ix_agent_approvals_tenant_status", "tenant_id", "status", "created_at"),
        Index("ix_agent_approvals_run", "tenant_id", "run_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    checkpoint_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    node_name: Mapped[str] = mapped_column(String(64), nullable=False, default="tool_policy_gate")
    tool_name: Mapped[str] = mapped_column(String(96), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="HIGH")
    proposed_action: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")  # PENDING | APPROVED | REJECTED
    requested_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reviewed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    review_comment: Mapped[str | None] = mapped_column(String(512), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)


class AgentSessionMemory(Base):
    """Scoped short-term session & business task context (M6 long-term vector memory interface stub)."""

    __tablename__ = "agent_session_memories"
    __table_args__ = (
        Index("ix_agent_mem_tenant_scope", "tenant_id", "memory_scope", "scope_key"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    memory_scope: Mapped[str] = mapped_column(String(32), nullable=False, default="SHORT_TERM_SESSION")
    scope_key: Mapped[str] = mapped_column(String(96), nullable=False)
    summary_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    structured_context: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
