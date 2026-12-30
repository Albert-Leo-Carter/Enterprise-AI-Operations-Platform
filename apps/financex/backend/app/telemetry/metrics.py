"""Prometheus metrics for EAOP FinanceX (`eaop_finx_*`)."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, generate_latest

FINX_REGISTRY = CollectorRegistry()

FINX_CREDIT_OPERATIONS_TOTAL = Counter(
    "eaop_finx_credit_operations_total",
    "Total credit limit ledger operations",
    ["operation", "currency", "outcome"],
    registry=FINX_REGISTRY,
)

FINX_TXN_EVALUATIONS_TOTAL = Counter(
    "eaop_finx_txn_evaluations_total",
    "Total real-time transaction risk evaluations",
    ["decision", "currency"],
    registry=FINX_REGISTRY,
)

FINX_CASES_TOTAL = Counter(
    "eaop_finx_cases_total",
    "Total financial risk cases lifecycle transitions",
    ["action", "severity"],
    registry=FINX_REGISTRY,
)

FINX_AI_ASSESSMENTS_TOTAL = Counter(
    "eaop_finx_ai_assessments_total",
    "Total AI financial risk and compliance assessments",
    ["source_mode", "compliance_status"],
    registry=FINX_REGISTRY,
)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(FINX_REGISTRY), CONTENT_TYPE_LATEST
