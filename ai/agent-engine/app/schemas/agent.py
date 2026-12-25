"""Pydantic v2 public API schemas for EAOP Agent Engine (strictly decoupled from ORM models)."""

from __future__ import annotations

from typing import Any, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    code: str = "OK"
    message: str = "success"
    data: T
    trace_id: str = ""


class ModelPolicySchema(BaseModel):
    routing_strategy: Literal[
        "EXPLICIT",
        "TASK_TYPE",
        "CAPABILITY",
        "TENANT_POLICY",
        "LOWEST_COST",
        "LOWEST_LATENCY",
        "AVAILABILITY",
        "PRIORITY_FALLBACK",
    ] = "EXPLICIT"
    model_name: str | None = None
    policy_code: str | None = None
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=32, le=64000)


class AgentConfigurationSchema(BaseModel):
    max_steps: int = Field(default=12, ge=1, le=50)
    timeout_seconds: int = Field(default=120, ge=5, le=1800)
    max_context_messages: int = Field(default=20, ge=2, le=100)
    max_token_budget: int = Field(default=16000, ge=256, le=200000)
    memory_enabled: bool = True
    require_approval_for_high_risk: bool = True


class AgentCreateRequest(BaseModel):
    agent_code: str = Field(min_length=2, max_length=64)
    agent_name: str = Field(min_length=2, max_length=128)
    description: str = Field(default="", max_length=1000)
    agent_type: Literal["SINGLE_REACT", "WORKFLOW_AGENT"] = "SINGLE_REACT"
    application_id: str = Field(default="eaop_console", max_length=64)
    system_prompt: str = Field(default="You are an EAOP enterprise operations assistant.", max_length=16000)
    system_prompt_version: str = Field(default="v1", max_length=32)
    model_policy: ModelPolicySchema = Field(default_factory=ModelPolicySchema)
    tool_permissions: list[str] = Field(default_factory=list)
    configuration: AgentConfigurationSchema = Field(default_factory=AgentConfigurationSchema)
    status: Literal["DRAFT", "ACTIVE", "DISABLED"] = "ACTIVE"


class AgentUpdateRequest(BaseModel):
    agent_name: str | None = Field(default=None, min_length=2, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    system_prompt: str | None = Field(default=None, max_length=16000)
    system_prompt_version: str | None = Field(default=None, max_length=32)
    model_policy: ModelPolicySchema | None = None
    tool_permissions: list[str] | None = None
    configuration: AgentConfigurationSchema | None = None
    status: Literal["DRAFT", "ACTIVE", "DISABLED"] | None = None
    change_summary: str = Field(default="Updated via API", max_length=250)


class ToolUpsertRequest(BaseModel):
    tool_name: str = Field(min_length=2, max_length=96)
    tool_type: Literal["FUNCTION_CALLING", "INTERNAL_REST", "MCP"] = "FUNCTION_CALLING"
    description: str = Field(default="", max_length=1000)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    version: str = Field(default="1.0.0", max_length=32)
    permissions: list[str] = Field(default_factory=list)
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
    requires_approval: bool = False
    timeout_seconds: int = Field(default=15, ge=1, le=120)
    retry_policy: dict[str, Any] = Field(default_factory=lambda: {"max_retries": 0})
    execution_config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class RunCreateRequest(BaseModel):
    agent_id: UUID | None = None
    agent_code: str | None = None
    prompt: str = Field(min_length=1, max_length=16000)
    input_data: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = Field(default=None, max_length=128)
    auto_start: bool = True
    max_steps: int | None = Field(default=None, ge=1, le=50)
    timeout_seconds: int | None = Field(default=None, ge=5, le=1800)


class RunResumeRequest(BaseModel):
    checkpoint_id: str | None = Field(default=None, max_length=96)


class ApprovalReviewRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    comment: str = Field(default="", max_length=500)
    auto_resume: bool = True
