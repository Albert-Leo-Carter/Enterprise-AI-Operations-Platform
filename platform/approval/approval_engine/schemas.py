"""Pydantic v2 schemas for EAOP Group Multi-Level Approval Center."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ApprStageSchema(BaseModel):
    stage_order: int = Field(..., ge=1, le=20)
    name: str = Field(..., min_length=1, max_length=128)
    mode: Literal["SERIAL", "COUNTERSIGN"] = "SERIAL"
    required_approvals: int = Field(default=1, ge=1, le=20)
    approver_roles: list[str] = Field(..., min_length=1)


class ApprCurrencyTierSchema(BaseModel):
    tier_code: str = Field(..., min_length=1, max_length=32)
    min_amount: str = Field(default="0.000000")
    max_amount: str | None = Field(default=None)
    stages: list[ApprStageSchema] = Field(..., min_length=1)


class ApprTemplateCreateRequest(BaseModel):
    template_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_\-\.]+$")
    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    source_app: Literal["reconcilex", "iam", "agent_engine", "orchestration", "general"] = "general"
    require_sod: bool = True
    require_snapshot_hash: bool = True
    allow_delegation: bool = True
    timeout_seconds: int = Field(default=86400, ge=60, le=2592000)
    callback_url: str | None = Field(default=None, max_length=512)
    currency_tiers: dict[str, list[ApprCurrencyTierSchema]] = Field(default_factory=dict)
    default_stages: list[ApprStageSchema] = Field(default_factory=list)
    enabled: bool = True


class ApprRequestCreateRequest(BaseModel):
    template_code: str = Field(..., min_length=2, max_length=64)
    business_key: str = Field(..., min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=256)
    amount: Decimal | str | None = None
    currency: str = Field(default="CNY", min_length=3, max_length=8)
    snapshot_payload: dict[str, Any] = Field(default_factory=dict)
    expected_snapshot_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    workflow_instance_id: UUID | None = None
    callback_url: str | None = Field(default=None, max_length=512)


class ApprDecisionRequest(BaseModel):
    action: Literal["APPROVE", "REJECT"]
    snapshot_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    comment: str = Field(default="", max_length=512)


class ApprDelegateRequest(BaseModel):
    delegate_to_user_id: UUID
    delegate_to_roles: list[str] = Field(..., min_length=1)
    reason: str = Field(..., min_length=2, max_length=256)


class ApprCancelRequest(BaseModel):
    reason: str = Field(default="Cancelled by requester", max_length=256)
