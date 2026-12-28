"""Unit tests for eaop_iam_sdk W1 hardening (JWKS cooldown, bounded cache, fail-closed Redis)."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from eaop_iam_sdk.claims import IAMTokenClaims
from eaop_iam_sdk.client import IAMVerificationError, IAMVerifier
from eaop_iam_sdk.jwks import JWKSClient


def test_jwks_unknown_kid_refresh_cooldown_prevents_amplification(monkeypatch: pytest.MonkeyPatch) -> None:
    client = JWKSClient(
        jwks_url="http://iam.local/.well-known/jwks.json",
        issuer="eaop-iam",
        refresh_cooldown_seconds=15.0,
    )
    fetch_calls = 0

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"keys": []}

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url: str):
            nonlocal fetch_calls
            fetch_calls += 1
            return _FakeResp()

    monkeypatch.setattr("eaop_iam_sdk.jwks.httpx.AsyncClient", _FakeAsyncClient)
    # Seed non-empty key map so cooldown applies after first load
    client._keys = {"known-kid": object()}
    client._expires_at = 1e18
    client._last_fetch_at = 0.0

    async def _run() -> None:
        # First miss triggers 1 fetch; subsequent rapid misses within 15s MUST NOT refetch
        await client._fetch_jwks_async()
        client._keys = {"known-kid": object()}  # keep non-empty
        await client._fetch_jwks_async()
        await client._fetch_jwks_async()

    asyncio.run(_run())
    assert fetch_calls == 1


def test_authz_cache_is_bounded() -> None:
    verifier = IAMVerifier(
        iam_base_url="http://iam.local",
        issuer="eaop-iam",
        app_code="reconcilex",
        authz_cache_maxsize=64,
    )
    for i in range(120):
        verifier._put_authz_cache(f"k-{i}", 9999999999.0, {"roles": []}, 100.0)
    assert len(verifier._authz_cache) == 64
    assert "k-0" not in verifier._authz_cache
    assert "k-119" in verifier._authz_cache


def test_fail_closed_on_redis_error_rejects_when_redis_unavailable() -> None:
    verifier = IAMVerifier(
        iam_base_url="http://iam.local",
        issuer="eaop-iam",
        app_code="reconcilex",
        redis_url="redis://127.0.0.1:1/0",
        fail_closed_on_redis_error=True,
    )
    claims = IAMTokenClaims(
        issuer="eaop-iam",
        user_id=uuid4(),
        tenant_id=uuid4(),
        tenant_code="T1",
        tenant_type="SUBSIDIARY",
        session_id=uuid4(),
        jti="jti-1",
        token_version=1,
        roles=("USER",),
        pver="1",
        audiences=("reconcilex",),
        iat=100,
        exp=9999999999,
    )
    with pytest.raises(IAMVerificationError) as exc_info:
        verifier._check_redis_revocation(claims)
    assert exc_info.value.code == "REVOCATION_STORE_UNAVAILABLE_503"
