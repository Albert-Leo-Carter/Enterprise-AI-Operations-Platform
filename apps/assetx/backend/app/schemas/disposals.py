"""Schemas for Domain 3B: Asset Disposals (`/api/v1/assetx/disposals`)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class DisposalCreateRequest(BaseModel):
    disposal_number: str = Field(..., min_length=2, max_length=64)
    asset_id: UUID
    disposal_type: Literal["SCRAP", "SALE", "WRITE_OFF"] = "SCRAP"
    disposal_reason: str = Field(..., min_length=2, max_length=512)
    proceeds_amount: str | int | float = Field(default="0.000000")
    proceeds_currency: str | None = Field(default=None, min_length=3, max_length=8)
    requires_group_approval: bool = True


class DisposalApprovalDecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    expected_snapshot_sha256: str = Field(..., min_length=64, max_length=64)
    notes: str = Field(default="", max_length=512)


class DisposalReceiptRequest(BaseModel):
    receipt_ref: str = Field(..., min_length=3, max_length=128)
    receipt_sha256: str = Field(..., min_length=64, max_length=64)


class DisposalCompleteRequest(BaseModel):
    completion_notes: str = Field(default="", max_length=2000)
