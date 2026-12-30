"""Schemas for Domain 3A: Cross-Department Asset Transfers (`/api/v1/assetx/transfers`)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class TransferCreateRequest(BaseModel):
    transfer_number: str = Field(..., min_length=2, max_length=64)
    asset_id: UUID
    to_department: str = Field(..., min_length=2, max_length=64)
    to_custodian: str = Field(default="", max_length=120)
    reason: str = Field(default="", max_length=512)
    force_group_approval: bool = False


class TransferApprovalDecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    expected_snapshot_sha256: str = Field(..., min_length=64, max_length=64)
    notes: str = Field(default="", max_length=512)


class HandoverReceiptRequest(BaseModel):
    receipt_ref: str = Field(..., min_length=3, max_length=128)
    receipt_sha256: str = Field(..., min_length=64, max_length=64)


class TransferCompleteRequest(BaseModel):
    completion_notes: str = Field(default="", max_length=2000)
