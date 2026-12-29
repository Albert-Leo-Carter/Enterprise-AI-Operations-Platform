"""Zero-trust EAOP IAM integration via `shared/iam_sdk` (RS256 JWKS + Redis/IAM revocation)."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, Request

from app.core.config import get_settings
from app.core.errors import ForbiddenError, GatewayError, GatewayErrorCategory, UnauthorizedError

# Safely attach Monorepo `shared/iam_sdk` without assuming fixed parent depth inside Docker
_cur_parents = Path(__file__).resolve().parents
for _idx in range(min(len(_cur_parents), 6)):
    _candidate = _cur_parents[_idx] / "shared" / "iam_sdk"
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))
        break

from eaop_iam_sdk import IAMVerificationError, IAMVerifier, JWKSClient  # noqa: E402


@dataclass(frozen=True)
class GatewayIdentity:
    tenant_id: UUID
    tenant_code: str
    tenant_type: str
    user_id: UUID
    email: str
    display_name: str
    application_id: str
    roles: tuple[str, ...]
    permissions: frozenset[str]
    is_hq_supervisory: bool
    trace_id: str


def _derive_gateway_permissions(
    roles: tuple[str, ...],
    explicit_permissions: frozenset[str],
    *,
    is_hq_supervisory: bool,
) -> frozenset[str]:
    """Combine explicit `ai:*` IAM permissions with canonical EAOP IAM role capabilities.

    Strict security invariants:
    - Group HQ supervisory sessions are ALWAYS strictly read-only (`ai:model:read`, `ai:observability:read`).
    - Auditors are strictly read-only.
    - Non-admin business users can invoke authorized models but NEVER manage keys/providers/quotas.
    """
    if is_hq_supervisory or "GROUP_HQ_SUPERVISORY_VIEW" in roles:
        return frozenset({"ai:model:read", "ai:observability:read"})

    perms = set(explicit_permissions)
    role_set = set(roles)
    if role_set & {"PLATFORM_SUPER_ADMIN", "GROUP_ADMIN", "TENANT_ADMIN"}:
        perms.update({"ai:model:read", "ai:model:manage", "ai:model:invoke", "ai:observability:read"})
    elif role_set & {"PLATFORM_SECURITY_AUDITOR", "GROUP_AUDITOR", "AUDITOR"}:
        perms.update({"ai:model:read", "ai:observability:read"})
    elif role_set & {"SYSTEM_AI_AGENT"}:
        perms.add("ai:model:invoke")
    elif role_set:
        perms.update({"ai:model:read", "ai:model:invoke"})
    return frozenset(perms)


class GatewayIAMAuthenticator:
    """Authenticates RS256 EAOP IAM Bearer tokens via `shared/iam_sdk`."""

    def __init__(
        self,
        *,
        iam_base_url: str | None = None,
        issuer: str | None = None,
        app_code: str | None = None,
        internal_service_key: str | None = None,
        redis_url: str | None = None,
        static_jwks: dict[str, Any] | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.iam_base_url = (iam_base_url or settings.IAM_BASE_URL).rstrip("/")
        self.issuer = issuer or settings.IAM_ISSUER
        self.app_code = (app_code or settings.IAM_APP_CODE).strip().lower()
        self.internal_service_key = (
            internal_service_key if internal_service_key is not None else settings.IAM_INTERNAL_SERVICE_KEY
        ).strip()
        self.redis_url = (redis_url if redis_url is not None else settings.IAM_REDIS_URL).strip()
        self._http_transport = http_transport
        self._profile_cache_maxsize = 4096
        self._profile_cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._inflight_profiles: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._cache_lock = threading.Lock()

        self.jwks_client = JWKSClient(
            jwks_url=f"{self.iam_base_url}/.well-known/jwks.json",
            issuer=self.issuer,
            http_timeout=5.0,
            static_jwks=static_jwks,
        )
        self.sdk_verifier = (
            IAMVerifier(
                iam_base_url=self.iam_base_url,
                issuer=self.issuer,
                app_code=self.app_code,
                internal_service_key=self.internal_service_key,
                redis_url=self.redis_url,
                static_jwks=static_jwks,
                http_transport=http_transport,
            )
            if self.internal_service_key
            else None
        )

    async def _fetch_live_profile_via_me(self, token: str, cache_key: str) -> dict[str, Any]:
        now = time.monotonic()
        with self._cache_lock:
            hit = self._profile_cache.get(cache_key)
            if hit is not None and hit[0] > now:
                self._profile_cache.move_to_end(cache_key)
                return hit[1]
            if hit is not None:
                self._profile_cache.pop(cache_key, None)
            inflight = self._inflight_profiles.get(cache_key)
            if inflight is None:
                inflight = asyncio.get_running_loop().create_future()
                self._inflight_profiles[cache_key] = inflight
                is_owner = True
            else:
                is_owner = False

        if not is_owner:
            return await asyncio.shield(inflight)

        client_kwargs: dict[str, Any] = {"timeout": 5.0, "trust_env": False}
        if self._http_transport is not None:
            client_kwargs["transport"] = self._http_transport
            client_kwargs["base_url"] = self.iam_base_url
            url = "/api/v1/auth/me"
        else:
            url = f"{self.iam_base_url}/api/v1/auth/me"

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.get(url, headers={"Authorization": f"Bearer {token}"})
            if resp.status_code != 200:
                raise UnauthorizedError(f"IAM live session verification rejected (HTTP {resp.status_code})")
            profile = resp.json()["data"]
            with self._cache_lock:
                cur_now = time.monotonic()
                if len(self._profile_cache) >= self._profile_cache_maxsize:
                    expired_keys = [k for k, (exp, _) in self._profile_cache.items() if exp <= cur_now]
                    for ek in expired_keys:
                        self._profile_cache.pop(ek, None)
                    while len(self._profile_cache) >= self._profile_cache_maxsize:
                        self._profile_cache.popitem(last=False)
                self._profile_cache[cache_key] = (cur_now + 15.0, profile)
                self._profile_cache.move_to_end(cache_key)
            if not inflight.done():
                inflight.set_result(profile)
            return profile
        except UnauthorizedError as exc:
            if not inflight.done():
                inflight.set_exception(exc)
            raise
        except httpx.HTTPError as exc:
            err = GatewayError(
                f"IAM verification endpoint temporarily unreachable: {exc.__class__.__name__}",
                category=GatewayErrorCategory.RETRYABLE_TRANSIENT,
                status_code=503,
            )
            if not inflight.done():
                inflight.set_exception(err)
            raise err from exc
        except Exception as exc:
            if not inflight.done():
                inflight.set_exception(exc)
            raise
        finally:
            with self._cache_lock:
                if self._inflight_profiles.get(cache_key) is inflight:
                    del self._inflight_profiles[cache_key]

    async def _verify_rs256_claims_with_leeway(self, token: str):
        """Verify RS256 JWT via `shared/iam_sdk` with RFC 7519 bounded 15s clock-skew tolerance on `iat`."""
        try:
            return await self.jwks_client.verify_token_async(token, audience=self.app_code)
        except jwt.ImmatureSignatureError:
            # Handle minor cross-host NTP skew (<=15s) using the exact same JWKS-cached RSA public key
            header = jwt.get_unverified_header(token)
            kid = str(header.get("kid") or "")
            pub_key = self.jwks_client._get_cached_key(kid)
            if pub_key is None:
                raise
            payload = jwt.decode(
                token,
                pub_key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.app_code,
                leeway=15,
                options={"require": ["iss", "sub", "aud", "tid", "tcode", "sid", "jti", "ver", "iat", "exp"]},
            )
            from eaop_iam_sdk.claims import IAMTokenClaims

            aud_raw = payload.get("aud")
            aud_tuple = tuple(aud_raw) if isinstance(aud_raw, list) else (str(aud_raw),)
            return IAMTokenClaims(
                issuer=str(payload["iss"]),
                user_id=UUID(str(payload["sub"])),
                tenant_id=UUID(str(payload["tid"])),
                tenant_code=str(payload["tcode"]),
                tenant_type=str(payload.get("ttype") or "SUBSIDIARY"),
                session_id=UUID(str(payload["sid"])),
                jti=str(payload["jti"]),
                token_version=int(payload["ver"]),
                roles=tuple(str(r) for r in (payload.get("roles") or [])),
                pver=str(payload.get("pver") or ""),
                audiences=aud_tuple,
                iat=int(payload["iat"]),
                exp=int(payload["exp"]),
                primary_org_id=UUID(str(payload["oid"])) if payload.get("oid") else None,
                hq_tenant_id=UUID(str(payload["hq_tid"])) if payload.get("hq_tid") else None,
            )

    async def authenticate_bearer(
        self, token: str, *, application_id: str = "eaop_console", trace_id: str = ""
    ) -> GatewayIdentity:
        if self.sdk_verifier is not None:
            try:
                verified = await self.sdk_verifier.verify_bearer_token(token)
            except IAMVerificationError as exc:
                raise UnauthorizedError(exc.message) from exc
            perms = _derive_gateway_permissions(
                verified.effective_roles,
                verified.effective_permissions,
                is_hq_supervisory=verified.is_hq_supervisory,
            )
            return GatewayIdentity(
                tenant_id=verified.claims.tenant_id,
                tenant_code=verified.claims.tenant_code,
                tenant_type=verified.claims.tenant_type,
                user_id=verified.claims.user_id,
                email=verified.email,
                display_name=verified.display_name,
                application_id=application_id,
                roles=verified.effective_roles,
                permissions=perms,
                is_hq_supervisory=verified.is_hq_supervisory,
                trace_id=trace_id,
            )

        # Edge/Gateway mode: local RS256 cryptographic signature verify via shared/iam_sdk + live /auth/me check
        try:
            claims = await self._verify_rs256_claims_with_leeway(token)
        except Exception as exc:
            raise UnauthorizedError(f"Invalid or expired RS256 IAM token: {exc}") from exc

        cache_key = f"{claims.jti}:{claims.token_version}:{claims.pver}"
        profile = await self._fetch_live_profile_via_me(token, cache_key)
        # Ensure live tenant matches cryptographically signed JWT tenant (anti-tamper check)
        if str(profile.get("tenant_id")) != str(claims.tenant_id):
            raise UnauthorizedError("Tenant mismatch between JWT and live IAM session")

        roles = tuple(str(r) for r in (profile.get("roles") or claims.roles))
        raw_perms = frozenset(str(p) for p in (profile.get("permissions") or []))
        is_sup = bool(profile.get("is_hq_supervisory_session")) or ("GROUP_HQ_SUPERVISORY_VIEW" in roles)
        perms = _derive_gateway_permissions(roles, raw_perms, is_hq_supervisory=is_sup)
        return GatewayIdentity(
            tenant_id=claims.tenant_id,
            tenant_code=claims.tenant_code,
            tenant_type=claims.tenant_type,
            user_id=claims.user_id,
            email=str(profile.get("email") or ""),
            display_name=str(profile.get("display_name") or ""),
            application_id=application_id,
            roles=roles,
            permissions=perms,
            is_hq_supervisory=is_sup,
            trace_id=trace_id,
        )


_authenticator_singleton: GatewayIAMAuthenticator | None = None


def get_authenticator() -> GatewayIAMAuthenticator:
    global _authenticator_singleton
    if _authenticator_singleton is None:
        _authenticator_singleton = GatewayIAMAuthenticator()
    return _authenticator_singleton


def set_authenticator_for_tests(auth: GatewayIAMAuthenticator | None) -> None:
    global _authenticator_singleton
    _authenticator_singleton = auth


async def get_current_gateway_identity(request: Request) -> GatewayIdentity:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise UnauthorizedError("Missing Bearer access token")
    token = auth_header[7:].strip()
    if not token:
        raise UnauthorizedError("Empty Bearer access token")

    # Never allow client headers to spoof tenant_id or user_id!
    app_id = (request.headers.get("X-EAOP-App-Id") or "eaop_console").strip()[:64]
    trace_id = getattr(request.state, "trace_id", "")
    identity = await get_authenticator().authenticate_bearer(token, application_id=app_id, trace_id=trace_id)

    # Reject explicit cross-tenant spoofing attempt via X-Tenant-Id header
    spoof_tid = request.headers.get("X-Tenant-Id")
    if spoof_tid and spoof_tid.strip() != str(identity.tenant_id):
        raise ForbiddenError("Cross-tenant context spoofing is strictly forbidden; tenant derives from IAM JWT")
    return identity


def require_gateway_permission(permission: str):
    async def _checker(identity: GatewayIdentity = Depends(get_current_gateway_identity)) -> GatewayIdentity:
        if permission not in identity.permissions:
            raise ForbiddenError(f"Missing required gateway permission: {permission}")
        return identity

    return _checker
