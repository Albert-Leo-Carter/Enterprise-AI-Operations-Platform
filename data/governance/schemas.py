"""Pydantic v2 schemas for `data/governance/`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

MaskStrategy = Literal["REDACT_PII", "FULL_MASK", "PARTIAL_MASK", "HASH_SHA256"]


class ClassificationPolicyCreateRequest(BaseModel):
    policy_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=128)
    field_pattern: str = Field(..., min_length=1, max_length=256)
    sensitivity_level: Literal["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED_PII"]
    pii_tag: str = Field(default="NONE", max_length=32)
    default_masking_strategy: MaskStrategy = "REDACT_PII"


class ClassificationPolicyResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    policy_code: str
    name: str
    field_pattern: str
    sensitivity_level: str
    pii_tag: str
    default_masking_strategy: str
    enabled: bool
    created_by: UUID
    created_at: datetime


class MaskingRuleCreateRequest(BaseModel):
    rule_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=128)
    target_field: str = Field(..., min_length=1, max_length=128)
    strategy: MaskStrategy = "REDACT_PII"
    exempt_roles: list[str] = Field(default_factory=list)


class MaskingRuleResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    rule_code: str
    name: str
    target_field: str
    strategy: str
    exempt_roles: list[str]
    enabled: bool
    created_by: UUID
    created_at: datetime


class MaskingPreviewRequest(BaseModel):
    records: list[dict[str, Any]] = Field(..., min_length=1, max_length=200)


class CrossTenantSharePolicyCreateRequest(BaseModel):
    policy_code: str = Field(..., min_length=2, max_length=64)
    asset_qualified_name: str = Field(..., min_length=3, max_length=256)
    target_tenant_id: UUID
    allowed_fields: list[str] = Field(..., min_length=1)
    require_masking: bool = True
    purpose: str = Field(default="", max_length=256)
    expires_at: datetime | None = None


class CrossTenantSharePolicyResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    policy_code: str
    asset_qualified_name: str
    target_tenant_id: UUID
    allowed_fields: list[str]
    require_masking: bool
    purpose: str
    status: str
    expires_at: datetime | None
    created_by: UUID
    created_at: datetime


class ShareEvaluateRequest(BaseModel):
    asset_qualified_name: str = Field(..., min_length=3, max_length=256)
    target_tenant_id: UUID
    requested_fields: list[str] = Field(..., min_length=1)


class ShareEvaluateResponse(BaseModel):
    allowed: bool
    decision: Literal["ALLOW", "DENY"]
    reason: str
    matched_policy_code: str | None = None
    approved_fields: list[str] = Field(default_factory=list)
    denied_fields: list[str] = Field(default_factory=list)
    require_masking: bool = True
