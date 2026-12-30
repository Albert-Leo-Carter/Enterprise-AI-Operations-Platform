"""Structured, timeout-bounded readiness probes delegating to `shared/platform_core`."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.core.config import Settings, attach_monorepo_packages
from app.core.db import get_engine
from app.core.redis_coordinator import get_assetx_coordinator

attach_monorepo_packages()

from eaop_platform_core.health import evaluate_readiness_checks  # noqa: E402
from eaop_platform_core.redaction import sanitize_url_no_userinfo  # noqa: E402


async def _probe_database(timeout_seconds: float) -> dict[str, Any]:
    started = time.perf_counter()

    async def _run_select_one() -> None:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(_run_select_one(), timeout=timeout_seconds)
        return {"status": "ok", "latency_ms": round((time.perf_counter() - started) * 1000.0, 2), "reason": None}
    except asyncio.TimeoutError:
        return {"status": "error", "latency_ms": round((time.perf_counter() - started) * 1000.0, 2), "reason": "timeout"}
    except SQLAlchemyTimeoutError:
        return {
            "status": "error",
            "latency_ms": round((time.perf_counter() - started) * 1000.0, 2),
            "reason": "pool_exhausted",
        }
    except Exception:
        return {
            "status": "error",
            "latency_ms": round((time.perf_counter() - started) * 1000.0, 2),
            "reason": "connection_error",
        }


async def _probe_redis(settings: Settings, timeout_seconds: float) -> tuple[dict[str, Any], bool]:
    redis_url = (settings.REDIS_URL or "").strip()
    configured = redis_url.startswith(("redis://", "rediss://"))
    required = configured if settings.HEALTH_REQUIRE_REDIS is None else bool(settings.HEALTH_REQUIRE_REDIS)
    started = time.perf_counter()

    if not configured:
        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        if required:
            return {"status": "error", "latency_ms": elapsed, "required": True, "reason": "not_configured"}, True
        return {"status": "in_memory_fallback", "latency_ms": elapsed, "required": False, "reason": None}, False

    coord = get_assetx_coordinator()
    if coord.redis_url != redis_url:
        await coord.reset_connection()
        coord.redis_url = redis_url

    status, reason = await coord.probe_health(timeout_seconds=timeout_seconds)
    elapsed = round((time.perf_counter() - started) * 1000.0, 2)
    return {"status": status, "latency_ms": elapsed, "required": required, "reason": reason}, required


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
            "iam_endpoint": sanitize_url_no_userinfo(settings.IAM_BASE_URL),
            "approval_endpoint": sanitize_url_no_userinfo(settings.APPROVAL_CENTER_BASE_URL),
            "model_gateway_endpoint": sanitize_url_no_userinfo(settings.MODEL_GATEWAY_BASE_URL),
        },
        extra_checks={"iam": {"mode": "jwks_cached", "configured": bool((settings.IAM_BASE_URL or "").strip())}},
    )
