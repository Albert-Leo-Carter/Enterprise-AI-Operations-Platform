"""Pydantic v2 schemas for EAOP Multi-Agent Orchestration (M5)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field

T = TypeVar("T")

OrchPattern = Literal["DAG_PIPELINE", "SUPERVISOR", "PLANNER_EXECUTOR"]
WorkflowStatus = Literal["DRAFT", "ACTIVE", "DISABLED"]
A2AMessageType = Literal["TASK_DISPATCH", "ARTIFACT_HANDOFF", "REVIEW_FEEDBACK", "ESCALATION"]


class ApiResponse(BaseModel, Generic[T]):
    code: str = "OK"
    message: str = "success"
    data: T
    trace_id: str = ""


class WorkflowNodeDef(BaseModel):
    node_id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=128)
    agent_code: str = Field(..., min_length=1, max_length=64)
    agent_version: int = Field(default=1, ge=1)
    prompt_template: str = Field(default="")
    required_permissions: list[str] = Field(default_factory=list)
    tool_allowlist: list[str] = Field(default_factory=list)
    requires_write: bool = False
    depends_on: list[str] = Field(default_factory=list)


class WorkflowEdgeDef(BaseModel):
    source: str = Field(..., min_length=1, max_length=64)
    target: str = Field(..., min_length=1, max_length=64)
    label: str = ""
    condition: str | None = None


class WorkflowCreateRequest(BaseModel):
    workflow_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_\-]+$")
    workflow_name: str = Field(..., min_length=1, max_length=128)
    description: str = ""
    pattern: OrchPattern = "DAG_PIPELINE"
    graph_spec: dict[str, Any] = Field(default_factory=dict)
    model_policy: dict[str, Any] = Field(
        default_factory=lambda: {
            "routing_strategy": "EXPLICIT",
            "model_name": None,
            "policy_code": None,
            "temperature": 0.1,
            "max_tokens": 1024,
        }
    )
    policy_permissions: list[str] = Field(default_factory=list)
    budget_limit_decimal: Decimal | None = Field(default=None, ge=Decimal("0"))
    budget_currency: str = Field(default="USD", min_length=3, max_length=8)
    max_handoffs: int = Field(default=8, ge=1, le=20)
    max_replans: int = Field(default=2, ge=0, le=5)
    max_wall_seconds: int = Field(default=300, ge=10, le=1800)
    require_plan_approval: bool = False
    status: WorkflowStatus = "ACTIVE"


class WorkflowUpdateRequest(BaseModel):
    workflow_name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    graph_spec: dict[str, Any] | None = None
    model_policy: dict[str, Any] | None = None
    policy_permissions: list[str] | None = None
    budget_limit_decimal: Decimal | None = Field(default=None, ge=Decimal("0"))
    budget_currency: str | None = Field(default=None, min_length=3, max_length=8)
    max_handoffs: int | None = Field(default=None, ge=1, le=20)
    max_replans: int | None = Field(default=None, ge=0, le=5)
    max_wall_seconds: int | None = Field(default=None, ge=10, le=1800)
    require_plan_approval: bool | None = None
    status: WorkflowStatus | None = None


class WorkflowResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    application_id: str
    workflow_code: str
    workflow_name: str
    description: str
    pattern: str
    version: int
    graph_spec: dict[str, Any]
    model_policy: dict[str, Any]
    policy_permissions: list[str]
    budget_limit_decimal: str | None
    budget_currency: str
    max_handoffs: int
    max_replans: int
    max_wall_seconds: int
    require_plan_approval: bool
    status: str
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class OrchRunCreateRequest(BaseModel):
    workflow_id: UUID
    goal: str = Field(..., min_length=1, max_length=4000)
    input_payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=128)
    budget_limit_decimal: Decimal | None = Field(default=None, ge=Decimal("0"))
    budget_currency: str | None = Field(default=None, min_length=3, max_length=8)
    require_plan_approval: bool | None = None
    auto_start: bool = True


class OrchRunResumeRequest(BaseModel):
    checkpoint_id: str | None = None


class PlanApprovalReviewRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    comment: str = Field(default="", max_length=512)
    auto_resume: bool = True


class OrchRunResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    workflow_id: UUID
    workflow_code: str
    workflow_version: int
    pattern: str
    user_id: UUID
    application_id: str
    trace_id: str
    idempotency_key: str | None
    status: str
    waiting_reason: str | None
    waiting_approval_id: str | None
    goal: str
    input_payload: dict[str, Any]
    plan_steps: list[dict[str, Any]]
    completed_node_ids: list[str]
    node_outputs: dict[str, Any]
    final_output: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    current_node_id: str | None
    current_checkpoint_id: str | None
    handoff_count: int
    max_handoffs: int
    replan_count: int
    max_replans: int
    worker_id: str | None
    fencing_token: int
    lease_expires_at: datetime | None
    budget_limit_decimal: str | None
    budget_currency: str
    planner_cost_decimal: str
    subtask_cost_decimal: str
    total_cost_decimal: str
    cost_by_currency: dict[str, str]
    total_tokens: int
    is_readonly_session: bool
    plan_approval_status: str
    plan_requested_by: UUID | None
    plan_reviewed_by: UUID | None
    plan_review_comment: str | None
    plan_reviewed_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class OrchRunsPageResponse(BaseModel):
    items: list[OrchRunResponse]
    total: int
    page: int
    page_size: int


class OrchSubtaskResponse(BaseModel):
    id: UUID
    orch_run_id: UUID
    node_id: str
    node_label: str
    target_agent_id: str | None
    target_agent_code: str
    target_agent_version: int
    m4_run_id: str | None
    idempotency_key: str
    attempt: int
    status: str
    effective_permissions: list[str]
    input_summary: dict[str, Any]
    output_summary: dict[str, Any] | None
    m4_approval_id: str | None
    cost_decimal: str
    currency: str
    tokens: int
    latency_ms: int
    error_code: str | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class OrchA2AMessageResponse(BaseModel):
    message_id: UUID
    orch_run_id: UUID
    trace_id: str
    tenant_id: UUID
    from_node_id: str
    to_node_id: str
    to_agent_run_id: str | None
    message_type: str
    payload_schema_version: str
    payload: dict[str, Any]
    artifact_refs: list[str]
    created_at: datetime


class OrchCheckpointResponse(BaseModel):
    id: UUID
    orch_run_id: UUID
    thread_id: str
    checkpoint_id: str
    parent_checkpoint_id: str | None
    node_name: str
    step_number: int
    state_summary: dict[str, Any]
    created_at: datetime


class OrchRunEventResponse(BaseModel):
    id: UUID
    orch_run_id: UUID
    workflow_id: UUID
    user_id: UUID
    trace_id: str
    event_type: str
    node_id: str
    step_number: int
    checkpoint_id: str | None
    status: str
    latency_ms: int
    tokens: int
    payload: dict[str, Any]
    error_message: str | None
    created_at: datetime
