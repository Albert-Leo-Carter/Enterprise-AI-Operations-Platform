"""Unified FastAPI application: EAOP AssetX Backend (`eaop-assetx-api`, port 8104)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.api.v1.ai_insights import router as ai_insights_router
from app.api.v1.assets import router as assets_router
from app.api.v1.depreciation import router as depreciation_router
from app.api.v1.disposals import router as disposals_router
from app.api.v1.inventories import router as inventories_router
from app.api.v1.transfers import router as transfers_router
from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import AssetXError
from app.core.health import evaluate_readiness
from app.middleware.request_guard import RequestGuardMiddleware
from app.telemetry.metrics import render_metrics

attach_monorepo_packages()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EAOP AssetX Enterprise Asset Management Platform",
        version=settings.APP_VERSION,
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url="/redoc" if settings.DEBUG else None,
    )
    app.add_middleware(RequestGuardMiddleware)

    @app.exception_handler(AssetXError)
    async def _handle_assetx_error(request: Request, exc: AssetXError) -> JSONResponse:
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

    app.include_router(assets_router)
    app.include_router(depreciation_router)
    app.include_router(transfers_router)
    app.include_router(disposals_router)
    app.include_router(inventories_router)
    app.include_router(ai_insights_router)
    return app


app = create_app()
