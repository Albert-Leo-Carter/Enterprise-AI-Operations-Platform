"""Pydantic v2 request and response schemas for EAOP Model Gateway (zero plaintext key exposure)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    code: str = "OK"
    message: str = "success"
    data: T
    trace_id: str = ""


class ProviderCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=128)
    provider_type: Literal[
        "openai", "openai_compatible", "qwen", "deepseek", "gemini", "claude", "vllm", "ollama", "mock"
    ]
    base_url: str = Field(min_length=4, max_length=512)
    protocol: str | None = None
    default_headers: dict[str, str] = Field(default_factory=dict)
    api_key: str | None = Field(default=None, description="Optional initial secret; stored MultiFernet encrypted")
    key_name: str = Field(default="primary", max_length=128)


class ProviderUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    base_url: str | None = Field(default=None, min_length=4, max_length=512)
    status: Literal["ACTIVE", "DISABLED"] | None = None
    default_headers: dict[str, str] | None = None


class ProviderSummary(BaseModel):
    id: str
    code: str
    name: str
    provider_type: str
    base_url: str
    protocol: str
    status: str
    health_status: str
    last_health_check_at: str | None = None
    last_health_message: str | None = None
    active_key_masked: str | None = None
    active_key_version: int | None = None
    created_at: str
    updated_at: str


class APIKeyCreateRotateRequest(BaseModel):
    provider_id: UUID
    key_name: str = Field(default="rotated", min_length=1, max_length=128)
    api_key: str = Field(min_length=4, max_length=1024)


class APIKeySummary(BaseModel):
    """Strictly masked response DTO — NEVER returns plaintext or encrypted ciphertext."""

    id: str
    provider_id: str
    provider_code: str = ""
    key_name: str
    key_version: int
    encryption_key_id: str
    key_masked: str
    status: str
    last_used_at: str | None = None
    rotated_at: str | None = None
    created_at: str


class ModelCapabilitiesSchema(BaseModel):
    chat: bool = True
    streaming: bool = True
    embedding: bool = False
    reranking: bool = False
    vision: bool = False
    tool_calling: bool = False
    structured_output: bool = False


class TimeoutConfigSchema(BaseModel):
    connect_seconds: float = Field(default=5.0, ge=1.0, le=60.0)
    read_seconds: float = Field(default=30.0, ge=1.0, le=300.0)


class ModelCreateRequest(BaseModel):
    provider_id: UUID
    model_name: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=128)
    model_type: Literal["CHAT", "EMBEDDING", "RERANK"] = "CHAT"
    endpoint: str | None = None
    protocol: str | None = None
    capabilities: ModelCapabilitiesSchema = Field(default_factory=ModelCapabilitiesSchema)
    context_window: int = Field(default=128000, ge=256, le=4000000)
    max_output_tokens: int = Field(default=4096, ge=64, le=512000)
    currency: str = Field(default="USD", min_length=3, max_length=8)
    input_price_per_1m: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0"))
    output_price_per_1m: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0"))
    cached_input_price_per_1m: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0"))
    timeout_config: TimeoutConfigSchema = Field(default_factory=TimeoutConfigSchema)
    rpm_limit: int = Field(default=120, ge=1, le=100000)
    tpm_limit: int = Field(default=200000, ge=100, le=100000000)
    max_concurrency: int = Field(default=20, ge=1, le=1000)


class ModelUpdateRequest(BaseModel):
    display_name: str | None = None
    status: Literal["ACTIVE", "DISABLED", "MAINTENANCE"] | None = None
    capabilities: ModelCapabilitiesSchema | None = None
    rpm_limit: int | None = Field(default=None, ge=1)
    tpm_limit: int | None = Field(default=None, ge=100)
    max_concurrency: int | None = Field(default=None, ge=1)
    timeout_config: TimeoutConfigSchema | None = None


class PricingVersionCreateRequest(BaseModel):
    currency: str = Field(default="USD", min_length=3, max_length=8)
    input_price_per_1m: Decimal = Field(ge=Decimal("0"))
    output_price_per_1m: Decimal = Field(ge=Decimal("0"))
    cached_input_price_per_1m: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0"))
    effective_from: datetime | None = None


class RoutingPolicyUpsertRequest(BaseModel):
    policy_code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=128)
    strategy: Literal[
        "EXPLICIT",
        "TASK_TYPE",
        "CAPABILITY",
        "TENANT_POLICY",
        "LOWEST_COST",
        "LOWEST_LATENCY",
        "AVAILABILITY",
        "PRIORITY_FALLBACK",
    ] = "PRIORITY_FALLBACK"
    task_type: str | None = None
    required_capabilities: list[str] = Field(default_factory=list)
    primary_model_id: UUID | None = None
    fallback_model_ids: list[str] = Field(default_factory=list)
    max_retries: int = Field(default=1, ge=0, le=3)
    timeout_seconds: int = Field(default=30, ge=2, le=300)
    is_active: bool = True


class QuotaUpsertRequest(BaseModel):
    scope_type: Literal["TENANT", "USER", "MODEL"] = "TENANT"
    scope_id: str | None = None
    rpm_limit: int = Field(default=600, ge=1, le=1000000)
    tpm_limit: int = Field(default=1000000, ge=100, le=1000000000)
    max_concurrency: int = Field(default=30, ge=1, le=5000)
    max_request_bytes: int = Field(default=1048576, ge=1024, le=20971520)
    daily_budget_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    monthly_budget_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    budget_currency: str = Field(default="USD", min_length=3, max_length=8)
    is_active: bool = True


class ChatMessageSchema(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None
    tool_call_id: str | None = None


class ChatInvokeRequest(BaseModel):
    model: str | None = Field(default=None, description="Explicit model_name (optional when using policy/strategy)")
    model_id: UUID | None = None
    messages: list[ChatMessageSchema] = Field(min_length=1)
    stream: bool = False
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=128000)
    tools: list[dict[str, Any]] | None = None
    response_format: dict[str, Any] | None = None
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
    policy_code: str | None = None
    task_type: str | None = None
    required_capabilities: list[str] = Field(default_factory=list)
    preferred_currency: str | None = None


class EmbeddingInvokeRequest(BaseModel):
    model: str | None = None
    inputs: list[str] = Field(min_length=1)
    dimensions: int | None = Field(default=None, ge=1, le=8192)


class RerankInvokeRequest(BaseModel):
    model: str | None = None
    query: str = Field(min_length=1)
    documents: list[str] = Field(min_length=1)
    top_n: int = Field(default=5, ge=1, le=100)
