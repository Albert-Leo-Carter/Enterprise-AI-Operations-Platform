"""Schemas for Domain 1: Customer Credit Limits & Multi-Currency Ledger."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field


class CreditLimitCreateRequest(BaseModel):
    customer_code: str = Field(..., min_length=2, max_length=64)
    customer_name: str = Field(..., min_length=1, max_length=160)
    currency: str = Field(default="CNY", min_length=3, max_length=8)
    credit_limit: Decimal = Field(..., gt=Decimal("0"))
    risk_rating: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "LOW"
    contact_email: str = Field(default="", max_length=160)
    contact_phone: str = Field(default="", max_length=64)
    bank_account: str = Field(default="", max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CreditLimitStatusRequest(BaseModel):
    action: Literal["FREEZE", "REVOKE", "REQUEST_UNFREEZE"]
    reason: str = Field(..., min_length=2, max_length=512)


class CreditLimitUnfreezeApprovalRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    expected_snapshot_sha256: str = Field(..., min_length=64, max_length=64)
    comment: str = Field(default="", max_length=512)


class CreditDrawdownCreateRequest(BaseModel):
    amount: Decimal = Field(..., gt=Decimal("0"))
    currency: str = Field(..., min_length=3, max_length=8)
    mode: Literal["DRAFT", "SUBMIT"] = "SUBMIT"
    purpose: str = Field(default="", max_length=256)
    idempotency_key: str | None = Field(default=None, max_length=128)


class CreditReleaseRequest(BaseModel):
    amount: Decimal = Field(..., gt=Decimal("0"))
    currency: str = Field(..., min_length=3, max_length=8)
    reference_id: str = Field(default="", max_length=128)
    idempotency_key: str | None = Field(default=None, max_length=128)
