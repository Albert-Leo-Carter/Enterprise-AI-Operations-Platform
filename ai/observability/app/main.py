"""FastAPI entrypoint for EAOP Phase 3 M7 Unified AI Observability Engine (port 8099)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.api.v1.router import api_router
from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import ObsError
from app.core.health import evaluate_readiness
from app.middleware.request_guard import RequestGuardMiddleware
from app.telemetry.metrics import render_prometheus_metrics

attach_monorepo_packages()

from eaop_platform_core.redaction import redact_sensitive_text  # noqa: E402


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EAOP Unified AI Observability Engine (M7)",
        version="1.0.0",
        description=(
            "Enterprise Phase 3 M7 backend: unified M3/M4/M5/M6 trace correlation, "
            "multi-currency Decimal(18,6) cost ledger, latency/error/hallucination alerting, "
            "Golden Dataset evaluations, and Prometheus /metrics with PG16 FORCE RLS."
        ),
    )

    app.add_middleware(RequestGuardMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ObsError)
    async def obs_error_handler(request: Request, exc: ObsError) -> JSONResponse:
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
    async def health_ready() -> JSONResponse:
        status_code, payload = await evaluate_readiness(get_settings())
        return JSONResponse(status_code=status_code, content=payload)

    if settings.METRICS_ENABLED:
        @app.get("/metrics", include_in_schema=False)
        async def prometheus_metrics() -> Response:
            payload, content_type = render_prometheus_metrics()
            return Response(content=payload, media_type=content_type)

    app.include_router(api_router)
    return app


app = create_app()
