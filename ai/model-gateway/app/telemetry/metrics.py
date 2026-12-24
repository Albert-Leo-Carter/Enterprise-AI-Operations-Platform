"""Prometheus telemetry metrics for EAOP Model Gateway (internal `/metrics` only)."""

from __future__ import annotations

from decimal import Decimal

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

GATEWAY_CALLS_TOTAL = Counter(
    "eaop_gateway_calls_total",
    "Total LLM invocations processed by EAOP Model Gateway",
    ["provider_type", "model_name", "status"],
)

GATEWAY_TOKENS_TOTAL = Counter(
    "eaop_gateway_tokens_total",
    "Total LLM tokens consumed through EAOP Model Gateway",
    ["provider_type", "model_name", "direction"],
)

GATEWAY_COST_TOTAL = Counter(
    "eaop_gateway_cost_total",
    "Total LLM cost grouped strictly by currency",
    ["provider_type", "model_name", "currency"],
)

GATEWAY_DURATION_SECONDS = Histogram(
    "eaop_gateway_duration_seconds",
    "End-to-end model invocation latency in seconds",
    ["provider_type", "model_name"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)


def record_gateway_call_metric(
    *,
    provider_type: str,
    model_name: str,
    status: str,
    currency: str,
    input_tokens: int,
    output_tokens: int,
    cost_decimal: Decimal,
    duration_ms: int,
) -> None:
    GATEWAY_CALLS_TOTAL.labels(provider_type=provider_type, model_name=model_name, status=status).inc()
    if input_tokens > 0:
        GATEWAY_TOKENS_TOTAL.labels(provider_type=provider_type, model_name=model_name, direction="input").inc(input_tokens)
    if output_tokens > 0:
        GATEWAY_TOKENS_TOTAL.labels(provider_type=provider_type, model_name=model_name, direction="output").inc(output_tokens)
    if cost_decimal > Decimal("0"):
        GATEWAY_COST_TOTAL.labels(provider_type=provider_type, model_name=model_name, currency=currency).inc(float(cost_decimal))
    GATEWAY_DURATION_SECONDS.labels(provider_type=provider_type, model_name=model_name).observe(max(0.0, duration_ms / 1000.0))


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
