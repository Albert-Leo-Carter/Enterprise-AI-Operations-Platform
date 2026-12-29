from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.decimal_utils import MoneyDecimal, ZERO_DECIMAL


class ReconciliationExceptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    job_id: UUID
    match_id: UUID | None
    exception_type: str
    severity: str
    primary_business_key: str
    related_tx_ids: dict[str, Any]
    expected_amount: MoneyDecimal
    actual_amount: MoneyDecimal
    diff_amount: MoneyDecimal
    diff_detail: dict[str, Any]
    status: str
    assigned_to: UUID | None
    version: int
    created_at: datetime
    updated_at: datetime


class AiAnalysisRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    exception_id: UUID
    langgraph_thread_id: str
    status: str
    root_cause_category: str | None
    root_cause_summary: str | None
    evidence_chain: list[dict[str, Any]]
    suggested_actions: list[dict[str, Any]]
    confidence_score: str | None
    guardrail_report: dict[str, Any]
    model_name: str
    token_usage: dict[str, Any]
    created_at: datetime


class ResolutionCreate(BaseModel):
    action_type: Literal[
        "MANUAL_ADJUSTMENT",
        "WRITE_OFF_FEE",
        "MARK_CROSS_PERIOD",
        "IGNORE_DUPLICATE",
        "REQUEST_REIMPORT",
        "TRIGGER_ERP_SYNC",
    ]
    adjustment_amount: MoneyDecimal = ZERO_DECIMAL
    reason: str = Field(..., min_length=2, max_length=2000)
    attachments: list[str] = Field(default_factory=list)
    ai_analysis_id: UUID | None = None


class ApprovalRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    resolution_id: UUID
    approval_level: int
    approver_id: UUID
    decision: str
    comment: str | None
    snapshot_hash: str
    decided_at: datetime


class ExceptionResolutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    exception_id: UUID
    ai_analysis_id: UUID | None
    action_type: str
    adjustment_amount: MoneyDecimal
    reason: str
    attachments: list[str]
    risk_level: str
    required_approval_levels: int
    current_approval_level: int
    status: str
    proposer_id: UUID
    version: int
    created_at: datetime
    approvals: list[ApprovalRecordResponse] = Field(default_factory=list)


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    comment: str | None = Field(default=None, max_length=1000)


class ResolutionVoidRequest(BaseModel):
    reason: str = Field(default="Voided by operator", min_length=2, max_length=1000)


class ReverificationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_id: UUID
    exception_id: UUID | None
    resolution_id: UUID | None
    before_diff_amount: MoneyDecimal
    after_diff_amount: MoneyDecimal
    verify_result: str
    verify_detail: dict[str, Any]
    triggered_by: UUID
    created_at: datetime


class ExceptionDetailResponse(BaseModel):
    exception: ReconciliationExceptionResponse
    transactions: dict[str, list[dict[str, Any]]]
    ai_analyses: list[AiAnalysisRunResponse]
    resolutions: list[ExceptionResolutionResponse]
    reverifications: list[ReverificationRunResponse]
