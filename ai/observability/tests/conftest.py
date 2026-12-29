"""Test fixtures for EAOP Phase 3 M7 Unified AI Observability Engine."""

from __future__ import annotations

import base64
import time
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import clear_settings_cache
from app.core.db import Base, reset_engine_for_tests
from app.core.iam_auth import ObsIAMAuthenticator, set_authenticator_for_tests
from app.core.redis_client import ObsRedisStore, set_redis_store_for_tests
from app.main import create_app

import app.models.observability  # noqa: F401


def _b64u_int(val: int) -> str:
    raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


@pytest.fixture(scope="session")
def rsa_keypair() -> tuple[Any, dict[str, Any]]:
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_nums = priv.public_key().public_numbers()
    jwks = {
        "keys": [
            {
                "kty": "RSA",
                "kid": "m7-test-kid-1",
                "use": "sig",
                "alg": "RS256",
                "n": _b64u_int(pub_nums.n),
                "e": _b64u_int(pub_nums.e),
            }
        ]
    }
    return priv, jwks


@pytest.fixture
def tenant_ids() -> dict[str, UUID]:
    return {
        "tenant_a": uuid4(),
        "tenant_b": uuid4(),
        "tenant_hq": uuid4(),
    }


@pytest.fixture
def user_ids() -> dict[str, UUID]:
    return {
        "a_admin": uuid4(),
        "a_operator": uuid4(),
        "a_auditor": uuid4(),
        "hq_sup": uuid4(),
        "b_admin": uuid4(),
    }


@pytest.fixture
def token_factory(rsa_keypair):
    priv, _ = rsa_keypair

    def _mint(
        *,
        tenant_id: UUID,
        tenant_code: str,
        user_id: UUID,
        roles: list[str],
        permissions: list[str] | None = None,
        is_hq_supervisory: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        now = int(time.time())
        payload = {
            "iss": "eaop-iam",
            "sub": str(user_id),
            "aud": ["eaop_ai"],
            "tid": str(tenant_id),
            "tcode": tenant_code,
            "ttype": "HQ" if is_hq_supervisory else "SUBSIDIARY",
            "sid": str(uuid4()),
            "jti": uuid4().hex,
            "ver": 1,
            "roles": roles,
            "pver": "v1",
            "iat": now,
            "exp": now + 3600,
        }
        token = jwt.encode(payload, priv, algorithm="RS256", headers={"kid": "m7-test-kid-1"})
        profile = {
            "tenant_id": str(tenant_id),
            "user_id": str(user_id),
            "email": f"{user_id.hex[:8]}@eaop.local",
            "display_name": f"User-{user_id.hex[:6]}",
            "roles": roles,
            "permissions": permissions or [],
            "org_ids": [],
            "is_hq_supervisory_session": is_hq_supervisory,
        }
        return token, profile

    return _mint


@pytest_asyncio.fixture
async def obs_env(monkeypatch, tmp_path, rsa_keypair, tenant_ids, user_ids, token_factory):
    _, jwks = rsa_keypair
    db_file = tmp_path / "m7_obs_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("SYNC_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("REDIS_URL", "")
    monkeypatch.setenv("ALLOW_IN_MEMORY_REDIS_FOR_TESTS", "true")
    monkeypatch.setenv("SSRF_RESOLVE_DNS", "false")
    clear_settings_cache()

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    reset_engine_for_tests(engine)

    profiles_by_token: dict[str, dict[str, Any]] = {}
    tokens: dict[str, str] = {}

    specs = {
        "a_admin": (tenant_ids["tenant_a"], "T_ALPHA", user_ids["a_admin"], ["TENANT_ADMIN"], False),
        "a_operator": (tenant_ids["tenant_a"], "T_ALPHA", user_ids["a_operator"], ["BUSINESS_OPERATOR"], False),
        "a_auditor": (tenant_ids["tenant_a"], "T_ALPHA", user_ids["a_auditor"], ["AUDITOR"], False),
        "hq_sup": (tenant_ids["tenant_hq"], "T_HQ", user_ids["hq_sup"], ["GROUP_HQ_SUPERVISORY_VIEW"], True),
        "b_admin": (tenant_ids["tenant_b"], "T_BETA", user_ids["b_admin"], ["TENANT_ADMIN"], False),
    }
    for name, (tid, tcode, uid, roles, is_sup) in specs.items():
        tok, prof = token_factory(
            tenant_id=tid,
            tenant_code=tcode,
            user_id=uid,
            roles=roles,
            is_hq_supervisory=is_sup,
        )
        tokens[name] = tok
        profiles_by_token[tok] = prof

    def _iam_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/me":
            auth = request.headers.get("Authorization", "")
            tok = auth[7:].strip() if auth.startswith("Bearer ") else ""
            prof = profiles_by_token.get(tok)
            if prof is not None:
                return httpx.Response(200, json={"code": "OK", "data": prof})
            return httpx.Response(401, json={"code": "UNAUTHORIZED"})
        return httpx.Response(404)

    auth = ObsIAMAuthenticator(
        iam_base_url="http://iam.test",
        issuer="eaop-iam",
        app_code="eaop_ai",
        internal_service_key="",
        static_jwks=jwks,
        http_transport=httpx.MockTransport(_iam_handler),
    )
    set_authenticator_for_tests(auth)
    redis_store = ObsRedisStore(redis_url="")
    set_redis_store_for_tests(redis_store)

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield {
            "client": client,
            "tokens": tokens,
            "tenant_ids": tenant_ids,
            "user_ids": user_ids,
            "engine": engine,
            "redis_store": redis_store,
        }

    set_authenticator_for_tests(None)
    set_redis_store_for_tests(None)
    reset_engine_for_tests(None)
    await engine.dispose()
    clear_settings_cache()
