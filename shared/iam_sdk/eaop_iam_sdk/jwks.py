"""RS256 JWKS fetcher, kid cache, and local asymmetric JWT verifier."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any
from uuid import UUID

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm

from eaop_iam_sdk.claims import IAMTokenClaims


class JWKSClient:
    """Thread-safe JWKS public key cache supporting zero-downtime key rotation."""

    def __init__(
        self,
        *,
        jwks_url: str,
        issuer: str,
        cache_ttl_seconds: int = 300,
        http_timeout: float = 3.0,
        static_jwks: dict[str, Any] | None = None,
        refresh_cooldown_seconds: float = 15.0,
    ) -> None:
        self.jwks_url = jwks_url
        self.issuer = issuer
        self.cache_ttl_seconds = max(int(cache_ttl_seconds), 10)
        self.http_timeout = http_timeout
        self.refresh_cooldown_seconds = max(float(refresh_cooldown_seconds), 0.0)
        self._lock = threading.Lock()
        self._async_refresh_lock: asyncio.Lock | None = None
        self._keys: dict[str, Any] = {}
        self._expires_at: float = 0.0
        self._last_fetch_at: float = 0.0
        if static_jwks is not None:
            self.load_jwks(static_jwks)

    def load_jwks(self, jwks_payload: dict[str, Any]) -> None:
        parsed: dict[str, Any] = {}
        for jwk in jwks_payload.get("keys", []):
            kid = jwk.get("kid")
            if kid and jwk.get("kty") == "RSA":
                parsed[str(kid)] = RSAAlgorithm.from_jwk(json.dumps(jwk))
        with self._lock:
            self._keys = parsed
            now = time.monotonic()
            self._expires_at = now + self.cache_ttl_seconds
            self._last_fetch_at = now

    def _can_refresh_now(self) -> bool:
        now = time.monotonic()
        with self._lock:
            if not self._keys or now >= self._expires_at:
                return True
            if self.refresh_cooldown_seconds <= 0.0:
                return True
            return (now - self._last_fetch_at) >= self.refresh_cooldown_seconds

    def _fetch_jwks_sync(self) -> None:
        if not self._can_refresh_now():
            return
        resp = httpx.get(self.jwks_url, timeout=self.http_timeout)
        resp.raise_for_status()
        self.load_jwks(resp.json())

    async def _fetch_jwks_async(self) -> None:
        if self._async_refresh_lock is None:
            self._async_refresh_lock = asyncio.Lock()
        async with self._async_refresh_lock:
            if not self._can_refresh_now():
                return
            async with httpx.AsyncClient(timeout=self.http_timeout) as client:
                resp = await client.get(self.jwks_url)
                resp.raise_for_status()
                self.load_jwks(resp.json())

    def _get_cached_key(self, kid: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            if now < self._expires_at and kid in self._keys:
                return self._keys[kid]
        return None

    async def verify_token_async(self, token: str, *, audience: str) -> IAMTokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise ValueError("Malformed JWT header") from exc

        if header.get("alg") != "RS256":
            raise ValueError("Unsupported JWT algorithm; RS256 required")
        kid = header.get("kid")
        if not kid:
            raise ValueError("Missing JWT kid header")

        pub_key = self._get_cached_key(str(kid))
        if pub_key is None:
            await self._fetch_jwks_async()
            pub_key = self._get_cached_key(str(kid))
        if pub_key is None:
            raise ValueError(f"Signing key kid '{kid}' not found in JWKS")

        return self._decode_with_key(token, pub_key, audience=audience)

    def verify_token_sync(self, token: str, *, audience: str) -> IAMTokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise ValueError("Malformed JWT header") from exc

        if header.get("alg") != "RS256":
            raise ValueError("Unsupported JWT algorithm; RS256 required")
        kid = header.get("kid")
        if not kid:
            raise ValueError("Missing JWT kid header")

        pub_key = self._get_cached_key(str(kid))
        if pub_key is None:
            self._fetch_jwks_sync()
            pub_key = self._get_cached_key(str(kid))
        if pub_key is None:
            raise ValueError(f"Signing key kid '{kid}' not found in JWKS")

        return self._decode_with_key(token, pub_key, audience=audience)

    def _decode_with_key(self, token: str, pub_key: Any, *, audience: str) -> IAMTokenClaims:
        payload = jwt.decode(
            token,
            pub_key,
            algorithms=["RS256"],
            issuer=self.issuer,
            audience=audience,
            options={"require": ["iss", "sub", "aud", "tid", "tcode", "sid", "jti", "ver", "iat", "exp"]},
        )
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
