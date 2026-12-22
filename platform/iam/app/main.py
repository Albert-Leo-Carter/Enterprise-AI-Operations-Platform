"""EAOP Platform IAM FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
import re
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.api.v1.router import api_router
from app.core.config import get_settings, validate_runtime_security
from app.core.exceptions import IAMError
from app.core.redis_store import check_redis_health
from app.core.rls import apply_async_rls_context, get_identity_context, set_identity_context
from app.db.base import Base
from app.db.session import AsyncSessionLocal, async_engine
from app.domains.audit_service import record_audit_log
from app.domains.signing_service import get_public_jwks
from app.domains.tenant_service import ensure_platform_tenant
import app.models  # noqa: F401
from app.models.platform import IAMSigningKey

_VALID_TRACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    if settings.DATABASE_URL.startswith("sqlite"):
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        await ensure_platform_tenant(session)
        await session.commit()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    validate_runtime_security(settings)
    is_dev = settings.APP_ENV.lower() == "development"

    app = FastAPI(
        title="EAOP Platform IAM API",
        version="1.0.0",
        docs_url="/api/docs" if is_dev else None,
        openapi_url="/api/openapi.json" if is_dev else None,
        redoc_url="/api/redoc" if is_dev else None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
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
        set_identity_context(None)
        try:
            response = await call_next(request)
            response.headers["X-Trace-Id"] = trace_id
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            return response
        finally:
            set_identity_context(None)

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

    @app.exception_handler(IAMError)
    async def iam_exception_handler(request: Request, exc: IAMError):
        if exc.status_code == 403:
            ctx = get_identity_context()
            if ctx is not None:
                try:
                    async with AsyncSessionLocal() as audit_sess:
                        await apply_async_rls_context(audit_sess, ctx.tenant_id, allow_switch=True)
                        await record_audit_log(
                            audit_sess,
                            tenant_id=ctx.tenant_id,
                            actor_type="USER",
                            actor_id=str(ctx.user_id),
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

    @app.get("/.well-known/jwks.json", tags=["Discovery"])
    async def jwks_endpoint():
        async with AsyncSessionLocal() as session:
            jwks = await get_public_jwks(session)
        return JSONResponse(
            content=jwks,
            headers={"Cache-Control": "public, max-age=300"},
        )

    @app.get("/.well-known/eaop-iam-configuration", tags=["Discovery"])
    async def discovery_endpoint():
        base = settings.IAM_ISSUER.rstrip("/")
        return {
            "issuer": settings.IAM_ISSUER,
            "jwks_uri": f"{base}/.well-known/jwks.json",
            "token_endpoint": f"{base}/api/v1/auth/login",
            "refresh_endpoint": f"{base}/api/v1/auth/refresh",
            "id_token_signing_alg_values_supported": ["RS256"],
        }

    @app.get("/health/live", tags=["Health"])
    async def health_live() -> dict[str, str]:
        return {"status": "alive", "service": settings.APP_NAME}

    @app.get("/health/ready", tags=["Health"])
    async def health_ready():
        db_ok = False
        key_ok = False
        try:
            async with AsyncSessionLocal() as session:
                await session.execute(text("SELECT 1"))
                db_ok = True
                active_key = await session.scalar(
                    select(IAMSigningKey.id).where(IAMSigningKey.status == "ACTIVE")
                )
                key_ok = active_key is not None
        except Exception:
            db_ok = False
            key_ok = False

        require_redis = settings.APP_ENV.lower() not in ("development", "testing")
        redis_ok = (
            check_redis_health()
            if (require_redis or settings.REDIS_URL.startswith(("redis://", "rediss://")))
            else True
        )
        healthy = db_ok and key_ok and (redis_ok or not require_redis)
        return JSONResponse(
            status_code=200 if healthy else 503,
            content={
                "status": "ready" if healthy else "degraded",
                "service": settings.APP_NAME,
                "database": "ok" if db_ok else "error",
                "signing_key": "ok" if key_ok else "missing",
                "redis": "ok" if redis_ok else ("optional_offline" if not require_redis else "error"),
            },
        )

    app.include_router(api_router)
    return app


app = create_app()
