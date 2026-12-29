"""Pydantic v2 request/response schemas for Knowledge Base, RAG, 5-Layer Memory & Tool Registry."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    code: str = "OK"
    message: str = "success"
    data: T
    trace_id: str = ""


# --- Knowledge Base ---


class KnowledgeBaseCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_\-]+$")
    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    visibility_scope: str = Field(default="TENANT_ALL")  # TENANT_ALL / ORG_SCOPED / ROLE_SCOPED
    allowed_org_ids: list[str] = Field(default_factory=list)
    allowed_role_codes: list[str] = Field(default_factory=list)
    embedding_model_code: str = Field(default="text-embedding-3-small", max_length=96)
    vector_backend: str = Field(default="pg_hybrid", max_length=24)
    chunk_size: int = Field(default=600, ge=100, le=4000)
    chunk_overlap: int = Field(default=80, ge=0, le=1000)


class KnowledgeBaseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    visibility_scope: str | None = None
    allowed_org_ids: list[str] | None = None
    allowed_role_codes: list[str] | None = None
    status: str | None = None


class KnowledgeBaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    code: str
    name: str
    description: str
    visibility_scope: str
    allowed_org_ids: list[str]
    allowed_role_codes: list[str]
    embedding_model_code: str
    vector_backend: str
    chunk_size: int
    chunk_overlap: int
    status: str
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class DocumentIngestRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)
    file_type: str | None = Field(default=None, max_length=24)
    content: str | None = Field(default=None)
    content_base64: str | None = Field(default=None)
    visibility_override: dict[str, Any] | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    kb_id: UUID
    filename: str
    file_type: str
    file_size_bytes: int
    sha256_hash: str
    status: str
    chunk_count: int
    error_message: str | None
    visibility_override: dict[str, Any] | None
    uploaded_by: UUID
    created_at: datetime
    updated_at: datetime


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    chunk_index: int
    section_title: str
    page_anchor: str
    content: str
    token_count: int
    metadata_json: dict[str, Any]
    created_at: datetime


# --- RAG Hybrid Query ---


class RagQueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    kb_ids: list[UUID] | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    bm25_weight: float = Field(default=1.0, ge=0.0, le=5.0)
    vector_weight: float = Field(default=1.0, ge=0.0, le=5.0)
    use_rerank: bool = True
    rerank_model: str | None = None


class RagCitation(BaseModel):
    citation_id: str
    kb_id: UUID
    kb_name: str
    document_id: UUID
    filename: str
    chunk_id: UUID
    chunk_index: int
    section_title: str
    page_anchor: str
    score: float
    bm25_rank: int | None
    vector_rank: int | None
    rrf_score: float
    rerank_score: float | None
    snippet: str


class RagQueryResponse(BaseModel):
    query: str
    authorized_kb_ids: list[UUID]
    vector_backend: str
    rerank_used: bool
    latency_ms: int
    citations: list[RagCitation]


# --- 5-Layer Controlled Memory ---


class MemoryWriteRequest(BaseModel):
    memory_type: str = Field(..., description="SHORT_TERM_SESSION | LONG_TERM_USER | AGENT_RUN | BUSINESS_TASK | ENTERPRISE_KNOWLEDGE")
    category: str = Field(default="SEMANTIC")
    content: str = Field(..., min_length=1, max_length=8000)
    session_id: str | None = Field(default=None, max_length=96)
    agent_id: UUID | None = None
    run_id: UUID | None = None
    app_code: str | None = Field(default=None, max_length=64)
    business_key: str | None = Field(default=None, max_length=128)
    entity_key: str | None = Field(default=None, max_length=128)
    source_type: str = Field(default="USER_EXPLICIT")
    source_run_id: UUID | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    importance_score: float = Field(default=0.5, ge=0.0, le=1.0)
    ttl_seconds: int | None = Field(default=None, ge=1, le=365 * 24 * 3600)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryOut(BaseModel):
    id: str
    tenant_id: UUID
    memory_type: str
    category: str
    owner_user_id: UUID
    agent_id: UUID | None = None
    run_id: UUID | None = None
    app_code: str | None = None
    business_key: str | None = None
    entity_key: str | None = None
    content_redacted: str
    source_type: str
    confidence: float
    importance_score: float
    metadata_redacted: dict[str, Any] = Field(default_factory=dict)
    approved_by: UUID | None = None
    expires_at: datetime | None = None
    created_at: datetime


class MemoryRetrieveRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    memory_types: list[str] | None = None
    agent_id: UUID | None = None
    app_code: str | None = None
    business_key: str | None = None
    session_id: str | None = None
    limit: int = Field(default=5, ge=1, le=20)


class MemoryCleanupResponse(BaseModel):
    purged_count: int
    memory_type: str


class MemoryEraseRequest(BaseModel):
    target_user_id: UUID | None = None
    memory_types: list[str] | None = None
    reason: str = Field(default="privacy_erasure", max_length=256)


class MemoryEraseResponse(BaseModel):
    erased_pg_count: int
    erased_redis_keys: int
    target_user_id: UUID | None


# --- Tool Registry ---


class ToolRegisterRequest(BaseModel):
    tool_code: str = Field(..., min_length=2, max_length=96, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    protocol: str = Field(default="REST")  # OPENAPI / MCP / REST / FUNCTION
    endpoint_url: str = Field(..., min_length=4, max_length=512)
    http_method: str = Field(default="POST", max_length=12)
    contract_schema: dict[str, Any] = Field(default_factory=dict)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    required_permissions: list[str] = Field(default_factory=list)
    allowed_roles: list[str] = Field(default_factory=list)
    allowed_app_codes: list[str] = Field(default_factory=list)
    risk_level: str = Field(default="LOW")
    rate_limit_rpm: int = Field(default=60, ge=1, le=6000)
    timeout_seconds: int = Field(default=10, ge=1, le=60)
    enabled: bool = True


class ToolUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    endpoint_url: str | None = None
    http_method: str | None = None
    contract_schema: dict[str, Any] | None = None
    required_permissions: list[str] | None = None
    allowed_roles: list[str] | None = None
    allowed_app_codes: list[str] | None = None
    risk_level: str | None = None
    rate_limit_rpm: int | None = Field(default=None, ge=1, le=6000)
    timeout_seconds: int | None = Field(default=None, ge=1, le=60)
    enabled: bool | None = None


class ToolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    tool_code: str
    name: str
    description: str
    protocol: str
    endpoint_url: str
    http_method: str
    contract_schema: dict[str, Any]
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    required_permissions: list[str]
    allowed_roles: list[str]
    allowed_app_codes: list[str]
    risk_level: str
    rate_limit_rpm: int
    timeout_seconds: int
    enabled: bool
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class ToolGrantCreate(BaseModel):
    grantee_type: str = Field(..., pattern=r"^(ROLE|USER|ORG|APP)$")
    grantee_id: str = Field(..., min_length=1, max_length=128)
    max_rpm_override: int | None = Field(default=None, ge=1, le=6000)
    enabled: bool = True


class ToolGrantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    tool_id: UUID
    grantee_type: str
    grantee_id: str
    max_rpm_override: int | None
    enabled: bool
    granted_by: UUID
    created_at: datetime


class ToolInvokeRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)


class ToolInvokeResponse(BaseModel):
    tool_id: UUID
    tool_code: str
    protocol: str
    status: str
    http_status: int | None
    latency_ms: int
    result: Any
