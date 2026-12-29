"""Unified FastAPI application: EAOP Enterprise Data Platform (`eaop-data-platform-api`, port 8093)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import DataPlatformError
from app.core.health import evaluate_readiness
from app.middleware.request_guard import RequestGuardMiddleware
from app.telemetry.metrics import render_metrics

attach_monorepo_packages()

from governance.router import router as governance_router  # noqa: E402
from integration.router import router as integration_router  # noqa: E402
from lineage.router import router as lineage_router  # noqa: E402
from metadata.router import router as metadata_router  # noqa: E402
from quality.router import router as quality_router  # noqa: E402


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EAOP Enterprise Unified Data Platform",
        version=settings.APP_VERSION,
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url="/redoc" if settings.DEBUG else None,
    )
    app.add_middleware(RequestGuardMiddleware)

    @app.exception_handler(DataPlatformError)
    async def _handle_data_error(request: Request, exc: DataPlatformError) -> JSONResponse:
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

    app.include_router(integration_router)
    app.include_router(metadata_router)
    app.include_router(governance_router)
    app.include_router(quality_router)
    app.include_router(lineage_router)
    return app


app = create_app()
