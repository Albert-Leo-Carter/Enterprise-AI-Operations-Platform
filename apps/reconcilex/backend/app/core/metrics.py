"""Enterprise Prometheus observability & metrics registry (V1.2.1).

Design invariants:
- Cardinality protection: HTTP route labels ALWAYS use matched FastAPI route templates
  (e.g. `/api/v1/recon-jobs/{job_id}`) or `__unmatched__` for 404 probes, preventing UUID label explosion.
- Multi-worker accuracy: supports `PROMETHEUS_MULTIPROC_DIR` for Uvicorn `--workers > 1` deployments
  via `prometheus_client.multiprocess.MultiProcessCollector`.
- Access boundary (Fail-Closed):
  - If `METRICS_AUTH_TOKEN` is set, requires exact constant-time `Authorization: Bearer <token>`.
  - Outside development/testing without `METRICS_AUTH_TOKEN`, only direct loopback / RFC1918
    private network scrapes without `X-Forwarded-For` are allowed (Nginx returns 403 on `/metrics`).
"""

from __future__ import annotations

import hmac
import ipaddress
import os
from typing import Any

from fastapi import Request
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)
from prometheus_client.core import GaugeMetricFamily
import redis as redis_lib

from app.core.config import get_settings

CELERY_QUEUE_NAMES: tuple[str, ...] = (
    "q_ingest",
    "q_reconcile",
    "q_ai_analysis",
    "q_reverify",
)

# --- Process / Multi-process Metrics ---
HTTP_REQUESTS_TOTAL = Counter(
    "reconcilex_http_requests_total",
    "Total HTTP requests handled by ReconcileX API",
    ["method", "route", "status_class"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "reconcilex_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 60.0),
)

HTTP_IN_PROGRESS_REQUESTS = Gauge(
    "reconcilex_http_in_progress_requests",
    "Number of in-flight HTTP requests",
    ["method"],
    multiprocess_mode="livesum",
)

INGEST_ROWS_TOTAL = Counter(
    "reconcilex_ingest_rows_total",
    "Standardized rows processed during ingestion",
    ["system_type", "outcome"],
)

RECON_JOBS_TOTAL = Counter(
    "reconcilex_recon_jobs_total",
    "Reconciliation jobs finished by scope and status",
    ["scope", "status"],
)

RECON_DURATION_SECONDS = Histogram(
    "reconcilex_recon_duration_seconds",
    "Deterministic DuckDB reconciliation execution duration in seconds",
    ["scope"],
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 15.0, 30.0, 60.0, 120.0, 180.0, 300.0),
)

CONNECTOR_RUNS_TOTAL = Counter(
    "reconcilex_connector_runs_total",
    "Automated data connector executions by type and final status",
    ["connector_type", "status"],
)

COLD_ARCHIVE_BYTES_SAVED_TOTAL = Counter(
    "reconcilex_cold_archive_bytes_saved_total",
    "Cumulative bytes saved by verified ZSTD cold Parquet archival",
    ["backend"],
)


def normalize_route_label(request: Request) -> str:
    """Return bounded FastAPI route template to prevent high-cardinality UUID label explosion."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str) and path:
        return path
    return "__unmatched__"


def status_class_label(status_code: int) -> str:
    return f"{int(status_code) // 100}xx"


def record_http_request(method: str, route: str, status_code: int, duration_seconds: float) -> None:
    HTTP_REQUESTS_TOTAL.labels(
        method=method.upper(),
        route=route,
        status_class=status_class_label(status_code),
    ).inc()
    HTTP_REQUEST_DURATION_SECONDS.labels(
        method=method.upper(),
        route=route,
    ).observe(max(duration_seconds, 0.0))


def record_ingest_rows(system_type: str, *, valid: int, duplicate: int, error: int) -> None:
    st = (system_type or "UNKNOWN").upper()
    if valid > 0:
        INGEST_ROWS_TOTAL.labels(system_type=st, outcome="valid").inc(valid)
    if duplicate > 0:
        INGEST_ROWS_TOTAL.labels(system_type=st, outcome="duplicate").inc(duplicate)
    if error > 0:
        INGEST_ROWS_TOTAL.labels(system_type=st, outcome="error").inc(error)


def record_recon_job(scope: str, status: str, duration_seconds: float | None = None) -> None:
    sc = (scope or "UNKNOWN").upper()
    st = (status or "UNKNOWN").upper()
    RECON_JOBS_TOTAL.labels(scope=sc, status=st).inc()
    if duration_seconds is not None and duration_seconds >= 0:
        RECON_DURATION_SECONDS.labels(scope=sc).observe(duration_seconds)


def record_connector_run(connector_type: str, status: str) -> None:
    CONNECTOR_RUNS_TOTAL.labels(
        connector_type=(connector_type or "UNKNOWN").upper(),
        status=(status or "UNKNOWN").upper(),
    ).inc()


def record_cold_archive_saved(backend: str, saved_bytes: int) -> None:
    if saved_bytes > 0:
        COLD_ARCHIVE_BYTES_SAVED_TOTAL.labels(backend=(backend or "LOCAL_COLD").upper()).inc(saved_bytes)


def _is_private_or_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host in ("localhost", "testclient"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def is_metrics_request_authorized(request: Request) -> tuple[bool, int]:
    """Fail-closed authorization gate for `/metrics` scraping."""
    settings = get_settings()
    if not settings.METRICS_ENABLED:
        return False, 404

    token = settings.METRICS_AUTH_TOKEN.strip()
    if token:
        auth_header = request.headers.get("Authorization", "").strip()
        if not auth_header.startswith("Bearer "):
            return False, 401
        provided = auth_header[7:].strip()
        if not provided or not hmac.compare_digest(provided, token):
            return False, 403
        return True, 200

    # No explicit token: allow in dev/testing; in production allow ONLY direct private/loopback scrapes
    if settings.APP_ENV.lower() in ("development", "testing"):
        return True, 200

    if request.headers.get("X-Forwarded-For"):
        return False, 403

    client_host = request.client.host if request.client else None
    if _is_private_or_loopback_host(client_host):
        return True, 200
    return False, 403


def collect_db_pool_stats(async_engine: Any) -> dict[str, int]:
    """Read SQLAlchemy connection pool utilization safely across QueuePool and NullPool/StaticPool."""
    pool = getattr(getattr(async_engine, "sync_engine", async_engine), "pool", None)
    if pool is None:
        return {}
    stats: dict[str, int] = {}
    for attr, key in (("checkedin", "checked_in"), ("checkedout", "checked_out"), ("overflow", "overflow")):
        fn = getattr(pool, attr, None)
        if callable(fn):
            try:
                stats[key] = max(int(fn()), 0)
            except Exception:
                pass
    return stats


def collect_celery_queue_depths() -> dict[str, int]:
    """Query live Redis broker list length (LLEN) for each Celery queue."""
    settings = get_settings()
    broker_url = settings.CELERY_BROKER_URL
    if not broker_url.startswith(("redis://", "rediss://")):
        return {}
    client = None
    try:
        client = redis_lib.from_url(broker_url, socket_connect_timeout=1, socket_timeout=1)
        pipe = client.pipeline(transaction=False)
        for q in CELERY_QUEUE_NAMES:
            pipe.llen(q)
        lengths = pipe.execute()
        return {q: int(length or 0) for q, length in zip(CELERY_QUEUE_NAMES, lengths)}
    except Exception:
        return {}
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


class _LiveRuntimeCollector:
    """Ephemeral scrape-time collector emitting live dependency, pool, and queue depth gauges."""

    def __init__(
        self,
        *,
        db_ok: bool,
        redis_ok: bool,
        pool_stats: dict[str, int],
        queue_depths: dict[str, int],
    ) -> None:
        self._db_ok = db_ok
        self._redis_ok = redis_ok
        self._pool_stats = pool_stats
        self._queue_depths = queue_depths

    def collect(self):
        dep = GaugeMetricFamily(
            "reconcilex_dependency_up",
            "Live dependency connectivity status (1=up, 0=down)",
            labels=["dependency"],
        )
        dep.add_metric(["postgres"], 1.0 if self._db_ok else 0.0)
        dep.add_metric(["redis"], 1.0 if self._redis_ok else 0.0)
        yield dep

        if self._pool_stats:
            pool_g = GaugeMetricFamily(
                "reconcilex_db_pool_connections",
                "SQLAlchemy async database connection pool state",
                labels=["state"],
            )
            for state, val in self._pool_stats.items():
                pool_g.add_metric([state], float(val))
            yield pool_g

        if self._queue_depths:
            q_g = GaugeMetricFamily(
                "reconcilex_celery_queue_depth",
                "Number of queued tasks waiting in Redis Celery broker queues",
                labels=["queue"],
            )
            for q_name, depth in self._queue_depths.items():
                q_g.add_metric([q_name], float(depth))
            yield q_g


def render_prometheus_metrics(
    *,
    db_ok: bool,
    redis_ok: bool,
    pool_stats: dict[str, int],
    queue_depths: dict[str, int],
) -> tuple[bytes, str]:
    """Render Prometheus text payload, aggregating across workers when PROMETHEUS_MULTIPROC_DIR is set."""
    live_collector = _LiveRuntimeCollector(
        db_ok=db_ok,
        redis_ok=redis_ok,
        pool_stats=pool_stats,
        queue_depths=queue_depths,
    )
    multiproc_dir = os.environ.get("PROMETHEUS_MULTIPROC_DIR") or get_settings().PROMETHEUS_MULTIPROC_DIR
    if multiproc_dir and os.path.isdir(multiproc_dir):
        reg = CollectorRegistry()
        multiprocess.MultiProcessCollector(reg, path=multiproc_dir)
        reg.register(live_collector)
        return generate_latest(reg), CONTENT_TYPE_LATEST

    # Single-process mode: combine process registry + fresh live runtime gauges cleanly
    base_bytes = generate_latest(REGISTRY)
    live_reg = CollectorRegistry()
    live_reg.register(live_collector)
    live_bytes = generate_latest(live_reg)
    return base_bytes + live_bytes, CONTENT_TYPE_LATEST
