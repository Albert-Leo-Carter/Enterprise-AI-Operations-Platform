"""Schemas for Domain 3: Risk Cases, Alerts, Receipt Verification & Group Approval Contract."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class CaseAttachReceiptRequest(BaseModel):
    receipt_type: Literal["INTERCEPT_RECEIPT", "WRITE_OFF_RECEIPT", "RELEASE_APPROVAL_RECEIPT"]
    receipt_reference: str = Field(..., min_length=4, max_length=128)
    receipt_currency: str = Field(..., min_length=3, max_length=8)
    receipt_amount: Decimal = Field(..., ge=Decimal("0"))
    issuer_system: str = Field(..., min_length=2, max_length=64)
    receipt_sha256: str = Field(..., min_length=64, max_length=64)
    notes: str = Field(default="", max_length=512)


class CaseReleaseRequest(BaseModel):
    justification: str = Field(..., min_length=4, max_length=512)


class CaseApprovalDecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    expected_snapshot_sha256: str = Field(..., min_length=64, max_length=64)
    comment: str = Field(default="", max_length=512)


class CaseCloseRequest(BaseModel):
    disposition_action: Literal["BLOCK_CONFIRMED", "WRITE_OFF", "OVERRIDE_RELEASE"]
    resolution_notes: str = Field(..., min_length=2, max_length=1000)
