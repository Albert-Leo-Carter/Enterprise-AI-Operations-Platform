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
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError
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
    _verifier_singleton = IAMVerifier(
        iam_base_url=settings.EAOP_IAM_BASE_URL,
        issuer=settings.EAOP_IAM_ISSUER,
        app_code=settings.EAOP_IAM_APP_CODE,
        internal_service_key=settings.EAOP_IAM_INTERNAL_SERVICE_KEY,
        redis_url=settings.EAOP_IAM_REDIS_URL or settings.REDIS_URL,
    )
    return _verifier_singleton


def is_iam_rs256_token(raw_token: str) -> bool:
    """Detect whether an incoming Bearer token is an asymmetric RS256 token issued by EAOP IAM."""
    try:
        header = jwt.get_unverified_header(raw_token)
        return header.get("alg") == "RS256" and bool(header.get("kid"))
    except jwt.PyJWTError:
        return False


async def resolve_iam_tenant_context(
    *,
    session: AsyncSession,
    raw_token: str,
    request: Request,
) -> TenantContext:
    """Verify EAOP IAM RS256 token, JIT-project local shadow tenant/user, bind PG16 RLS, and map permissions."""
    verifier = get_iam_verifier()
    try:
        verified = await verifier.verify_bearer_token(raw_token)
    except IAMVerificationError as exc:
        raise UnauthorizedError(exc.message) from exc

    claims = verified.claims

    # 1. Resolve or JIT-project local shadow Tenant preserving UUIDv7 parity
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
            tenant.iam_tenant_id = claims.tenant_id
            await session.flush()
        else:
            tenant = Tenant(
                id=claims.tenant_id,
                tenant_code=claims.tenant_code,
                name=claims.tenant_code,
                status="ACTIVE",
                iam_tenant_id=claims.tenant_id,
            )
            session.add(tenant)
            await session.flush()
    elif tenant.status != "ACTIVE":
        raise UnauthorizedError("Tenant is inactive")

    # 2. Apply PG16 FORCE RLS before touching any tenant-scoped table
    await apply_async_rls_context(session, tenant.id)

    # 3. Resolve or JIT-project local shadow User so all 12 ForeignKey("users.id") remain intact
    user = await session.scalar(
        select(User).where(User.tenant_id == tenant.id, User.iam_user_id == claims.user_id)
    )
    email_norm = (verified.email or f"{claims.user_id}@iam.local").strip().lower()
    display_name = (verified.display_name or email_norm).strip()
    if not user:
        user = await session.scalar(
            select(User).where(User.tenant_id == tenant.id, User.email == email_norm)
        )
        if user:
            user.iam_user_id = claims.user_id
            user.full_name = display_name
            user.is_active = True
            await session.flush()
        else:
            user = User(
                id=claims.user_id,
                tenant_id=tenant.id,
                email=email_norm,
                full_name=display_name,
                password_hash="!IAM_MANAGED_NO_LOCAL_PASSWORD!",
                is_active=True,
                iam_user_id=claims.user_id,
            )
            session.add(user)
            await session.flush()
    else:
        if user.full_name != display_name or not user.is_active:
            user.full_name = display_name
            user.is_active = True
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
