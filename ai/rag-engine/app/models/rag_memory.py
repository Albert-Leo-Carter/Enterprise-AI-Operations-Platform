"""SQLAlchemy 2.0 ORM models for EAOP M6: Knowledge Base, RAG, 5-Layer Memory & Tool Registry.

All 9 tables live in `eaop_ai` with PostgreSQL 16 `FORCE ROW LEVEL SECURITY` bound to `tenant_id`.
The 3 audit tables (`ai_rag_query_audits`, `ai_memory_audits`, `ai_tool_invoke_audits`) are strictly
Append-Only (enforced by PG16 BEFORE UPDATE OR DELETE triggers and `REVOKE UPDATE, DELETE` from `eaop_ai_app`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utc_now


class AIKnowledgeBase(Base):
    __tablename__ = "ai_knowledge_bases"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_ai_kb_tenant_code"),
        Index("ix_ai_kb_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    visibility_scope: Mapped[str] = mapped_column(String(24), nullable=False, default="TENANT_ALL")
    allowed_org_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    allowed_role_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    embedding_model_code: Mapped[str] = mapped_column(String(96), nullable=False, default="text-embedding-3-small")
    vector_backend: Mapped[str] = mapped_column(String(24), nullable=False, default="pg_hybrid")
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False, default=600)
    chunk_overlap: Mapped[int] = mapped_column(Integer, nullable=False, default=80)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AIKBDocument(Base):
    __tablename__ = "ai_kb_documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "kb_id", "sha256_hash", name="uq_ai_kb_doc_sha256"),
        Index("ix_ai_kb_docs_tenant_kb", "tenant_id", "kb_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    kb_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_knowledge_bases.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(24), nullable=False, default="txt")
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="UPLOADED")
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    visibility_override: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    uploaded_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AIKBChunk(Base):
    __tablename__ = "ai_kb_chunks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_id", "chunk_index", name="uq_ai_kb_chunk_doc_idx"),
        Index("ix_ai_kb_chunks_tenant_kb", "tenant_id", "kb_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    kb_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_knowledge_bases.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_kb_documents.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    section_title: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    page_anchor: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    embedding_json: Mapped[list[float]] = mapped_column(JSON, nullable=False, default=list)
    vector_external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AIMemory(Base):
    __tablename__ = "ai_memories"
    __table_args__ = (
        Index("ix_ai_memories_tenant_type_owner", "tenant_id", "memory_type", "owner_user_id"),
        Index("ix_ai_memories_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="SEMANTIC")
    owner_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    app_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    business_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    entity_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    content_redacted: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_json: Mapped[list[float]] = mapped_column(JSON, nullable=False, default=list)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="USER_EXPLICIT")
    source_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    importance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    metadata_redacted: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    approved_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AIToolRegistry(Base):
    __tablename__ = "ai_tool_registry"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tool_code", name="uq_ai_tool_reg_tenant_code"),
        Index("ix_ai_tool_reg_tenant_enabled", "tenant_id", "enabled"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tool_code: Mapped[str] = mapped_column(String(96), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    protocol: Mapped[str] = mapped_column(String(24), nullable=False, default="REST")
    endpoint_url: Mapped[str] = mapped_column(String(512), nullable=False)
    http_method: Mapped[str] = mapped_column(String(12), nullable=False, default="POST")
    contract_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    output_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    required_permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    allowed_roles: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    allowed_app_codes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="LOW")
    rate_limit_rpm: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AIToolTenantGrant(Base):
    __tablename__ = "ai_tool_tenant_grants"
    __table_args__ = (
        UniqueConstraint("tenant_id", "tool_id", "grantee_type", "grantee_id", name="uq_ai_tool_grant"),
        Index("ix_ai_tool_grants_tenant_tool", "tenant_id", "tool_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tool_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_tool_registry.id", ondelete="CASCADE"), nullable=False
    )
    grantee_type: Mapped[str] = mapped_column(String(16), nullable=False)  # ROLE / USER / ORG / APP
    grantee_id: Mapped[str] = mapped_column(String(128), nullable=False)
    max_rpm_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    granted_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


# --- Strictly Append-Only Audit Tables ---


class AIRagQueryAudit(Base):
    __tablename__ = "ai_rag_query_audits"
    __table_args__ = (
        Index("ix_ai_rag_audits_tenant_created", "tenant_id", "created_at"),
        Index("ix_ai_rag_audits_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    query_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    query_redacted: Mapped[str] = mapped_column(String(512), nullable=False)
    authorized_kb_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    vector_backend: Mapped[str] = mapped_column(String(24), nullable=False, default="pg_hybrid")
    rerank_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AIMemoryAudit(Base):
    __tablename__ = "ai_memory_audits"
    __table_args__ = (
        Index("ix_ai_mem_audits_tenant_created", "tenant_id", "created_at"),
        Index("ix_ai_mem_audits_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    target_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ALL")
    affected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    details_redacted: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AIToolInvokeAudit(Base):
    __tablename__ = "ai_tool_invoke_audits"
    __table_args__ = (
        Index("ix_ai_tool_audits_tenant_created", "tenant_id", "created_at"),
        Index("ix_ai_tool_audits_trace", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tool_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    tool_code: Mapped[str] = mapped_column(String(96), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    protocol: Mapped[str] = mapped_column(String(24), nullable=False, default="REST")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    request_summary_redacted: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_message_redacted: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
