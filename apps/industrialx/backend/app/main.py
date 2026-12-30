"""Unified FastAPI application: EAOP IndustrialX Backend (`eaop-industrialx-api`, port 8103)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.api.v1.ai_diagnostics import router as ai_diagnostics_router
from app.api.v1.equipment import router as equipment_router
from app.api.v1.telemetry import router as telemetry_router
from app.api.v1.work_orders import router as work_orders_router
from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import INDXError
from app.core.health import evaluate_readiness
from app.middleware.request_guard import RequestGuardMiddleware
from app.telemetry.metrics import render_metrics

attach_monorepo_packages()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EAOP IndustrialX Industrial Intelligence Platform",
        version=settings.APP_VERSION,
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url="/redoc" if settings.DEBUG else None,
    )
    app.add_middleware(RequestGuardMiddleware)

    @app.exception_handler(INDXError)
    async def _handle_indx_error(request: Request, exc: INDXError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": exc.code,
                "message": exc.message,
                "data": exc.details or None,
                "trace_id": getattr(request.state, "trace_id", ""),
            },
        )

    @app.get("/health/live", tags=["Health"])
    async def health_live() -> dict[str, str]:
        return {"status": "alive", "service": get_settings().APP_NAME}

    @app.get("/health/ready", tags=["Health"])
    async def health_ready() -> JSONResponse:
        status_code, payload = await evaluate_readiness(get_settings())
        return JSONResponse(status_code=status_code, content=payload)

    @app.get("/metrics", tags=["Observability"])
    async def metrics() -> Response:
        body, media_type = render_metrics()
        return Response(content=body, media_type=media_type)

    app.include_router(equipment_router)
    app.include_router(telemetry_router)
    app.include_router(work_orders_router)
    app.include_router(ai_diagnostics_router)
    return app


app = create_app()
