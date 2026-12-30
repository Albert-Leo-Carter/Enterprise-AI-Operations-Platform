"""Schemas for Domain 2: Real-Time Risk Rules, Blacklist & Transaction Anti-Fraud Evaluation."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field


class RiskRuleCreateRequest(BaseModel):
    rule_code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=1, max_length=160)
    rule_type: Literal["SINGLE_TXN_LIMIT", "VELOCITY_WINDOW", "BLACKLIST", "CROSS_CURRENCY_COUNTERPARTY"]
    currency: str | None = Field(default=None, min_length=3, max_length=8)
    threshold_amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    window_seconds: int | None = Field(default=None, ge=10, le=86400)
    max_count_in_window: int | None = Field(default=None, ge=1, le=10000)
    score_weight: Decimal = Field(default=Decimal("35.00"), ge=Decimal("1.00"), le=Decimal("100.00"))
    action_on_hit: Literal["BLOCK", "MANUAL_REVIEW", "FLAG"] = "MANUAL_REVIEW"
    config: dict[str, Any] = Field(default_factory=dict)
    activate: bool = True


class BlacklistEntryCreateRequest(BaseModel):
    entity_type: Literal["COUNTERPARTY", "ACCOUNT", "CUSTOMER", "COUNTRY"]
    entity_value: str = Field(..., min_length=1, max_length=160)
    reason: str = Field(..., min_length=2, max_length=512)
    severity: Literal["MEDIUM", "HIGH", "CRITICAL"] = "CRITICAL"


class TransactionEvaluateRequest(BaseModel):
    transaction_ref: str = Field(..., min_length=2, max_length=64)
    customer_code: str = Field(..., min_length=2, max_length=64)
    counterparty_code: str = Field(..., min_length=2, max_length=64)
    counterparty_country: str = Field(default="CN", min_length=2, max_length=8)
    currency: str = Field(..., min_length=3, max_length=8)
    amount: Decimal = Field(..., gt=Decimal("0"))
    channel: str = Field(default="WIRE", min_length=2, max_length=32)
    account_no: str = Field(default="", max_length=128)
    idempotency_key: str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)
