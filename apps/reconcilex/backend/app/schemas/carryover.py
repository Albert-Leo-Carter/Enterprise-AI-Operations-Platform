from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import MoneyDecimal, ZERO_DECIMAL


class CrossPeriodCarryoverResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    origin_job_id: UUID
    origin_exception_id: UUID
    origin_resolution_id: UUID | None
    origin_batch_resolution_id: UUID | None
    rule_id: UUID
    recon_scope: str
    pair_scope: str
    anchor_side: str
    waiting_side: str
    anchor_data_source_id: UUID
    waiting_data_source_id: UUID
    origin_tx_id: UUID
    match_business_key: str
    match_parent_key: str | None
    match_external_key: str | None
    currency: str
    expected_amount: MoneyDecimal
    origin_biz_date: date
    target_settle_date: date
    status: str
    settled_job_id: UUID | None
    settled_match_id: UUID | None
    settled_tx_ids: list[str]
    settled_amount: MoneyDecimal | None
    settled_diff_amount: MoneyDecimal | None
    settled_at: datetime | None
    settled_biz_date: date | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class CarryoverSummaryResponse(BaseModel):
    open_count: int = 0
    open_amount: MoneyDecimal = ZERO_DECIMAL
    settled_count: int = 0
    settled_amount: MoneyDecimal = ZERO_DECIMAL
    expired_count: int = 0
    expired_amount: MoneyDecimal = ZERO_DECIMAL
    cancelled_count: int = 0


class CarryoverReopenRequest(BaseModel):
    reason: str = Field(..., min_length=2, max_length=1000)
