"""Unified FastAPI application: EAOP Workflow Engine & Multi-Level Approval Center (`:8094`)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import WFError
from app.core.health import evaluate_readiness
from app.middleware.request_guard import RequestGuardMiddleware
from app.telemetry.metrics import render_metrics

attach_monorepo_packages()

from app.api.v1.workflows import router as workflows_router  # noqa: E402
from approval_engine.router import router as approvals_router  # noqa: E402


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EAOP Group Workflow Engine & Multi-Level Approval Center",
        version=settings.APP_VERSION,
        docs_url="/docs" if settings.DEBUG else None,
        redoc_url="/redoc" if settings.DEBUG else None,
    )
    app.add_middleware(RequestGuardMiddleware)

    @app.exception_handler(WFError)
    async def _handle_wf_error(request: Request, exc: WFError) -> JSONResponse:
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

    app.include_router(workflows_router)
    app.include_router(approvals_router)
    return app


app = create_app()
