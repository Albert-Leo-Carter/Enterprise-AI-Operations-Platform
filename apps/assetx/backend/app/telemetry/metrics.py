"""Prometheus metrics for EAOP AssetX (`eaop_assetx_*`)."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, generate_latest

ASSETX_REGISTRY = CollectorRegistry()

ASSETX_ASSET_TRANSITIONS_TOTAL = Counter(
    "eaop_assetx_asset_transitions_total",
    "Total fixed/intangible asset lifecycle state machine transitions",
    ["from_status", "to_status"],
    registry=ASSETX_REGISTRY,
)

ASSETX_DEPRECIATION_RUNS_TOTAL = Counter(
    "eaop_assetx_depreciation_runs_total",
    "Total monthly depreciation accrual runs",
    ["method", "idempotent_replay"],
    registry=ASSETX_REGISTRY,
)

ASSETX_TRANSFERS_TOTAL = Counter(
    "eaop_assetx_transfers_total",
    "Total asset transfer lifecycle transitions",
    ["action"],
    registry=ASSETX_REGISTRY,
)

ASSETX_DISPOSALS_TOTAL = Counter(
    "eaop_assetx_disposals_total",
    "Total asset disposal lifecycle transitions",
    ["action"],
    registry=ASSETX_REGISTRY,
)

ASSETX_AI_INSIGHTS_TOTAL = Counter(
    "eaop_assetx_ai_insights_total",
    "Total AI asset utilization and residual value insights",
    ["source_mode", "utilization_rating"],
    registry=ASSETX_REGISTRY,
)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(ASSETX_REGISTRY), CONTENT_TYPE_LATEST
