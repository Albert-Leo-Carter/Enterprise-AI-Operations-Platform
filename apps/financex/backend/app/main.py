"""Unified FastAPI application: EAOP FinanceX Backend (`eaop-financex-api`, port 8102)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.api.v1.ai_assessments import router as ai_assessments_router
from app.api.v1.cases import router as cases_router
from app.api.v1.credit_limits import router as credit_limits_router
from app.api.v1.risk_rules import router as risk_rules_router
from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import FINXError
from app.core.health import evaluate_readiness
from app.middleware.request_guard import RequestGuardMiddleware
from app.telemetry.metrics import render_metrics

attach_monorepo_packages()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EAOP FinanceX Financial Risk Control Platform",
        version=settings.APP_VERSION,
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url="/redoc" if settings.DEBUG else None,
    )
    app.add_middleware(RequestGuardMiddleware)

    @app.exception_handler(FINXError)
    async def _handle_finx_error(request: Request, exc: FINXError) -> JSONResponse:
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

    app.include_router(credit_limits_router)
    app.include_router(risk_rules_router)
    app.include_router(cases_router)
    app.include_router(ai_assessments_router)
    return app


app = create_app()
