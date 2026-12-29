"""Prometheus metrics for EAOP Unified Data Platform (`eaop_data_*`)."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

DATA_REGISTRY = CollectorRegistry()

DATA_SYNC_RUNS_TOTAL = Counter(
    "eaop_data_sync_runs_total",
    "Total data integration sync runs by connector type and status",
    ["connector_type", "status"],
    registry=DATA_REGISTRY,
)

DATA_QUALITY_RUNS_TOTAL = Counter(
    "eaop_data_quality_runs_total",
    "Total data quality profiling runs by status",
    ["status"],
    registry=DATA_REGISTRY,
)

DATA_QUALITY_SCORE_HISTOGRAM = Histogram(
    "eaop_data_quality_score_ratio",
    "Distribution of data quality evaluation scores (0.0 to 1.0)",
    buckets=(0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 1.0),
    registry=DATA_REGISTRY,
)

DATA_GOVERNANCE_EVENTS_TOTAL = Counter(
    "eaop_data_governance_events_total",
    "Total governance policy changes and share access evaluations",
    ["event_type", "decision"],
    registry=DATA_REGISTRY,
)

DATA_LINEAGE_QUERIES_TOTAL = Counter(
    "eaop_data_lineage_queries_total",
    "Total lineage impact analysis and provenance queries",
    ["query_type"],
    registry=DATA_REGISTRY,
)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(DATA_REGISTRY), CONTENT_TYPE_LATEST
