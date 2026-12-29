"""Prometheus metrics for EAOP Multi-Agent Orchestration (M5)."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

_REGISTRY = CollectorRegistry()

ORCH_RUNS_TOTAL = Counter(
    "eaop_orch_runs_total",
    "Total multi-agent orchestration runs by pattern and terminal status",
    ["pattern", "status"],
    registry=_REGISTRY,
)

ORCH_SUBTASKS_TOTAL = Counter(
    "eaop_orch_subtasks_total",
    "Total M4 sub-agent dispatches by status",
    ["status"],
    registry=_REGISTRY,
)

ORCH_A2A_MESSAGES_TOTAL = Counter(
    "eaop_orch_a2a_messages_total",
    "Total A2A envelopes persisted by message type",
    ["message_type"],
    registry=_REGISTRY,
)

ORCH_RUN_DURATION_SECONDS = Histogram(
    "eaop_orch_run_duration_seconds",
    "Wall-clock duration of multi-agent orchestration runs",
    ["pattern"],
    registry=_REGISTRY,
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(_REGISTRY), CONTENT_TYPE_LATEST
