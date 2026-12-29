"""Structured, timeout-bounded, zero-secret-leak readiness checks for Agent Engine (C2R-02)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.core.config import Settings
from app.core.db import get_engine
from app.runtime.coordinator import RunCoordinator, get_run_coordinator

_parents = Path(__file__).resolve().parents
for _candidate in (
    Path("/shared/platform_core"),
    *([_parents[4] / "shared" / "platform_core"] if len(_parents) > 4 else []),
):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

try:
    from eaop_platform_core.health import evaluate_readiness_checks
except ModuleNotFoundError:  # pragma: no cover - fallback when Dockerfile omits shared/platform_core

    def evaluate_readiness_checks(
        *,
        service_name: str,
        db_check: dict[str, Any],
        redis_check: dict[str, Any],
        redis_required: bool,
        extra_fields: dict[str, Any] | None = None,
        extra_checks: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        db_ok = db_check.get("status") == "ok"
        redis_ok = (redis_check.get("status") == "ok") if redis_required else True
        ready = db_ok and redis_ok
        checks: dict[str, Any] = {"database": db_check, "redis": redis_check}
        if extra_checks:
            checks.update(extra_checks)
        payload: dict[str, Any] = {
            "status": "ready" if ready else "degraded",
            "service": service_name,
            "database": db_check.get("status", "error"),
            "redis": redis_check.get("status", "error"),
        }
        if extra_fields:
            payload.update(extra_fields)
        payload["checks"] = checks
        return (200 if ready else 503), payload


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
        await active_coord.reset_connection()
        active_coord.redis_url = redis_url

    status, reason = await active_coord.probe_health(timeout_seconds=timeout_seconds)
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

    return evaluate_readiness_checks(
        service_name=settings.APP_NAME,
        db_check=db_check,
        redis_check=redis_check,
        redis_required=redis_required,
        extra_fields={"model_gateway": _sanitize_url_no_userinfo(settings.MODEL_GATEWAY_URL)},
        extra_checks={
            "iam": {"mode": "jwks_cached", "configured": bool((settings.IAM_BASE_URL or "").strip())},
        },
    )
