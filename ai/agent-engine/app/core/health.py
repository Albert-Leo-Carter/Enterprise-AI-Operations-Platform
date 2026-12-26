"""Structured, timeout-bounded, zero-secret-leak readiness checks for Agent Engine (C2R-02)."""

from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.core.config import Settings
from app.core.db import get_engine
from app.runtime.coordinator import RunCoordinator, get_run_coordinator


def _sanitize_url_no_userinfo(raw_url: str) -> str:
    raw = (raw_url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        if parts.username or parts.password:
            host = parts.hostname or ""
            netloc = f"{host}:{parts.port}" if parts.port else host
            return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except Exception:
        return ""


async def _probe_database(timeout_seconds: float) -> dict[str, Any]:
    started = time.perf_counter()

    async def _run_select_one() -> None:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(_run_select_one(), timeout=timeout_seconds)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {"status": "ok", "latency_ms": elapsed_ms, "reason": None}
    except asyncio.TimeoutError:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {"status": "error", "latency_ms": elapsed_ms, "reason": "timeout"}
    except SQLAlchemyTimeoutError:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {"status": "error", "latency_ms": elapsed_ms, "reason": "pool_exhausted"}
    except Exception:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {"status": "error", "latency_ms": elapsed_ms, "reason": "connection_error"}


async def _probe_redis(
    settings: Settings,
    timeout_seconds: float,
    coordinator: RunCoordinator | None = None,
) -> tuple[dict[str, Any], bool]:
    redis_url = (settings.REDIS_URL or "").strip()
    configured = redis_url.startswith(("redis://", "rediss://"))
    required = configured if settings.HEALTH_REQUIRE_REDIS is None else bool(settings.HEALTH_REQUIRE_REDIS)

    started = time.perf_counter()
    if not configured:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if required:
            return (
                {"status": "error", "latency_ms": elapsed_ms, "required": True, "reason": "not_configured"},
                True,
            )
        return (
            {"status": "in_memory_fallback", "latency_ms": elapsed_ms, "required": False, "reason": None},
            False,
        )

    active_coord = coordinator or get_run_coordinator()
    if active_coord.redis_url != redis_url:
        await active_coord.reset_redis_connection()
        active_coord.redis_url = redis_url

    status, reason = await active_coord.check_health(timeout_seconds=timeout_seconds)
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return (
        {"status": status, "latency_ms": elapsed_ms, "required": required, "reason": reason},
        required,
    )


async def evaluate_readiness(settings: Settings) -> tuple[int, dict[str, Any]]:
    """Run bounded DB + Redis readiness checks without leaking any credentials or tokens."""
    timeout_s = max(0.05, float(settings.HEALTH_CHECK_TIMEOUT_SECONDS))
    db_check, (redis_check, redis_required) = await asyncio.gather(
        _probe_database(timeout_s),
        _probe_redis(settings, timeout_s),
    )

    db_ok = db_check["status"] == "ok"
    redis_ok = (redis_check["status"] == "ok") if redis_required else (redis_check["status"] != "error")
    ready = db_ok and redis_ok

    payload: dict[str, Any] = {
        "status": "ready" if ready else "degraded",
        "service": settings.APP_NAME,
        "database": db_check["status"],
        "redis": redis_check["status"],
        "model_gateway": _sanitize_url_no_userinfo(settings.MODEL_GATEWAY_URL),
        "checks": {
            "database": db_check,
            "redis": redis_check,
            "iam": {"mode": "jwks_cached", "configured": bool((settings.IAM_BASE_URL or "").strip())},
        },
    }
    return (200 if ready else 503), payload
