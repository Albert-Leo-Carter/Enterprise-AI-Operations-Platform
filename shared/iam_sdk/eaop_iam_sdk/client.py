"""High-level EAOP IAM verifier combining local JWKS verification, Redis revocation checks, and AuthZ resolution."""

from __future__ import annotations

from collections import OrderedDict
import threading
import time
from typing import Any

import httpx

from eaop_iam_sdk.claims import IAMTokenClaims, VerifiedIdentity
from eaop_iam_sdk.jwks import JWKSClient


class IAMVerificationError(Exception):
    def __init__(self, message: str, *, code: str = "UNAUTHORIZED_401") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class IAMVerifier:
    """Client verifier embedded into EAOP business apps (ReconcileX and future apps/*)."""

    def __init__(
        self,
        *,
        iam_base_url: str,
        issuer: str,
        app_code: str,
        internal_service_key: str = "",
        redis_url: str = "",
        authz_cache_ttl_seconds: int = 30,
        authz_cache_maxsize: int = 4096,
        fail_closed_on_redis_error: bool = False,
        http_timeout: float = 3.0,
        static_jwks: dict[str, Any] | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.iam_base_url = iam_base_url.rstrip("/")
        self.issuer = issuer
        self.app_code = app_code.strip().lower()
        self.internal_service_key = internal_service_key.strip()
        self.redis_url = redis_url.strip()
        self.authz_cache_ttl_seconds = max(int(authz_cache_ttl_seconds), 5)
        self.authz_cache_maxsize = max(int(authz_cache_maxsize), 64)
        self.fail_closed_on_redis_error = bool(fail_closed_on_redis_error)
        self.http_timeout = http_timeout
        self._http_transport = http_transport
        self.jwks_client = JWKSClient(
            jwks_url=f"{self.iam_base_url}/.well-known/jwks.json",
            issuer=self.issuer,
            http_timeout=http_timeout,
            static_jwks=static_jwks,
        )
        self._cache_lock = threading.Lock()
        self._authz_cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._redis_client: Any = None
        self._redis_retry_after: float = 0.0

    def _get_redis(self):
        if not self.redis_url or not self.redis_url.startswith(("redis://", "rediss://")):
            return None
        now = time.monotonic()
        if now < self._redis_retry_after:
            return None
        if self._redis_client is not None:
            return self._redis_client
        try:
            import redis as redis_lib

            c = redis_lib.Redis.from_url(
                self.redis_url,
                socket_connect_timeout=0.05,
                socket_timeout=0.1,
                decode_responses=True,
            )
            c.ping()
            self._redis_client = c
            return c
        except Exception:
            self._redis_client = None
            self._redis_retry_after = now + 30.0
            return None

    def _check_redis_revocation(self, claims: IAMTokenClaims) -> None:
        if not self.redis_url or not self.redis_url.startswith(("redis://", "rediss://")):
            return
        r = self._get_redis()
        if r is None:
            if self.fail_closed_on_redis_error:
                raise IAMVerificationError(
                    "Token revocation store unavailable (fail-closed)",
                    code="REVOCATION_STORE_UNAVAILABLE_503",
                )
            return
        try:
            if r.exists(f"eaop:iam:revoked:jti:{claims.jti}"):
                raise IAMVerificationError("Access token has been revoked", code="TOKEN_REVOKED_401")
            if r.exists(f"eaop:iam:revoked:sid:{claims.session_id}"):
                raise IAMVerificationError("Session has been revoked", code="TOKEN_REVOKED_401")
            uver = r.get(f"eaop:iam:uver:{claims.user_id}")
            if uver is not None and claims.token_version < int(uver):
                raise IAMVerificationError(
                    "Access token superseded by security state change", code="TOKEN_REVOKED_401"
                )
        except IAMVerificationError:
            raise
        except Exception as exc:
            self._redis_client = None
            self._redis_retry_after = time.monotonic() + 30.0
            if self.fail_closed_on_redis_error:
                raise IAMVerificationError(
                    "Token revocation store check failed (fail-closed)",
                    code="REVOCATION_STORE_UNAVAILABLE_503",
                ) from exc

    def _put_authz_cache(self, cache_key: str, expires_at: float, data: dict[str, Any], now: float) -> None:
        with self._cache_lock:
            if cache_key in self._authz_cache:
                self._authz_cache.move_to_end(cache_key)
            self._authz_cache[cache_key] = (expires_at, data)
            if len(self._authz_cache) > self.authz_cache_maxsize:
                expired_keys = [k for k, (exp, _) in self._authz_cache.items() if exp <= now]
                for k in expired_keys:
                    self._authz_cache.pop(k, None)
                while len(self._authz_cache) > self.authz_cache_maxsize:
                    self._authz_cache.popitem(last=False)

    async def _fetch_effective_authz(self, claims: IAMTokenClaims) -> dict[str, Any]:
        cache_key = f"{claims.tenant_id}:{claims.user_id}:{self.app_code}:{claims.token_version}:{claims.pver}:{claims.hq_tenant_id or ''}"
        now = time.monotonic()
        with self._cache_lock:
            hit = self._authz_cache.get(cache_key)
            if hit is not None and hit[0] > now:
                self._authz_cache.move_to_end(cache_key)
                return hit[1]
            if hit is not None:
                self._authz_cache.pop(cache_key, None)

        params: dict[str, str] = {
            "tenant_id": str(claims.tenant_id),
            "app_code": self.app_code,
        }
        if claims.hq_tenant_id:
            params["hq_tenant_id"] = str(claims.hq_tenant_id)
        headers = {
            "X-IAM-App-Code": self.app_code,
            "X-IAM-Service-Key": self.internal_service_key,
        }
        client_kwargs: dict[str, Any] = {"timeout": self.http_timeout}
        if self._http_transport is not None:
            client_kwargs["transport"] = self._http_transport
            client_kwargs["base_url"] = self.iam_base_url
            url = f"/api/v1/internal/users/{claims.user_id}/effective-authz"
        else:
            url = f"{self.iam_base_url}/api/v1/internal/users/{claims.user_id}/effective-authz"

        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.get(url, params=params, headers=headers)
        if resp.status_code != 200:
            raise IAMVerificationError(
                f"IAM authorization lookup rejected (HTTP {resp.status_code})",
                code="TOKEN_REVOKED_401",
            )
        data = resp.json()["data"]
        if int(data.get("token_version", 0)) != claims.token_version:
            raise IAMVerificationError("Access token version superseded", code="TOKEN_REVOKED_401")

        self._put_authz_cache(cache_key, now + self.authz_cache_ttl_seconds, data, now)
        return data

    async def verify_bearer_token(self, token: str) -> VerifiedIdentity:
        try:
            claims = await self.jwks_client.verify_token_async(token, audience=self.app_code)
        except Exception as exc:
            raise IAMVerificationError(f"Invalid or expired IAM access token: {exc}") from exc

        self._check_redis_revocation(claims)
        authz = await self._fetch_effective_authz(claims)
        roles = tuple(str(r) for r in (authz.get("roles") or []))
        perms = frozenset(str(p) for p in (authz.get("permissions") or []))
        return VerifiedIdentity(
            claims=claims,
            email=str(authz.get("email") or ""),
            display_name=str(authz.get("display_name") or ""),
            effective_roles=roles,
            effective_permissions=perms,
            primary_org_path=authz.get("primary_org_path"),
            is_hq_supervisory=("GROUP_HQ_SUPERVISORY_VIEW" in roles),
        )
