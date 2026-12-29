"""Group-wide readiness evaluation helper (fixes C2R-01 HEALTH_REQUIRE_REDIS=false semantics)."""

from __future__ import annotations

from typing import Any


def evaluate_readiness_checks(
    *,
    service_name: str,
    db_check: dict[str, Any],
    redis_check: dict[str, Any],
    redis_required: bool,
    extra_fields: dict[str, Any] | None = None,
    extra_checks: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Compute HTTP status code (200/503) and structured readiness payload.

    When `redis_required` is False, Redis failures are still reported in `checks.redis`
    for diagnostics, but do NOT block overall readiness (fixes C2R-01).
    """
    db_ok = db_check.get("status") == "ok"
    redis_ok = (redis_check.get("status") == "ok") if redis_required else True
    ready = db_ok and redis_ok

    checks: dict[str, Any] = {
        "database": db_check,
        "redis": redis_check,
    }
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
