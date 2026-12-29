"""Pydantic v2 schemas for EAOP Group Common Workflow Engine."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class WFNodeSchema(BaseModel):
    node_id: str = Field(..., min_length=1, max_length=64)
    node_type: Literal["START", "TASK", "CONDITION", "APPROVAL", "END"]
    name: str = Field(..., min_length=1, max_length=128)
    timeout_seconds: int | None = Field(default=None, ge=1, le=604800)
    approval_template_code: str | None = Field(default=None, max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)


class WFEdgeSchema(BaseModel):
    from_node: str = Field(..., min_length=1, max_length=64)
    to_node: str = Field(..., min_length=1, max_length=64)
    condition_key: str | None = Field(default=None, max_length=128)
    condition_op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in"] | None = None
    condition_value: Any = None


class WFDefinitionCreateRequest(BaseModel):
    workflow_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    engine_mode: Literal["FSM", "DAG"] = "DAG"
    source_app: str = Field(default="general", max_length=64)
    status: Literal["DRAFT", "PUBLISHED"] = "PUBLISHED"
    nodes: list[WFNodeSchema]
    edges: list[WFEdgeSchema] = Field(default_factory=list)
    default_timeout_seconds: int = Field(default=3600, ge=5, le=604800)
    max_concurrency: int = Field(default=20, ge=1, le=500)


class WFDefinitionOut(BaseModel):
    id: UUID
    tenant_id: UUID
    workflow_code: str
    version: int
    name: str
    description: str
    engine_mode: str
    source_app: str
    status: str
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    default_timeout_seconds: int
    max_concurrency: int
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class WFInstanceStartRequest(BaseModel):
    workflow_code: str = Field(..., min_length=2, max_length=64)
    workflow_version: int | None = Field(default=None, ge=1)
    business_key: str = Field(..., min_length=1, max_length=128)
    source_app: str = Field(default="general", max_length=64)
    context: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int | None = Field(default=None, ge=1, le=604800)
    auto_execute: bool = True


class WFInstanceOut(BaseModel):
    id: UUID
    tenant_id: UUID
    definition_id: UUID
    workflow_code: str
    workflow_version: int
    idempotency_key: str
    source_app: str
    business_key: str
    status: str
    current_node_id: str | None
    completed_nodes: list[str]
    context: dict[str, Any]
    output: dict[str, Any] | None
    waiting_approval_id: UUID | None
    fencing_token: int
    trace_id: str
    started_by: UUID
    error_code: str | None
    error_message: str | None
    timeout_at: datetime | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    idempotent_replay: bool = False


class WFCheckpointOut(BaseModel):
    id: UUID
    instance_id: UUID
    step_index: int
    node_id: str
    status_at_checkpoint: str
    fencing_token: int
    state_snapshot: dict[str, Any]
    created_at: datetime


class WFStateEventOut(BaseModel):
    id: UUID
    instance_id: UUID
    from_status: str | None
    to_status: str
    node_id: str | None
    event_type: str
    fencing_token: int
    actor_id: UUID | None
    trace_id: str
    payload_redacted: dict[str, Any]
    created_at: datetime


class WFRecoverRequest(BaseModel):
    worker_id: str = Field(default="api-recovery-worker", min_length=1, max_length=64)
    resume_context_patch: dict[str, Any] = Field(default_factory=dict)


class WFCancelRequest(BaseModel):
    reason: str = Field(default="Cancelled by operator", max_length=256)
