"""Shared pytest fixtures for IndustrialX unit, security, and integration tests."""

from __future__ import annotations

import json
import time
from typing import Any
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
from jwt.algorithms import RSAAlgorithm
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import clear_settings_cache
from app.core.db import Base, reset_engine_for_tests
from app.core.iam_auth import INDXIAMAuthenticator, set_authenticator_for_tests
from app.core.redis_coordinator import INDXRedisCoordinator, set_indx_coordinator_for_tests
from app.main import create_app
import app.models.indx_models  # noqa: F401
from app.services.ai_diagnostic_service import set_model_gateway_transport_for_tests
from app.services.approval_client import set_approval_http_transport_for_tests


def _generate_rsa_keypair() -> tuple[Any, dict[str, Any], str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    kid = "test-indx-kid-1"
    jwk["kid"] = kid
    jwk["use"] = "sig"
    jwk["alg"] = "RS256"
    return private_key, {"keys": [jwk]}, kid


@pytest_asyncio.fixture
async def indx_env(tmp_path, monkeypatch):
    db_file = tmp_path / "test_indx.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("REDIS_URL", "")
    monkeypatch.setenv("HEALTH_REQUIRE_REDIS", "false")
    monkeypatch.setenv("APPROVAL_CENTER_BASE_URL", "")
    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "")
    monkeypatch.setenv("OUTBOUND_SSRF_RESOLVE_DNS", "false")
    clear_settings_cache()

    engine = create_async_engine(db_url, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    reset_engine_for_tests(engine)

    priv_key, jwks_doc, kid = _generate_rsa_keypair()
    profiles: dict[str, dict[str, Any]] = {}

    async def _iam_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/me":
            auth_h = request.headers.get("Authorization", "")
            tok = auth_h[7:].strip() if auth_h.startswith("Bearer ") else ""
            prof = profiles.get(tok)
            if prof is None:
                return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "Invalid session"})
            return httpx.Response(200, json={"code": "OK", "data": prof})
        return httpx.Response(404)

    auth = INDXIAMAuthenticator(
        iam_base_url="http://iam.test.local",
        issuer="https://iam.eaop.internal",
        app_code="eaop_industrialx",
        internal_service_key="",
        static_jwks=jwks_doc,
        http_transport=httpx.MockTransport(_iam_handler),
    )
    set_authenticator_for_tests(auth)
    set_indx_coordinator_for_tests(INDXRedisCoordinator(redis_url="", key_prefix="eaop:indx:"))
    set_approval_http_transport_for_tests(None)
    set_model_gateway_transport_for_tests(None)

    def make_token(
        *,
        tenant_id: UUID | None = None,
        tenant_code: str = "sub_plant_alpha",
        tenant_type: str = "SUBSIDIARY",
        user_id: UUID | None = None,
        email: str = "engineer@alpha.eaop",
        display_name: str = "Alpha Plant Engineer",
        roles: tuple[str, ...] = ("TENANT_ADMIN",),
        is_hq_supervisory: bool = False,
    ) -> tuple[str, UUID, UUID]:
        tid = tenant_id or uuid4()
        uid = user_id or uuid4()
        now = int(time.time())
        jti = uuid4().hex
        payload = {
            "iss": "https://iam.eaop.internal",
            "sub": str(uid),
            "aud": ["eaop_industrialx", "eaop_console"],
            "tid": str(tid),
            "tcode": tenant_code,
            "ttype": tenant_type,
            "sid": str(uuid4()),
            "jti": jti,
            "ver": 1,
            "pver": "v1",
            "roles": list(roles),
            "iat": now - 5,
            "exp": now + 3600,
        }
        tok = jwt.encode(payload, priv_key, algorithm="RS256", headers={"kid": kid})
        profiles[tok] = {
            "user_id": str(uid),
            "tenant_id": str(tid),
            "email": email,
            "display_name": display_name,
            "roles": list(roles),
            "permissions": [],
            "is_hq_supervisory_session": is_hq_supervisory,
        }
        return tok, tid, uid

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with httpx.AsyncClient(transport=transport, base_url="http://indx.test") as client:
        yield {
            "client": client,
            "engine": engine,
            "session_factory": session_factory,
            "make_token": make_token,
        }

    set_authenticator_for_tests(None)
    set_indx_coordinator_for_tests(None)
    set_approval_http_transport_for_tests(None)
    set_model_gateway_transport_for_tests(None)
    reset_engine_for_tests(None)
    await engine.dispose()
    clear_settings_cache()
