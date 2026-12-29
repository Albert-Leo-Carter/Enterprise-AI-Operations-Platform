"""Prometheus metrics for EAOP Workflow Engine & Multi-Level Approval Center."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

WF_INSTANCES_STARTED = Counter(
    "eaop_wf_instances_started_total",
    "Total workflow instances started",
    ["workflow_code", "status"],
)
WF_CHECKPOINTS_SAVED = Counter(
    "eaop_wf_checkpoints_saved_total",
    "Total workflow checkpoints persisted",
    ["workflow_code"],
)
APPR_REQUESTS_CREATED = Counter(
    "eaop_appr_requests_created_total",
    "Total approval requests created",
    ["source_app", "currency"],
)
APPR_DECISIONS_TOTAL = Counter(
    "eaop_appr_decisions_total",
    "Total approval decisions recorded",
    ["action"],
)
APPR_SECURITY_BLOCKS = Counter(
    "eaop_appr_security_blocks_total",
    "Total approval security policy blocks (sod, snapshot_tamper, delegation_escalation, ssrf)",
    ["reason"],
)
APPR_WEBHOOK_DISPATCHES = Counter(
    "eaop_appr_webhook_dispatches_total",
    "Total approval callback webhook dispatches",
    ["outcome"],
)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
