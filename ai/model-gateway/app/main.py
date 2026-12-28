"""FastAPI application entrypoint for EAOP Unified Model Gateway."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import GatewayError
from app.middleware.request_guard import RequestGuardMiddleware
from app.routing.rate_limiter import get_rate_limiter
from app.security.crypto import redact_secrets_in_text
from app.telemetry.metrics import render_prometheus_metrics


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EAOP Unified Model Gateway",
        version="1.0.0",
        description="Enterprise multi-provider LLM routing, MultiFernet key vault, Redis rate-limiting, and Decimal cost accounting.",
    )

    app.add_middleware(RequestGuardMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(GatewayError)
    async def gateway_error_handler(request: Request, exc: GatewayError) -> JSONResponse:
        headers = {}
        if exc.retry_after_seconds is not None:
            headers["Retry-After"] = str(exc.retry_after_seconds)
        return JSONResponse(
            status_code=exc.status_code,
            headers=headers,
            content={
                "code": str(exc.category),
                "message": redact_secrets_in_text(exc.message),
                "data": None,
                "trace_id": getattr(request.state, "trace_id", ""),
            },
        )

    @app.get("/health/live", tags=["Health"])
    async def health_live() -> dict[str, str]:
        return {"status": "alive", "service": settings.APP_NAME}

    @app.get("/health/ready", tags=["Health"])
    async def health_ready() -> dict[str, str]:
        db_status = "ok"
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            db_status = "error"
        redis_health = await get_rate_limiter().check_health()
        return {
            "status": "ready" if db_status == "ok" else "degraded",
            "service": settings.APP_NAME,
            "database": db_status,
            "redis": str(redis_health["status"]),
        }

    if settings.METRICS_ENABLED:
        @app.get("/metrics", include_in_schema=False)
        async def prometheus_metrics() -> Response:
            payload, content_type = render_prometheus_metrics()
            return Response(content=payload, media_type=content_type)

    app.include_router(api_router)
    return app


app = create_app()
