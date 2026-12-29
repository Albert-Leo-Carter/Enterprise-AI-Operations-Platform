"""Structured, timeout-bounded, zero-secret-leak readiness checks reusing `shared/platform_core`."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.core.config import Settings
from app.core.db import get_engine
from app.core.security import sanitize_url_no_userinfo
from app.runtime.coordinator import OrchCoordinator, get_orch_coordinator

_parents = Path(__file__).resolve().parents
for _candidate in (
    Path("/shared/platform_core"),
    *([_parents[4] / "shared" / "platform_core"] if len(_parents) > 4 else []),
):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from eaop_platform_core.health import evaluate_readiness_checks  # noqa: E402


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
        return {"status": "error", "latency_ms": round((time.perf_counter() - started) * 1000.0, 2), "reason": "timeout"}
    except SQLAlchemyTimeoutError:
        return {"status": "error", "latency_ms": round((time.perf_counter() - started) * 1000.0, 2), "reason": "pool_exhausted"}
    except Exception:
        return {"status": "error", "latency_ms": round((time.perf_counter() - started) * 1000.0, 2), "reason": "connection_error"}


async def _probe_redis(
    settings: Settings,
    timeout_seconds: float,
    coordinator: OrchCoordinator | None = None,
) -> tuple[dict[str, Any], bool]:
    redis_url = (settings.REDIS_URL or "").strip()
    configured = redis_url.startswith(("redis://", "rediss://"))
    required = configured if settings.HEALTH_REQUIRE_REDIS is None else bool(settings.HEALTH_REQUIRE_REDIS)

    started = time.perf_counter()
    if not configured:
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if required:
            return ({"status": "error", "latency_ms": elapsed_ms, "required": True, "reason": "not_configured"}, True)
        return ({"status": "in_memory_fallback", "latency_ms": elapsed_ms, "required": False, "reason": None}, False)

    active_coord = coordinator or get_orch_coordinator()
    if active_coord.redis_url != redis_url:
        await active_coord.reset_connection()
        active_coord.redis_url = redis_url

    status, reason = await active_coord.probe_health(timeout_seconds=timeout_seconds)
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return ({"status": status, "latency_ms": elapsed_ms, "required": required, "reason": reason}, required)


async def evaluate_readiness(settings: Settings) -> tuple[int, dict[str, Any]]:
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
        extra_fields={
            "model_gateway": sanitize_url_no_userinfo(settings.MODEL_GATEWAY_URL),
            "agent_engine": sanitize_url_no_userinfo(settings.AGENT_ENGINE_URL),
        },
        extra_checks={
            "iam": {"mode": "jwks_cached", "configured": bool((settings.IAM_BASE_URL or "").strip())},
        },
    )
