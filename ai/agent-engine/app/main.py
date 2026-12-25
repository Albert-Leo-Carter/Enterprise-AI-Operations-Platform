"""FastAPI entrypoint for EAOP Unified Agent Engine (Phase 3 M4)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import AgentEngineError
from app.core.security import redact_sensitive_text
from app.middleware.request_guard import RequestGuardMiddleware
from app.runtime.coordinator import get_run_coordinator
from app.telemetry.metrics import render_prometheus_metrics


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EAOP Unified Agent Engine",
        version="1.0.0",
        description="Enterprise single-Agent runtime built on LangGraph, PG16 Checkpoints, M3 Model Gateway, and IAM.",
    )

    app.add_middleware(RequestGuardMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AgentEngineError)
    async def agent_error_handler(request: Request, exc: AgentEngineError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": str(exc.code),
                "message": redact_sensitive_text(exc.message),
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
        redis_health = await get_run_coordinator().check_health()
        return {
            "status": "ready" if db_status == "ok" else "degraded",
            "service": settings.APP_NAME,
            "database": db_status,
            "redis": str(redis_health["status"]),
            "model_gateway": settings.MODEL_GATEWAY_URL,
        }

    if settings.METRICS_ENABLED:
        @app.get("/metrics", include_in_schema=False)
        async def prometheus_metrics() -> Response:
            payload, content_type = render_prometheus_metrics()
            return Response(content=payload, media_type=content_type)

    app.include_router(api_router)
    return app


app = create_app()
