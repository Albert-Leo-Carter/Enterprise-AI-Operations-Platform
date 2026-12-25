"""Prometheus observability metrics for EAOP Agent Engine."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

_REGISTRY = CollectorRegistry()

AGENT_RUNS_TOTAL = Counter(
    "eaop_ai_agent_runs_total",
    "Total Agent Engine runs partitioned by agent_code and terminal/pause status",
    ["agent_code", "status"],
    registry=_REGISTRY,
)

AGENT_TOKENS_TOTAL = Counter(
    "eaop_ai_agent_tokens_total",
    "Total tokens attributed to Agent Engine runs",
    ["agent_code", "direction"],
    registry=_REGISTRY,
)

AGENT_RUN_DURATION_SECONDS = Histogram(
    "eaop_ai_agent_run_duration_seconds",
    "Agent Engine run duration in seconds",
    ["agent_code"],
    registry=_REGISTRY,
)


def record_agent_run_metric(
    *, agent_code: str, status: str, input_tokens: int, output_tokens: int, duration_seconds: float
) -> None:
    AGENT_RUNS_TOTAL.labels(agent_code=agent_code, status=status).inc()
    if input_tokens > 0:
        AGENT_TOKENS_TOTAL.labels(agent_code=agent_code, direction="input").inc(input_tokens)
    if output_tokens > 0:
        AGENT_TOKENS_TOTAL.labels(agent_code=agent_code, direction="output").inc(output_tokens)
    AGENT_RUN_DURATION_SECONDS.labels(agent_code=agent_code).observe(max(0.0, duration_seconds))


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(_REGISTRY), CONTENT_TYPE_LATEST
