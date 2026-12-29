"""Shared async fixtures, real RS256 JWKS issuer via `shared/iam_sdk`, and offline Mock Model Gateway transport."""

from __future__ import annotations

import base64
import json
import os
import re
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
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

AGENT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = AGENT_ROOT.parents[1]
for p in (str(AGENT_ROOT), str(REPO_ROOT / "shared" / "iam_sdk")):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "")
os.environ.setdefault("MODEL_GATEWAY_URL", "https://gateway.test.local")
os.environ.setdefault("ALLOW_MOCK_GATEWAY_FALLBACK", "false")
os.environ.setdefault("IAM_BASE_URL", "https://iam.test.local")
os.environ.setdefault("IAM_ISSUER", "https://iam.eaop.internal")
os.environ.setdefault("IAM_APP_CODE", "eaop_iam")
os.environ.setdefault("IAM_INTERNAL_SERVICE_KEY", "")

from app.clients.model_gateway import ModelGatewayClient, set_model_gateway_client_for_tests  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.db import Base, reset_engine_for_tests  # noqa: E402
from app.core.iam_auth import AgentIAMAuthenticator, set_authenticator_for_tests  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import agent as _models  # noqa: E402, F401
from app.runtime.coordinator import get_run_coordinator  # noqa: E402


def _b64url_uint(val: int) -> str:
    raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class RS256TestIssuer:
    def __init__(self) -> None:
        self.kid = "agent-test-kid-1"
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
        email: str = "admin@sub.internal",
        display_name: str = "Sub Admin",
        roles: list[str] | None = None,
        permissions: list[str] | None = None,
        is_hq_supervisory: bool = False,
        expired: bool = False,
    ) -> tuple[str, UUID]:
        uid = user_id or uuid4()
        now = datetime.now(timezone.utc)
        exp = now - timedelta(minutes=5) if expired else now + timedelta(minutes=30)
        resolved_roles = roles if roles is not None else ["TENANT_ADMIN"]
        resolved_perms = permissions if permissions is not None else []
        payload = {
            "iss": "https://iam.eaop.internal",
            "sub": str(uid),
            "aud": ["eaop_iam", "eaop_console"],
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
        return token, uid

    def build_transport(self) -> httpx.MockTransport:
        def _handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/api/v1/auth/me"):
                auth = request.headers.get("Authorization", "")
                tok = auth[7:].strip() if auth.startswith("Bearer ") else ""
                if not tok or tok in self.revoked_tokens or tok not in self.profiles_by_token:
                    return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "Revoked or unknown"})
                return httpx.Response(200, json={"code": "OK", "data": self.profiles_by_token[tok]})
            if request.url.path.endswith("/.well-known/jwks.json"):
                return httpx.Response(200, json=self.jwks)
            return httpx.Response(404)

        return httpx.MockTransport(_handler)


class MockModelGatewayTransport:
    """Deterministic M3 Model Gateway HTTP responder supporting direct answers, tool calling, and fault injection."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_next = False

    def build_transport(self) -> httpx.MockTransport:
        def _handler(request: httpx.Request) -> httpx.Response:
            if not request.url.path.endswith("/api/v1/ai/chat/completions"):
                return httpx.Response(404)
            body = json.loads(request.content.decode("utf-8"))
            self.calls.append({"headers": dict(request.headers), "body": body})
            if self.fail_next:
                self.fail_next = False
                return httpx.Response(503, json={"code": "MODEL_UNAVAILABLE", "message": "Simulated M3 outage"})

            messages = body.get("messages") or []
            last_user = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"), "")
            tool_obs = [str(m.get("content") or "") for m in messages if m.get("role") == "tool"]

            if "__SIMULATE_GATEWAY_503__" in last_user and len(self.calls) == 1:
                return httpx.Response(503, json={"code": "MODEL_UNAVAILABLE", "message": "Simulated gateway 503"})

            # Trigger deterministic single or multi-tool calls when prompt contains [CALL_TOOL:name:{json}] (T-05)
            matches = list(re.finditer(r"\[CALL_TOOL:([A-Za-z0-9_\-]+):(\{.*?\})\]", last_user))
            if matches and not tool_obs:
                tcalls = []
                for idx, m in enumerate(matches, start=1):
                    tname = m.group(1)
                    args_str = m.group(2)
                    tcalls.append(
                        {
                            "id": f"call_{tname}_{len(self.calls)}_{idx}",
                            "type": "function",
                            "function": {"name": tname, "arguments": args_str},
                        }
                    )
                return httpx.Response(
                    200,
                    json={
                        "code": "OK",
                        "data": {
                            "request_id": f"gwreq-tool-{len(self.calls)}",
                            "model_name": body.get("model") or "mock-gpt-4o",
                            "provider_type": "mock",
                            "content": "",
                            "finish_reason": "tool_calls",
                            "tool_calls": tcalls,
                            "usage": {"input_tokens": 40, "output_tokens": 20 * len(tcalls), "cached_tokens": 0, "total_tokens": 40 + 20 * len(tcalls)},
                            "cost": {"total_cost": "0.000500", "currency": "USD"},
                        },
                    },
                )

            summary_suffix = f" | Observed: {tool_obs[-1]}" if tool_obs else ""
            return httpx.Response(
                200,
                json={
                    "code": "OK",
                    "data": {
                        "request_id": f"gwreq-fin-{len(self.calls)}",
                        "model_name": body.get("model") or "mock-gpt-4o",
                        "provider_type": "mock",
                        "content": f"Verified answer for: {last_user[:80]}{summary_suffix}",
                        "finish_reason": "stop",
                        "tool_calls": [],
                        "usage": {"input_tokens": 50, "output_tokens": 30, "cached_tokens": 0, "total_tokens": 80},
                        "cost": {"total_cost": "0.000700", "currency": "USD"},
                    },
                },
            )

        return httpx.MockTransport(_handler)


@pytest.fixture(scope="session")
def rs256_issuer() -> RS256TestIssuer:
    return RS256TestIssuer()


@pytest.fixture()
def mock_gateway() -> MockModelGatewayTransport:
    return MockModelGatewayTransport()


@pytest_asyncio.fixture()
async def db_engine(tmp_path: Path) -> AsyncGenerator[AsyncEngine, None]:
    db_file = tmp_path / "agent_test.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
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
async def client(
    db_engine: AsyncEngine, rs256_issuer: RS256TestIssuer, mock_gateway: MockModelGatewayTransport
) -> AsyncGenerator[AsyncClient, None]:
    get_settings.cache_clear()
    get_run_coordinator().reset_memory_for_tests()

    auth = AgentIAMAuthenticator(
        iam_base_url="https://iam.test.local",
        issuer="https://iam.eaop.internal",
        app_code="eaop_iam",
        internal_service_key="",
        static_jwks=rs256_issuer.jwks,
        http_transport=rs256_issuer.build_transport(),
    )
    set_authenticator_for_tests(auth)
    set_model_gateway_client_for_tests(
        ModelGatewayClient(
            base_url="https://gateway.test.local",
            http_transport=mock_gateway.build_transport(),
            allow_mock_fallback=False,
        )
    )

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    set_authenticator_for_tests(None)
    set_model_gateway_client_for_tests(None)
    get_run_coordinator().reset_memory_for_tests()
