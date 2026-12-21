from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import MoneyDecimal, ZERO_DECIMAL


class ReconciliationRuleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    recon_scope: Literal["ORDER_PAYMENT", "ORDER_ERP", "PAYMENT_ERP", "THREE_WAY"]
    left_source_id: UUID
    right_source_id: UUID
    third_source_id: UUID | None = None
    amount_field: Literal["gross_amount", "net_amount"] = "gross_amount"
    amount_tolerance: MoneyDecimal = ZERO_DECIMAL
    enable_1_to_n: bool = True
    enable_n_to_1: bool = True
    enable_subset_match: bool = False
    cross_period_days: int = Field(default=1, ge=0, le=31)
    carryover_window_days: int = Field(default=31, ge=0, le=365)
    match_key_config: dict[str, Any] = Field(default_factory=dict)
    status_compatibility_matrix: dict[str, list[str]] = Field(default_factory=dict)


class ReconciliationRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    amount_tolerance: MoneyDecimal | None = None
    enable_1_to_n: bool | None = None
    enable_n_to_1: bool | None = None
    enable_subset_match: bool | None = None
    cross_period_days: int | None = Field(default=None, ge=0, le=31)
    carryover_window_days: int | None = Field(default=None, ge=0, le=365)
    is_active: bool | None = None


class ReconciliationRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    name: str
    recon_scope: str
    left_source_id: UUID
    right_source_id: UUID
    third_source_id: UUID | None
    amount_field: str
    amount_tolerance: MoneyDecimal
    enable_1_to_n: bool
    enable_n_to_1: bool
    enable_subset_match: bool
    cross_period_days: int
    carryover_window_days: int = 31
    match_key_config: dict[str, Any]
    status_compatibility_matrix: dict[str, Any]
    version: int
    is_active: bool
    created_at: datetime


class ReconciliationJobCreate(BaseModel):
    rule_id: UUID
    biz_date_start: date
    biz_date_end: date
    input_batch_ids: dict[str, list[UUID]]


class ReconciliationJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    rule_id: UUID
    rule_snapshot: dict[str, Any]
    input_batch_ids: dict[str, Any]
    biz_date_start: date
    biz_date_end: date
    idempotency_key: str
    status: str
    current_stage: str
    left_total_count: int
    right_total_count: int
    left_total_amount: MoneyDecimal
    right_total_amount: MoneyDecimal
    matched_count: int
    matched_amount: MoneyDecimal
    exception_count: int
    unresolved_exception_count: int
    net_diff_amount: MoneyDecimal
    carryover_settled_count: int = 0
    carryover_settled_amount: MoneyDecimal = ZERO_DECIMAL
    started_at: datetime | None
    finished_at: datetime | None
    created_by: UUID
    created_at: datetime


class MatchItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    transaction_id: UUID
    side: str
    allocated_amount: MoneyDecimal


class ReconciliationMatchResponse(BaseModel):
    id: UUID
    job_id: UUID
    match_relation: str
    match_stage: str
    match_status: str
    match_key_value: str
    left_amount: MoneyDecimal
    right_amount: MoneyDecimal
    diff_amount: MoneyDecimal
    items: list[MatchItemResponse]


class JobSummaryReport(BaseModel):
    job_id: UUID
    rule_name: str
    recon_scope: str
    status: str
    biz_date_start: date
    biz_date_end: date
    left_total_count: int
    right_total_count: int
    left_total_amount: MoneyDecimal
    right_total_amount: MoneyDecimal
    matched_count: int
    matched_amount: MoneyDecimal
    match_rate_pct: str
    exception_count: int
    unresolved_exception_count: int
    net_diff_amount: MoneyDecimal
    carryover_settled_count: int = 0
    carryover_settled_amount: MoneyDecimal = ZERO_DECIMAL
    exception_breakdown: dict[str, int]
    relation_breakdown: dict[str, int]
