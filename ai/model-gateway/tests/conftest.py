"""Shared async fixtures, ephemeral RSA/JWKS minting via `shared/iam_sdk`, and isolated test DB."""

from __future__ import annotations

import base64
import json
import os
import sys
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

# Ensure ai/model-gateway and shared/iam_sdk are on sys.path
GATEWAY_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = GATEWAY_ROOT.parents[1]
for p in (str(GATEWAY_ROOT), str(REPO_ROOT / "shared" / "iam_sdk")):
    if p not in sys.path:
        sys.path.insert(0, p)

# Set deterministic isolated test env BEFORE importing app settings
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "")
os.environ.setdefault("ALLOW_MOCK_PROVIDER", "true")
os.environ.setdefault("GATEWAY_ENCRYPTION_KEYS", Fernet.generate_key().decode("ascii"))
os.environ.setdefault("GATEWAY_ENCRYPTION_KEY_ID", "test-mk-v1")
os.environ.setdefault("IAM_BASE_URL", "https://iam.test.local")
os.environ.setdefault("IAM_ISSUER", "https://iam.eaop.internal")
os.environ.setdefault("IAM_APP_CODE", "eaop_ai")
os.environ.setdefault("IAM_INTERNAL_SERVICE_KEY", "")

from app.core.config import get_settings  # noqa: E402
from app.core.db import Base, reset_engine_for_tests  # noqa: E402
from app.core.iam_auth import GatewayIAMAuthenticator, set_authenticator_for_tests  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import gateway as _models  # noqa: E402, F401
from app.routing.circuit_breaker import get_circuit_breaker  # noqa: E402
from app.routing.rate_limiter import get_rate_limiter  # noqa: E402


def _b64url_uint(val: int) -> str:
    raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class RS256TestIssuer:
    """Ephemeral RS256 keypair + static JWKS + mock `/api/v1/auth/me` transport for real IAM SDK verification."""

    def __init__(self) -> None:
        self.kid = "test-iam-kid-1"
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub_numbers = self.private_key.public_key().public_numbers()
        self.jwks: dict[str, Any] = {
            "keys": [
                {
                    "kty": "RSA",
                    "use": "sig",
                    "alg": "RS256",
                    "kid": self.kid,
                    "n": _b64url_uint(pub_numbers.n),
                    "e": _b64url_uint(pub_numbers.e),
                }
            ]
        }
        self.profiles_by_token: dict[str, dict[str, Any]] = {}
        self.revoked_tokens: set[str] = set()

    def mint_token(
        self,
        *,
        tenant_id: UUID,
        tenant_code: str,
        tenant_type: str = "SUBSIDIARY",
        user_id: UUID | None = None,
        email: str = "admin@sub-a.internal",
        display_name: str = "Sub A Admin",
        roles: list[str] | None = None,
        permissions: list[str] | None = None,
        is_hq_supervisory: bool = False,
        expired: bool = False,
        audience: str = "eaop_ai",
    ) -> str:
        uid = user_id or uuid4()
        now = datetime.now(timezone.utc)
        exp = now - timedelta(minutes=5) if expired else now + timedelta(minutes=30)
        resolved_roles = roles if roles is not None else ["TENANT_ADMIN"]
        resolved_perms = permissions if permissions is not None else []
        payload = {
            "iss": "https://iam.eaop.internal",
            "sub": str(uid),
            "aud": [audience, "eaop_console"],
            "tid": str(tenant_id),
            "tcode": tenant_code,
            "ttype": tenant_type,
            "sid": str(uuid4()),
            "roles": resolved_roles,
            "ver": 1,
            "pver": "1",
            "jti": str(uuid4()),
            "iat": int(now.timestamp()),
            "exp": int(exp.timestamp()),
        }
        token = jwt.encode(payload, self.private_key, algorithm="RS256", headers={"kid": self.kid})
        self.profiles_by_token[token] = {
            "user_id": str(uid),
            "email": email,
            "display_name": display_name,
            "tenant_id": str(tenant_id),
            "tenant_code": tenant_code,
            "tenant_type": tenant_type,
            "roles": resolved_roles,
            "permissions": resolved_perms,
            "is_hq_supervisory_session": is_hq_supervisory,
        }
        return token

    def build_transport(self) -> httpx.MockTransport:
        def _handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/api/v1/auth/me"):
                auth = request.headers.get("Authorization", "")
                tok = auth[7:].strip() if auth.startswith("Bearer ") else ""
                if not tok or tok in self.revoked_tokens or tok not in self.profiles_by_token:
                    return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "Revoked or unknown session"})
                return httpx.Response(200, json={"code": "OK", "data": self.profiles_by_token[tok]})
            if request.url.path.endswith("/.well-known/jwks.json"):
                return httpx.Response(200, json=self.jwks)
            return httpx.Response(404, json={"detail": "not found"})

        return httpx.MockTransport(_handler)


@pytest.fixture(scope="session")
def rs256_issuer() -> RS256TestIssuer:
    return RS256TestIssuer()


@pytest_asyncio.fixture()
async def db_engine() -> AsyncGenerator[AsyncEngine, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    reset_engine_for_tests(engine)
    yield engine
    reset_engine_for_tests(None)
    await engine.dispose()


@pytest_asyncio.fixture()
async def db_session(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture()
async def client(db_engine: AsyncEngine, rs256_issuer: RS256TestIssuer) -> AsyncGenerator[AsyncClient, None]:
    get_settings.cache_clear()
    get_rate_limiter().reset_memory_for_tests()
    get_circuit_breaker().reset()

    auth = GatewayIAMAuthenticator(
        iam_base_url="https://iam.test.local",
        issuer="https://iam.eaop.internal",
        app_code="eaop_ai",
        internal_service_key="",
        static_jwks=rs256_issuer.jwks,
        http_transport=rs256_issuer.build_transport(),
    )
    set_authenticator_for_tests(auth)

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    set_authenticator_for_tests(None)
    get_rate_limiter().reset_memory_for_tests()
    get_circuit_breaker().reset()


def parse_sse_events(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    cur_event: str | None = None
    for line in raw_body.splitlines():
        if line.startswith("event:"):
            cur_event = line[6:].strip()
        elif line.startswith("data:") and cur_event is not None:
            events.append((cur_event, json.loads(line[5:].strip())))
            cur_event = None
    return events
