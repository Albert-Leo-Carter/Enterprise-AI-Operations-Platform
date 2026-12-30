"""Prometheus metrics for EAOP IndustrialX (`eaop_indx_*`)."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, generate_latest

INDX_REGISTRY = CollectorRegistry()

INDX_EQUIPMENT_TRANSITIONS_TOTAL = Counter(
    "eaop_indx_equipment_transitions_total",
    "Total equipment asset state machine transitions",
    ["from_status", "to_status"],
    registry=INDX_REGISTRY,
)

INDX_TELEMETRY_INGESTED_TOTAL = Counter(
    "eaop_indx_telemetry_ingested_total",
    "Total industrial sensor telemetry records ingested",
    ["metric_type", "anomaly_detected"],
    registry=INDX_REGISTRY,
)

INDX_WORK_ORDERS_TOTAL = Counter(
    "eaop_indx_work_orders_total",
    "Total predictive maintenance work order lifecycle transitions",
    ["action", "priority"],
    registry=INDX_REGISTRY,
)

INDX_AI_DIAGNOSTICS_TOTAL = Counter(
    "eaop_indx_ai_diagnostics_total",
    "Total AI industrial fault root-cause diagnostics",
    ["source_mode", "severity"],
    registry=INDX_REGISTRY,
)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(INDX_REGISTRY), CONTENT_TYPE_LATEST
