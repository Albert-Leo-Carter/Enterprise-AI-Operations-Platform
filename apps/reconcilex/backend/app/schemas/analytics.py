from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from app.core.decimal_utils import MoneyDecimal, ZERO_DECIMAL


class DailyReconTrendPoint(BaseModel):
    biz_date: date
    job_count: int = 0
    matched_count: int = 0
    exception_count: int = 0
    matched_amount: MoneyDecimal = ZERO_DECIMAL
    carryover_settled_amount: MoneyDecimal = ZERO_DECIMAL
    net_diff_amount: MoneyDecimal = ZERO_DECIMAL
    match_rate_pct: str = "0.00"


class ExceptionTypeMetric(BaseModel):
    exception_type: str
    count: int = 0
    open_count: int = 0
    abs_diff_amount: MoneyDecimal = ZERO_DECIMAL


class CarryoverAgingBucket(BaseModel):
    bucket: str  # NORMAL | DUE_SOON | OVERDUE
    label: str
    count: int = 0
    amount: MoneyDecimal = ZERO_DECIMAL


class AnalyticsOverviewResponse(BaseModel):
    engine: str = "postgresql"
    window_days: int = 30
    total_jobs: int = 0
    total_batches: int = 0
    completed_batches: int = 0
    active_sources_by_type: dict[str, int] = Field(default_factory=dict)
    total_matched_amount: MoneyDecimal = ZERO_DECIMAL
    total_carryover_settled_amount: MoneyDecimal = ZERO_DECIMAL
    total_net_diff_amount: MoneyDecimal = ZERO_DECIMAL
    overall_match_rate_pct: str = "0.00"
    open_exceptions_count: int = 0
    unresolved_exceptions_count: int = 0
    total_exceptions_count: int = 0
    pending_single_approvals: int = 0
    pending_batch_approvals: int = 0
    carryover_open_count: int = 0
    carryover_open_amount: MoneyDecimal = ZERO_DECIMAL
    carryover_settled_count: int = 0
    carryover_settled_amount: MoneyDecimal = ZERO_DECIMAL
    carryover_expired_count: int = 0
    carryover_expired_amount: MoneyDecimal = ZERO_DECIMAL
    daily_trend: list[DailyReconTrendPoint] = Field(default_factory=list)
    exception_breakdown: list[ExceptionTypeMetric] = Field(default_factory=list)
    carryover_aging: list[CarryoverAgingBucket] = Field(default_factory=list)
