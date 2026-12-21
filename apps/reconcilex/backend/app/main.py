"""ReconcileX FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
import re
import time
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.api.v1.router import api_router
from app.core.audit import write_audit_log
from app.core.config import get_settings, validate_runtime_security
from app.core.exceptions import ReconcileXError
from app.core.metrics import (
    HTTP_IN_PROGRESS_REQUESTS,
    collect_celery_queue_depths,
    collect_db_pool_stats,
    is_metrics_request_authorized,
    normalize_route_label,
    record_http_request,
    render_prometheus_metrics,
)
from app.core.security import check_redis_health
from app.core.tenant import apply_async_rls_context, get_tenant_context, set_tenant_context

_VALID_TRACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
from app.db.base import Base
from app.db.session import AsyncSessionLocal, async_engine
import app.models  # noqa: F401
from app.services.auth_service import ensure_canonical_roles


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    if settings.DATABASE_URL.startswith("sqlite"):
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        await ensure_canonical_roles(session)
        await session.commit()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    validate_runtime_security(settings)
    is_dev = settings.APP_ENV.lower() == "development"
    app = FastAPI(
        title="ReconcileX API",
        version="1.2.1",
        docs_url="/api/docs" if is_dev else None,
        openapi_url="/api/openapi.json" if is_dev else None,
        redoc_url="/api/redoc" if is_dev else None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://localhost:8080", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def trace_and_context_cleanup_middleware(request: Request, call_next):
        raw_trace_id = request.headers.get("X-Trace-Id", "").strip()
        if _VALID_TRACE_ID_RE.fullmatch(raw_trace_id):
            trace_id = raw_trace_id
        else:
            trace_id = f"tr_{uuid4().hex[:16]}"
        request.state.trace_id = trace_id
        set_tenant_context(None)
        method = request.method.upper()
        t_start = time.perf_counter()
        status_code = 500
        HTTP_IN_PROGRESS_REQUESTS.labels(method=method).inc()
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Trace-Id"] = trace_id
            return response
        finally:
            HTTP_IN_PROGRESS_REQUESTS.labels(method=method).dec()
            elapsed = time.perf_counter() - t_start
            route_label = normalize_route_label(request)
            if route_label != "/metrics":
                record_http_request(method, route_label, status_code, elapsed)
            set_tenant_context(None)

    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(request: Request, _exc: IntegrityError):
        return JSONResponse(
            status_code=409,
            content={
                "code": "CONFLICT_409",
                "message": "Resource conflict due to unique or integrity constraint",
                "data": None,
                "trace_id": getattr(request.state, "trace_id", ""),
            },
        )

    @app.exception_handler(ReconcileXError)
    async def reconcilex_exception_handler(request: Request, exc: ReconcileXError):
        if exc.status_code == 403:
            ctx = get_tenant_context()
            if ctx is not None and ctx.tenant_id is not None:
                try:
                    async with AsyncSessionLocal() as audit_sess:
                        await apply_async_rls_context(audit_sess, ctx.tenant_id)
                        await write_audit_log(
                            audit_sess,
                            tenant_id=ctx.tenant_id,
                            actor_type="USER",
                            actor_id=str(ctx.user_id) if ctx.user_id else "anonymous",
                            action="PERMISSION_DENIED",
                            resource_type="endpoint",
                            after_state={
                                "path": request.url.path,
                                "method": request.method,
                                "code": exc.code,
                                "message": exc.message,
                            },
                            trace_id=getattr(request.state, "trace_id", "internal"),
                            client_ip=ctx.client_ip,
                        )
                        await audit_sess.commit()
                except Exception:
                    pass
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": exc.code,
                "message": exc.message,
                "data": exc.detail or None,
                "trace_id": getattr(request.state, "trace_id", ""),
            },
        )

    @app.get("/health/live", tags=["Health"])
    async def health_live() -> dict[str, str]:
        return {"status": "alive", "service": settings.APP_NAME}

    @app.get("/health/ready", tags=["Health"])
    async def health_ready():
        db_ok = False
        try:
            async with AsyncSessionLocal() as session:
                await session.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False

        require_redis = settings.APP_ENV.lower() not in ("development", "testing")
        redis_ok = check_redis_health() if (require_redis or settings.REDIS_URL.startswith(("redis://", "rediss://"))) else True

        healthy = db_ok and (redis_ok or not require_redis)
        payload = {
            "status": "ready" if healthy else "degraded",
            "service": settings.APP_NAME,
            "database": "ok" if db_ok else "error",
            "redis": "ok" if redis_ok else ("optional_offline" if not require_redis else "error"),
        }
        return JSONResponse(status_code=200 if healthy else 503, content=payload)

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics(request: Request):
        authorized, status_code = is_metrics_request_authorized(request)
        if not authorized:
            return JSONResponse(
                status_code=status_code,
                content={"code": f"METRICS_{status_code}", "message": "Metrics access denied"},
            )

        db_ok = False
        try:
            async with AsyncSessionLocal() as session:
                await session.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False

        redis_ok = check_redis_health() if settings.REDIS_URL.startswith(("redis://", "rediss://")) else False
        pool_stats = collect_db_pool_stats(async_engine)
        queue_depths = collect_celery_queue_depths()
        body, media_type = render_prometheus_metrics(
            db_ok=db_ok,
            redis_ok=redis_ok,
            pool_stats=pool_stats,
            queue_depths=queue_depths,
        )
        return Response(content=body, media_type=media_type)

    app.include_router(api_router)
    return app


app = create_app()
