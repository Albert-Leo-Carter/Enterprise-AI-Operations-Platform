"""Prometheus telemetry counters & histograms for RAG, Memory, and Tool Registry."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

REGISTRY = CollectorRegistry()

RAG_QUERIES_TOTAL = Counter(
    "eaop_m6_rag_queries_total",
    "Total RAG hybrid retrieval queries",
    ["vector_backend", "rerank_used"],
    registry=REGISTRY,
)

RAG_QUERY_LATENCY_MS = Histogram(
    "eaop_m6_rag_query_latency_ms",
    "RAG hybrid retrieval latency in milliseconds",
    buckets=(10, 25, 50, 100, 250, 500, 1000, 2500, 5000),
    registry=REGISTRY,
)

MEMORY_OPS_TOTAL = Counter(
    "eaop_m6_memory_ops_total",
    "Total 5-layer memory operations",
    ["action", "memory_type"],
    registry=REGISTRY,
)

TOOL_INVOCATIONS_TOTAL = Counter(
    "eaop_m6_tool_invocations_total",
    "Total Tool Registry invocations by protocol and outcome",
    ["protocol", "status"],
    registry=REGISTRY,
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
