from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import MoneyDecimal


class AiClusterRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    job_id: UUID
    cluster_id: UUID | None
    langgraph_thread_id: str
    status: str
    sampled_exception_ids: list[str]
    target_exception_count: int
    total_abs_diff_amount: MoneyDecimal
    root_cause_category: str | None
    root_cause_summary: str | None
    evidence_chain: list[dict[str, Any]]
    suggested_actions: list[dict[str, Any]]
    confidence_score: str | None
    guardrail_report: dict[str, Any]
    model_name: str
    token_usage: dict[str, Any]
    created_at: datetime


class ExceptionClusterResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    job_id: UUID
    cluster_key: str
    cluster_label: str
    exception_type: str
    severity: str
    diff_direction: str
    system_pattern: str
    currency: str
    member_count: int
    open_member_count: int = 0
    open_exception_ids: list[UUID] = Field(default_factory=list)
    total_abs_diff_amount: MoneyDecimal
    net_diff_amount: MoneyDecimal
    sample_exception_ids: list[str]
    status: str
    version: int
    created_at: datetime
    updated_at: datetime
    latest_ai_run: AiClusterRunResponse | None = None


class BatchResolutionCreate(BaseModel):
    job_id: UUID
    cluster_id: UUID | None = None
    ai_cluster_run_id: UUID | None = None
    exception_ids: list[UUID] = Field(..., min_length=1, max_length=500)
    action_type: Literal[
        "MANUAL_ADJUSTMENT",
        "WRITE_OFF_FEE",
        "MARK_CROSS_PERIOD",
        "IGNORE_DUPLICATE",
        "REQUEST_REIMPORT",
        "TRIGGER_ERP_SYNC",
    ]
    adjustment_mode: Literal["MATCH_EXCEPTION_DIFF", "ZERO_NON_MONETARY"]
    reason: str = Field(..., min_length=2, max_length=2000)
    attachments: list[str] = Field(default_factory=list)


class BatchApprovalRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    batch_resolution_id: UUID
    approval_level: int
    approver_id: UUID
    decision: str
    comment: str | None
    snapshot_hash: str
    decided_at: datetime


class BatchResolutionItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    exception_id: UUID
    before_diff_amount: MoneyDecimal
    adjustment_amount: MoneyDecimal
    verify_status: str
    error_message: str | None


class BatchResolutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    job_id: UUID
    cluster_id: UUID | None
    ai_cluster_run_id: UUID | None
    exception_type: str
    action_type: str
    adjustment_mode: str
    item_count: int
    total_abs_diff_amount: MoneyDecimal
    total_adjustment_amount: MoneyDecimal
    reason: str
    attachments: list[str]
    risk_level: str
    required_approval_levels: int
    current_approval_level: int
    status: str
    proposer_id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    approvals: list[BatchApprovalRecordResponse] = Field(default_factory=list)
    items: list[BatchResolutionItemResponse] = Field(default_factory=list)
