"""Standardized Prometheus metrics registry for EAOP M7 Unified AI Observability."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest

REGISTRY = CollectorRegistry()

SPANS_INGESTED_TOTAL = Counter(
    "eaop_obs_spans_ingested_total",
    "Total AI trace spans ingested across M3/M4/M5/M6 modules",
    ["source_module", "status"],
    registry=REGISTRY,
)

SPAN_LATENCY_MS = Histogram(
    "eaop_obs_span_latency_ms",
    "Observed AI span latency in milliseconds",
    ["source_module"],
    buckets=(10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000),
    registry=REGISTRY,
)

TOKENS_RECORDED_TOTAL = Counter(
    "eaop_obs_tokens_recorded_total",
    "Total AI tokens recorded in observability ledger",
    ["source_module", "token_type"],
    registry=REGISTRY,
)

ALERTS_TRIGGERED_TOTAL = Counter(
    "eaop_obs_alerts_triggered_total",
    "Total observability alerts triggered by metric type and severity",
    ["metric_type", "severity"],
    registry=REGISTRY,
)

EVAL_RUNS_TOTAL = Counter(
    "eaop_obs_eval_runs_total",
    "Total Golden Dataset evaluation runs executed",
    ["target_module", "status"],
    registry=REGISTRY,
)

EVAL_LATEST_ACCURACY = Gauge(
    "eaop_obs_eval_latest_accuracy",
    "Latest Golden Dataset evaluation accuracy ratio (0.0-1.0)",
    ["target_module"],
    registry=REGISTRY,
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
