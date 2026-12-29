"""EAOP Platform IAM integration bridge for ReconcileX (hybrid / iam AUTH_MODE).

Preserves 100% of ReconcileX's 12 local ForeignKey("users.id") constraints, PG16 FORCE RLS,
and audit actor_display_name lookups via deterministic shadow identity projection.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

from fastapi import Request
import jwt
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError
from app.core.security import is_token_revoked
from app.core.tenant import TenantContext, apply_async_rls_context, set_tenant_context
from app.models.tenant import Tenant, User

# Allow seamless import of shared/iam_sdk both inside Docker (/app/vendor/iam_sdk) and Monorepo (shared/iam_sdk)
_bridge_parents = Path(__file__).resolve().parents
for _sdk_candidate in (
    *([_bridge_parents[2] / "vendor" / "iam_sdk"] if len(_bridge_parents) > 2 else []),
    *([_bridge_parents[5] / "shared" / "iam_sdk"] if len(_bridge_parents) > 5 else []),
):
    if _sdk_candidate.is_dir() and str(_sdk_candidate) not in sys.path:
        sys.path.insert(0, str(_sdk_candidate))

try:
    from eaop_iam_sdk import (  # noqa: E402
        IAMVerificationError,
        IAMVerifier,
        map_iam_permissions_to_reconcilex,
    )
except ImportError:  # Standalone ReconcileX in AUTH_MODE=local without Monorepo SDK
    IAMVerificationError = Exception  # type: ignore[misc,assignment]
    IAMVerifier = Any  # type: ignore[misc,assignment]
    map_iam_permissions_to_reconcilex = None  # type: ignore[assignment]

_verifier_singleton: IAMVerifier | None = None


def set_iam_verifier_override(verifier: IAMVerifier | None) -> None:
    """Allow automated integration tests to inject an in-process ASGI-backed IAMVerifier."""
    global _verifier_singleton
    _verifier_singleton = verifier


def get_iam_verifier() -> IAMVerifier:
    global _verifier_singleton
    if _verifier_singleton is not None:
        return _verifier_singleton
    settings = get_settings()
    if not settings.EAOP_IAM_BASE_URL.strip():
        raise UnauthorizedError("EAOP_IAM_BASE_URL is not configured for IAM authentication mode")
    fail_closed_redis = bool(
        settings.IAM_FAIL_CLOSED_ON_REDIS_ERROR
        and settings.APP_ENV.lower() not in ("development", "testing")
        and bool((settings.EAOP_IAM_REDIS_URL or "").strip())
    )
    _verifier_singleton = IAMVerifier(
        iam_base_url=settings.EAOP_IAM_BASE_URL,
        issuer=settings.EAOP_IAM_ISSUER,
        app_code=settings.EAOP_IAM_APP_CODE,
        internal_service_key=settings.EAOP_IAM_INTERNAL_SERVICE_KEY,
        redis_url=settings.EAOP_IAM_REDIS_URL or settings.REDIS_URL,
        fail_closed_on_redis_error=fail_closed_redis,
    )
    return _verifier_singleton


def is_iam_rs256_token(raw_token: str) -> bool:
    """Detect whether an incoming Bearer token is an asymmetric RS256 token issued by EAOP IAM."""
    try:
        header = jwt.get_unverified_header(raw_token)
        return header.get("alg") == "RS256" and bool(header.get("kid"))
    except jwt.PyJWTError:
        return False


def _dialect_insert_do_nothing(session: AsyncSession, model_cls: Any, values: dict[str, Any]):
    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""
    if dialect_name == "postgresql":
        return pg_insert(model_cls).values(**values).on_conflict_do_nothing()
    return sqlite_insert(model_cls).values(**values).on_conflict_do_nothing()


async def resolve_iam_tenant_context(
    *,
    session: AsyncSession,
    raw_token: str,
    request: Request,
) -> TenantContext:
    """Verify EAOP IAM RS256 token, check revocation, JIT-project safely, bind PG16 RLS, and map permissions."""
    verifier = get_iam_verifier()
    try:
        verified = await verifier.verify_bearer_token(raw_token)
    except IAMVerificationError as exc:
        raise UnauthorizedError(exc.message) from exc

    claims = verified.claims

    # 0. Enforce local/Redis token revocation so POST /auth/logout immediately invalidates IAM JWTs (RX-01)
    if is_token_revoked(claims.jti):
        raise UnauthorizedError("Access token has been revoked")

    # 1. Resolve or JIT-project local shadow Tenant safely (never overwrite an existing IAM tenant binding)
    tenant = await session.scalar(
        select(Tenant).where(Tenant.iam_tenant_id == claims.tenant_id)
    )
    if not tenant:
        tenant = await session.scalar(
            select(Tenant).where(Tenant.tenant_code == claims.tenant_code)
        )
        if tenant:
            if tenant.status != "ACTIVE":
                raise UnauthorizedError("Tenant is inactive")
            if tenant.iam_tenant_id is not None and tenant.iam_tenant_id != claims.tenant_id:
                raise UnauthorizedError("Tenant code is already bound to a different IAM tenant")
            if tenant.iam_tenant_id is None:
                tenant.iam_tenant_id = claims.tenant_id
                await session.flush()
        else:
            await session.execute(
                _dialect_insert_do_nothing(
                    session,
                    Tenant,
                    {
                        "id": claims.tenant_id,
                        "tenant_code": claims.tenant_code,
                        "name": claims.tenant_code,
                        "status": "ACTIVE",
                        "iam_tenant_id": claims.tenant_id,
                        "approval_policy": {
                            "low_risk_threshold": "10000.0000",
                            "high_risk_threshold": "50000.0000",
                        },
                    },
                )
            )
            tenant = await session.scalar(
                select(Tenant).where(Tenant.iam_tenant_id == claims.tenant_id)
            )
            if not tenant:
                tenant = await session.scalar(
                    select(Tenant).where(Tenant.tenant_code == claims.tenant_code)
                )
                if not tenant or (tenant.iam_tenant_id is not None and tenant.iam_tenant_id != claims.tenant_id):
                    raise UnauthorizedError("Tenant identity conflict during IAM projection")
            if tenant.status != "ACTIVE":
                raise UnauthorizedError("Tenant is inactive")
    elif tenant.status != "ACTIVE":
        raise UnauthorizedError("Tenant is inactive")

    # 2. Apply PG16 FORCE RLS before touching any tenant-scoped table
    await apply_async_rls_context(session, tenant.id)

    # 3. Resolve or JIT-project local shadow User safely (RX-01):
    #    - NEVER overwrite an existing iam_user_id binding via email collision
    #    - NEVER auto-reactivate a disabled local user account
    #    - Use INSERT ... ON CONFLICT DO NOTHING for concurrent first-login idempotency
    user = await session.scalar(
        select(User).where(User.tenant_id == tenant.id, User.iam_user_id == claims.user_id)
    )
    email_norm = (verified.email or f"{claims.user_id}@iam.local").strip().lower()
    display_name = (verified.display_name or email_norm).strip()
    if not user:
        by_email = await session.scalar(
            select(User).where(User.tenant_id == tenant.id, User.email == email_norm)
        )
        if by_email is not None:
            if by_email.iam_user_id is not None and by_email.iam_user_id != claims.user_id:
                raise UnauthorizedError("Account email is already bound to a different IAM user")
            if not by_email.is_active:
                raise UnauthorizedError("User account is inactive")
            by_email.iam_user_id = claims.user_id
            if by_email.full_name != display_name:
                by_email.full_name = display_name
            await session.flush()
            user = by_email
        else:
            await session.execute(
                _dialect_insert_do_nothing(
                    session,
                    User,
                    {
                        "id": claims.user_id,
                        "tenant_id": tenant.id,
                        "email": email_norm,
                        "full_name": display_name,
                        "password_hash": "!IAM_MANAGED_NO_LOCAL_PASSWORD!",
                        "is_active": True,
                        "iam_user_id": claims.user_id,
                    },
                )
            )
            user = await session.scalar(
                select(User).where(User.tenant_id == tenant.id, User.iam_user_id == claims.user_id)
            )
            if not user:
                raise UnauthorizedError("User identity conflict during IAM shadow projection")
            if not user.is_active:
                raise UnauthorizedError("User account is inactive")
    else:
        if not user.is_active:
            raise UnauthorizedError("User account is inactive")
        if user.full_name != display_name:
            user.full_name = display_name
            await session.flush()

    await session.commit()

    # 4. Losslessly map EAOP IAM `reconcilex:*` permissions to ReconcileX permission strings
    mapped_perms = map_iam_permissions_to_reconcilex(verified.effective_permissions)
    ctx = TenantContext(
        tenant_id=tenant.id,
        user_id=user.id,
        email=user.email,
        roles=tuple(sorted(set(verified.effective_roles))),
        permissions=mapped_perms,
        trace_id=getattr(request.state, "trace_id", ""),
        client_ip=request.client.host if request.client else None,
        token_jti=claims.jti,
        token_exp=claims.exp,
    )
    set_tenant_context(ctx)
    return ctx
