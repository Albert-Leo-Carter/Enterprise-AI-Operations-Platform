"""LangGraph State schema for ReconcileX exception root-cause attribution."""

from __future__ import annotations

from operator import add
from typing import Annotated, Any, Literal, TypedDict


class EvidenceItem(TypedDict):
    source_table: str
    record_id: str
    system_type: str
    summary: str
    key_fields: dict[str, str]


class SuggestedAction(TypedDict):
    action_type: Literal[
        "MANUAL_ADJUSTMENT",
        "WRITE_OFF_FEE",
        "MARK_CROSS_PERIOD",
        "IGNORE_DUPLICATE",
        "REQUEST_REIMPORT",
        "TRIGGER_ERP_SYNC",
        "ESCALATE_MANUAL_INVESTIGATION",
    ]
    adjustment_amount: str
    rationale: str
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    required_approval_levels: int


class ReconcileExceptionState(TypedDict, total=False):
    # Immutable context injected by deterministic engine
    tenant_id: str
    job_id: str
    exception_id: str
    exception_type: str
    severity: str
    primary_business_key: str
    expected_amount: str
    actual_amount: str
    diff_amount: str
    diff_detail: dict[str, Any]
    approval_policy: dict[str, Any]
    rule_id: str
    related_tx_ids: dict[str, list[str]]

    # Read-only evidence gathering state
    left_records: list[dict[str, Any]]
    right_records: list[dict[str, Any]]
    third_records: list[dict[str, Any]]
    evidence_items: Annotated[list[EvidenceItem], add]
    historical_cases: list[dict[str, Any]]
    rule_metadata: dict[str, Any]
    tool_call_count: int

    # AI reasoning output (draft ONLY)
    root_cause_category: str | None
    root_cause_summary: str | None
    confidence_score: str | None
    cited_record_ids: list[str]
    suggested_actions: list[SuggestedAction]
    model_name: str
    token_usage: dict[str, Any]
    provider_source: str
    fallback_reason: str | None

    # Deterministic safety guardrails & HITL state
    guardrail_passed: bool
    guardrail_errors: list[str]
    human_approval_status: Literal["PENDING", "APPROVED", "REJECTED"]
    approved_resolution_id: str | None
    final_status: str
