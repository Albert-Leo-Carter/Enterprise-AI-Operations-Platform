"""SQLAlchemy ORM models for `eaop_ai` Model Gateway (PG16 FORCE RLS + Append-Only audits)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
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


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AIModelProvider(Base):
    __tablename__ = "ai_model_providers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_ai_providers_tenant_code"),
        Index("ix_ai_providers_tenant_status", "tenant_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    protocol: Mapped[str] = mapped_column(String(32), nullable=False, default="openai_compatible")
    default_headers: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")
    health_status: Mapped[str] = mapped_column(String(24), nullable=False, default="UNKNOWN")
    last_health_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_health_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AIProviderAPIKey(Base):
    """Encrypted API key versions per provider & tenant. Never stores plaintext."""

    __tablename__ = "ai_provider_api_keys"
    __table_args__ = (
        UniqueConstraint("tenant_id", "provider_id", "key_version", name="uq_ai_provider_key_version"),
        Index("ix_ai_provider_keys_tenant_provider", "tenant_id", "provider_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    provider_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_model_providers.id", ondelete="CASCADE"), nullable=False
    )
    key_name: Mapped[str] = mapped_column(String(128), nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    encryption_key_id: Mapped[str] = mapped_column(String(64), nullable=False)
    encrypted_secret: Mapped[str] = mapped_column(Text, nullable=False)
    key_masked: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")  # ACTIVE / ROTATED / REVOKED
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AIKeyAccessAudit(Base):
    """Append-Only immutable audit log for every API key create/rotate/revoke/decrypt access."""

    __tablename__ = "ai_key_access_audits"
    __table_args__ = (Index("ix_ai_key_audit_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    provider_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    api_key_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(48), nullable=False)  # CREATED / ROTATED / MASTER_REENCRYPTED / REVOKED / DECRYPTED_FOR_CALL
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AIModel(Base):
    """Registered LLM model definition with explicit capabilities, timeout, and pricing metadata."""

    __tablename__ = "ai_models"
    __table_args__ = (
        UniqueConstraint("tenant_id", "provider_id", "model_name", name="uq_ai_models_tenant_provider_name"),
        Index("ix_ai_models_tenant_status", "tenant_id", "status", "model_type"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    provider_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_model_providers.id", ondelete="CASCADE"), nullable=False
    )
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_type: Mapped[str] = mapped_column(String(32), nullable=False, default="CHAT")  # CHAT / EMBEDDING / RERANK
    endpoint: Mapped[str] = mapped_column(String(512), nullable=False)
    protocol: Mapped[str] = mapped_column(String(32), nullable=False)
    capabilities: Mapped[dict[str, bool]] = mapped_column(JSON, nullable=False, default=dict)
    context_window: Mapped[int] = mapped_column(Integer, nullable=False, default=128000)
    max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=4096)
    pricing_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    timeout_config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    rpm_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=120)
    tpm_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=200000)
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE")  # ACTIVE / DISABLED / MAINTENANCE
    health_status: Mapped[str] = mapped_column(String(24), nullable=False, default="HEALTHY")
    avg_latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AIModelPricingVersion(Base):
    """Versioned effective-time model pricing with strict Decimal(18,6) & explicit currency."""

    __tablename__ = "ai_model_pricing_versions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "model_id", "version", name="uq_ai_model_pricing_ver"),
        Index("ix_ai_pricing_model_effective", "tenant_id", "model_id", "effective_from"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    model_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ai_models.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    input_price_per_1m: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    output_price_per_1m: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    cached_input_price_per_1m: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AIRoutingPolicy(Base):
    """Tenant-scoped routing & automatic failover policy."""

    __tablename__ = "ai_routing_policies"
    __table_args__ = (
        UniqueConstraint("tenant_id", "policy_code", name="uq_ai_routing_tenant_code"),
        Index("ix_ai_routing_tenant_task", "tenant_id", "task_type", "is_active"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    policy_code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False, default="PRIORITY_FALLBACK")
    task_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    required_capabilities: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    primary_model_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    fallback_model_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AITenantQuota(Base):
    """Tenant & optional user-level RPM, TPM, concurrency, and currency budget quotas."""

    __tablename__ = "ai_tenant_quotas"
    __table_args__ = (
        UniqueConstraint("tenant_id", "scope_type", "scope_id", name="uq_ai_quotas_scope"),
        Index("ix_ai_quotas_tenant", "tenant_id", "scope_type"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    scope_type: Mapped[str] = mapped_column(String(24), nullable=False, default="TENANT")  # TENANT / USER / MODEL
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rpm_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=600)
    tpm_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1000000)
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    max_request_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=1048576)
    daily_budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    monthly_budget_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    budget_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class AIModelCallLog(Base):
    """Append-Only immutable call log & exact Decimal multi-currency billing ledger."""

    __tablename__ = "ai_model_call_logs"
    __table_args__ = (
        Index("ix_ai_calls_tenant_created", "tenant_id", "created_at"),
        Index("ix_ai_calls_tenant_model_curr", "tenant_id", "model_id", "currency"),
        Index("ix_ai_calls_request_id", "request_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=generate_uuid7)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    application_id: Mapped[str] = mapped_column(String(64), nullable=False, default="eaop_console")
    model_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    provider_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    routing_strategy: Mapped[str] = mapped_column(String(32), nullable=False, default="EXPLICIT")
    is_streaming: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    output_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    total_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False, default=Decimal("0.000000"))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    pricing_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    request_duration: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # milliseconds
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="SUCCESS")
    error_category: Mapped[str | None] = mapped_column(String(48), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
