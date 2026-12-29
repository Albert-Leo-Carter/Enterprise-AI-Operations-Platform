"""Prometheus metrics for EAOP SupplyChainX (`eaop_scx_*`)."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, generate_latest

SCX_REGISTRY = CollectorRegistry()

SCX_SUPPLIER_TRANSITIONS_TOTAL = Counter(
    "eaop_scx_supplier_transitions_total",
    "Total supplier lifecycle status transitions",
    ["from_status", "to_status"],
    registry=SCX_REGISTRY,
)

SCX_PO_EVENTS_TOTAL = Counter(
    "eaop_scx_purchase_order_events_total",
    "Total purchase order lifecycle events by currency and status",
    ["currency", "status"],
    registry=SCX_REGISTRY,
)

SCX_RECEIPT_MATCH_TOTAL = Counter(
    "eaop_scx_receipt_three_way_match_total",
    "Total goods receipt 3-way match outcomes",
    ["match_status"],
    registry=SCX_REGISTRY,
)

SCX_INVENTORY_MOVEMENTS_TOTAL = Counter(
    "eaop_scx_inventory_movements_total",
    "Total real-time inventory ledger movements by movement type",
    ["movement_type"],
    registry=SCX_REGISTRY,
)

SCX_ALERTS_DETECTED_TOTAL = Counter(
    "eaop_scx_inventory_alerts_detected_total",
    "Total safety stock, stockout, and slow-moving alerts detected",
    ["alert_type", "severity"],
    registry=SCX_REGISTRY,
)

SCX_RISK_ASSESSMENTS_TOTAL = Counter(
    "eaop_scx_risk_assessments_total",
    "Total supply chain risk assessments by source mode and severity",
    ["source_mode", "severity"],
    registry=SCX_REGISTRY,
)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(SCX_REGISTRY), CONTENT_TYPE_LATEST
