"""Shared pytest fixtures for EAOP Enterprise Unified Data Platform (`data/`)."""

from __future__ import annotations

import json
import time
from typing import Any
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import attach_monorepo_packages, clear_settings_cache
from app.core.db import Base, reset_engine_for_tests
from app.core.iam_auth import DataIAMAuthenticator, set_authenticator_for_tests
from app.core.redis_coordinator import DataRedisCoordinator, set_data_coordinator_for_tests
from app.main import create_app

attach_monorepo_packages()

import governance.models  # noqa: E402, F401
import integration.models  # noqa: E402, F401
from integration.service import set_outbound_http_transport_for_tests  # noqa: E402
import lineage.models  # noqa: E402, F401
import metadata.models  # noqa: E402, F401
import quality.models  # noqa: E402, F401

_RSA_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_RSA_PUBLIC_KEY = _RSA_PRIVATE_KEY.public_key()
_JWK_DICT = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_RSA_PUBLIC_KEY))
_JWK_DICT["kid"] = "test-data-kid-1"
_JWK_DICT["use"] = "sig"
_JWK_DICT["alg"] = "RS256"
_STATIC_JWKS = {"keys": [_JWK_DICT]}


def mint_iam_jwt(
    *,
    tenant_id: UUID,
    user_id: UUID,
    roles: list[str],
    tenant_code: str = "SUB-A",
    tenant_type: str = "SUBSIDIARY",
    email: str = "data-eng@eaop.local",
    is_hq_supervisory: bool = False,
    issuer: str = "https://iam.eaop.internal",
    audience: str = "eaop_data",
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": issuer,
        "sub": str(user_id),
        "aud": [audience],
        "tid": str(tenant_id),
        "tcode": tenant_code,
        "ttype": tenant_type,
        "sid": str(uuid4()),
        "jti": uuid4().hex,
        "ver": 1,
        "roles": roles,
        "pver": "1",
        "iat": now - 5,
        "exp": now + 3600,
        "email": email,
        "is_hq_supervisory_session": is_hq_supervisory,
    }
    return jwt.encode(payload, _RSA_PRIVATE_KEY, algorithm="RS256", headers={"kid": "test-data-kid-1"})


@pytest_asyncio.fixture
async def data_env(monkeypatch, tmp_path):
    db_file = tmp_path / "data_platform_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("REDIS_URL", "")
    monkeypatch.setenv("HEALTH_REQUIRE_REDIS", "false")
    monkeypatch.setenv("CONNECTOR_SSRF_RESOLVE_DNS", "false")
    clear_settings_cache()

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    reset_engine_for_tests(engine)

    coord = DataRedisCoordinator(redis_url="", key_prefix="eaop:data:", fail_closed_on_redis_error=True)
    set_data_coordinator_for_tests(coord)

    def _iam_handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("Authorization", "")
        token = auth[7:].strip()
        claims = jwt.decode(token, _RSA_PUBLIC_KEY, algorithms=["RS256"], options={"verify_aud": False})
        return httpx.Response(
            200,
            json={
                "code": "OK",
                "data": {
                    "user_id": claims["sub"],
                    "tenant_id": claims["tid"],
                    "email": claims.get("email", "data-eng@eaop.local"),
                    "display_name": "Data Test User",
                    "roles": claims.get("roles", []),
                    "permissions": [],
                    "is_hq_supervisory_session": bool(claims.get("is_hq_supervisory_session", False)),
                },
            },
        )

    auth = DataIAMAuthenticator(
        iam_base_url="http://iam.test.local",
        issuer="https://iam.eaop.internal",
        app_code="eaop_data",
        internal_service_key="",
        static_jwks=_STATIC_JWKS,
        http_transport=httpx.MockTransport(_iam_handler),
    )
    set_authenticator_for_tests(auth)
    set_outbound_http_transport_for_tests(None)

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield {
            "client": client,
            "engine": engine,
            "coordinator": coord,
            "mint": mint_iam_jwt,
        }

    set_outbound_http_transport_for_tests(None)
    set_authenticator_for_tests(None)
    set_data_coordinator_for_tests(None)
    reset_engine_for_tests(None)
    await engine.dispose()
    clear_settings_cache()
