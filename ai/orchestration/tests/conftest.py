"""Pytest fixtures for EAOP Multi-Agent Orchestration (M5) test suite."""

from __future__ import annotations

import base64
import json
import time
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
import pytest_asyncio
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.clients.agent_engine import AgentEngineClient, set_agent_engine_client_for_tests
from app.clients.model_gateway import ModelGatewayClient, set_model_gateway_client_for_tests
from app.core.db import Base, reset_engine_for_tests
from app.core.iam_auth import OrchIAMAuthenticator, set_authenticator_for_tests
from app.main import create_app
from app.runtime.coordinator import OrchCoordinator, reset_orch_coordinator_for_tests


def _b64url_uint(n: int) -> str:
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


@pytest.fixture(scope="session")
def rsa_keypair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = priv.public_key()
    nums = pub.public_numbers()
    jwk = {
        "kty": "RSA",
        "kid": "test-orch-kid-1",
        "use": "sig",
        "alg": "RS256",
        "n": _b64url_uint(nums.n),
        "e": _b64url_uint(nums.e),
    }
    return priv, {"keys": [jwk]}


def make_jwt(
    priv_key,
    *,
    tenant_id: UUID,
    user_id: UUID,
    roles: list[str],
    tenant_code: str = "sub_a",
    tenant_type: str = "SUBSIDIARY",
) -> str:
    now = int(time.time())
    payload = {
        "iss": "https://iam.eaop.internal",
        "sub": str(user_id),
        "aud": "eaop_iam",
        "tid": str(tenant_id),
        "tcode": tenant_code,
        "ttype": tenant_type,
        "sid": str(uuid4()),
        "jti": str(uuid4()),
        "ver": 1,
        "roles": roles,
        "pver": "v1",
        "iat": now,
        "exp": now + 3600,
    }
    return jwt.encode(payload, priv_key, algorithm="RS256", headers={"kid": "test-orch-kid-1"})


class FakeUpstreams:
    """In-memory mock transport for IAM `/auth/me`, M3 Model Gateway, and M4 Agent Engine."""

    def __init__(self) -> None:
        self.profiles_by_token: dict[str, dict[str, Any]] = {}
        self.m4_agents: list[dict[str, Any]] = [
            {"id": "ag-reconcile", "agent_code": "reconcile_analyst", "version": 1, "tool_permissions": ["ai:agent:run", "reconcilex:read"]},
            {"id": "ag-audit", "agent_code": "erp_audit_agent", "version": 1, "tool_permissions": ["ai:agent:run", "audit:read"]},
            {"id": "ag-writer", "agent_code": "summary_writer", "version": 1, "tool_permissions": ["ai:agent:run"]},
            {"id": "ag-erp-write", "agent_code": "erp_write_agent", "version": 1, "tool_permissions": ["ai:agent:run", "erp:write"]},
        ]
        self.m4_dispatches: list[dict[str, Any]] = []
        self.m4_cancellations: list[str] = []
        self.m4_runs_by_idem: dict[str, dict[str, Any]] = {}
        self.m4_runs_by_id: dict[str, dict[str, Any]] = {}
        self.fail_once_nodes: set[str] = set()
        self.wait_once_nodes: set[str] = set()
        self.custom_m4_cost: dict[str, tuple[str, str]] = {}  # agent_code -> (cost, currency)
        self.custom_m3_responses: list[dict[str, Any]] = []

    def register_user(
        self,
        token: str,
        *,
        tenant_id: UUID,
        user_id: UUID,
        roles: list[str],
        permissions: list[str] | None = None,
        is_hq_supervisory: bool = False,
        email: str = "user@eaop.internal",
    ) -> None:
        self.profiles_by_token[token] = {
            "user_id": str(user_id),
            "tenant_id": str(tenant_id),
            "email": email,
            "display_name": email.split("@")[0],
            "roles": roles,
            "permissions": permissions or [],
            "is_hq_supervisory_session": is_hq_supervisory,
        }

    def iam_handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/me":
            auth = request.headers.get("Authorization", "")
            tok = auth[7:].strip() if auth.startswith("Bearer ") else ""
            prof = self.profiles_by_token.get(tok)
            if not prof:
                return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "Invalid token"})
            return httpx.Response(200, json={"code": "OK", "data": prof})
        return httpx.Response(404, json={"code": "NOT_FOUND"})

    def m3_handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/ai/chat/completions":
            body = json.loads(request.content.decode("utf-8"))
            if self.custom_m3_responses:
                custom = self.custom_m3_responses.pop(0)
                return httpx.Response(200, json={"code": "OK", "data": custom})

            messages = body.get("messages") or []
            joined = " ".join(str(m.get("content") or "") for m in messages)
            if "SUPERVISOR_ROUTING_MODE" in joined:
                content = json.dumps({"done": True, "next_node": None, "instruction": "", "final_summary": "Done"})
                for m in reversed(messages):
                    raw = str(m.get("content") or "")
                    if "CANDIDATE_NODES:" in raw:
                        meta = json.loads(raw.split("CANDIDATE_NODES:", 1)[1].strip())
                        rem = [c for c in meta["candidates"] if c not in set(meta["completed"])]
                        if rem:
                            content = json.dumps(
                                {"done": False, "next_node": rem[0], "instruction": f"Run {rem[0]}", "final_summary": ""}
                            )
                        else:
                            content = json.dumps(
                                {"done": True, "next_node": None, "instruction": "", "final_summary": "Supervisor complete"}
                            )
                        break
            else:
                steps = []
                for m in reversed(messages):
                    raw = str(m.get("content") or "")
                    if "PLANNER_SPEC:" in raw:
                        spec = json.loads(raw.split("PLANNER_SPEC:", 1)[1].strip())
                        for idx, ag in enumerate(spec.get("available_agents") or ["reconcile_analyst"], start=1):
                            steps.append(
                                {
                                    "step_id": f"step_{idx}",
                                    "label": f"Step {idx} ({ag})",
                                    "target_agent_code": ag,
                                    "depends_on": [f"step_{idx - 1}"] if idx > 1 else [],
                                    "expected_output_schema": {"summary": "string"},
                                    "requires_write": bool(spec.get("requires_write")) if idx == len(spec.get("available_agents", [])) else False,
                                }
                            )
                        break
                content = json.dumps({"plan_steps": steps})
            return httpx.Response(
                200,
                json={
                    "code": "OK",
                    "data": {
                        "request_id": f"m3-{uuid4().hex[:8]}",
                        "model_name": "mock-planner",
                        "provider_type": "mock",
                        "content": content,
                        "usage": {"input_tokens": 30, "output_tokens": 20, "total_tokens": 50},
                        "cost": {"total_cost": "0.000100", "currency": "USD"},
                    },
                },
            )
        return httpx.Response(404)

    def m4_handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/ai/agents" and request.method == "GET":
            return httpx.Response(200, json={"code": "OK", "data": self.m4_agents})

        if path == "/api/v1/ai/runs" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            idem = request.headers.get("Idempotency-Key") or body.get("idempotency_key") or ""
            if idem and idem in self.m4_runs_by_idem:
                return httpx.Response(201, json={"code": "OK", "data": self.m4_runs_by_idem[idem]})

            ag_id = body["agent_id"]
            ag = next((a for a in self.m4_agents if a["id"] == ag_id), {"agent_code": ag_id, "version": 1})
            ag_code = ag["agent_code"]
            self.m4_dispatches.append({"agent_id": ag_id, "agent_code": ag_code, "idempotency_key": idem, "prompt": body["prompt"]})

            run_id = f"m4run-{uuid4().hex[:10]}"
            cost_val, cur = self.custom_m4_cost.get(ag_code, ("0.000200", "USD"))

            # Check simulated failure or WAITING
            status = "SUCCEEDED"
            out_payload: dict[str, Any] = {
                "answer": f"Result from {ag_code} (contact 13812345678)",
                "route": "audit_needed",
            }
            if ag_code in self.fail_once_nodes:
                self.fail_once_nodes.remove(ag_code)
                status = "FAILED"
                out_payload = {"error": "Transient sub-agent error"}
            elif ag_code in self.wait_once_nodes:
                self.wait_once_nodes.remove(ag_code)
                status = "WAITING"
                out_payload = {"waiting_approval_id": f"m4-appr-{uuid4().hex[:6]}"}

            rec = {
                "id": run_id,
                "agent_id": ag_id,
                "agent_code": ag_code,
                "agent_version": ag.get("version", 1),
                "status": status,
                "output_payload": out_payload,
                "total_tokens": 80,
                "total_cost": cost_val,
                "currency": cur,
                "error_code": "SUBAGENT_ERROR" if status == "FAILED" else None,
                "error_message": "Transient sub-agent error" if status == "FAILED" else None,
            }
            if idem:
                self.m4_runs_by_idem[idem] = rec
            self.m4_runs_by_id[run_id] = rec
            return httpx.Response(201, json={"code": "OK", "data": rec})

        if path.startswith("/api/v1/ai/runs/") and path.endswith("/cancel") and request.method == "POST":
            m4_id = path.split("/")[-2]
            self.m4_cancellations.append(m4_id)
            if m4_id in self.m4_runs_by_id:
                self.m4_runs_by_id[m4_id]["status"] = "CANCELLED"
            return httpx.Response(200, json={"code": "OK", "data": {"id": m4_id, "status": "CANCELLED"}})

        if path.startswith("/api/v1/ai/runs/") and request.method == "GET":
            m4_id = path.split("/")[-1]
            rec = self.m4_runs_by_id.get(m4_id)
            if not rec:
                return httpx.Response(404)
            return httpx.Response(200, json={"code": "OK", "data": rec})

        return httpx.Response(404)


@pytest_asyncio.fixture()
async def orch_env(rsa_keypair, tmp_path):
    priv_key, jwks = rsa_keypair
    db_file = tmp_path / "orch_test.db"
    engine: AsyncEngine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}", connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    reset_engine_for_tests(engine)

    upstreams = FakeUpstreams()
    auth = OrchIAMAuthenticator(
        iam_base_url="http://127.0.0.1:8090",
        issuer="https://iam.eaop.internal",
        app_code="eaop_iam",
        static_jwks=jwks,
        http_transport=httpx.MockTransport(upstreams.iam_handler),
    )
    set_authenticator_for_tests(auth)

    gw = ModelGatewayClient(
        base_url="http://127.0.0.1:8095",
        http_transport=httpx.MockTransport(upstreams.m3_handler),
        allow_mock_fallback=False,
    )
    set_model_gateway_client_for_tests(gw)

    ag = AgentEngineClient(
        base_url="http://127.0.0.1:8096",
        http_transport=httpx.MockTransport(upstreams.m4_handler),
        allow_mock_fallback=False,
    )
    set_agent_engine_client_for_tests(ag)

    coord = OrchCoordinator(redis_url="", key_prefix="eaop:ai:orch:")
    reset_orch_coordinator_for_tests(coord)

    tenant_a = uuid4()
    tenant_b = uuid4()
    admin_a = uuid4()
    approver_a = uuid4()
    operator_a = uuid4()
    hq_user = uuid4()
    admin_b = uuid4()

    tok_admin_a = make_jwt(priv_key, tenant_id=tenant_a, user_id=admin_a, roles=["TENANT_ADMIN"], tenant_code="sub_a")
    tok_approver_a = make_jwt(priv_key, tenant_id=tenant_a, user_id=approver_a, roles=["APPROVER"], tenant_code="sub_a")
    tok_operator_a = make_jwt(priv_key, tenant_id=tenant_a, user_id=operator_a, roles=["FINANCE_OPERATOR"], tenant_code="sub_a")
    tok_hq_a = make_jwt(priv_key, tenant_id=tenant_a, user_id=hq_user, roles=["GROUP_HQ_SUPERVISORY_VIEW"], tenant_code="sub_a")
    tok_admin_b = make_jwt(priv_key, tenant_id=tenant_b, user_id=admin_b, roles=["TENANT_ADMIN"], tenant_code="sub_b")

    upstreams.register_user(tok_admin_a, tenant_id=tenant_a, user_id=admin_a, roles=["TENANT_ADMIN"], permissions=["reconcilex:read", "audit:read", "erp:write"], email="admin_a@eaop.internal")
    upstreams.register_user(tok_approver_a, tenant_id=tenant_a, user_id=approver_a, roles=["APPROVER"], permissions=["reconcilex:read", "audit:read", "erp:write"], email="approver_a@eaop.internal")
    upstreams.register_user(tok_operator_a, tenant_id=tenant_a, user_id=operator_a, roles=["FINANCE_OPERATOR"], permissions=["reconcilex:read"], email="op_a@eaop.internal")
    upstreams.register_user(tok_hq_a, tenant_id=tenant_a, user_id=hq_user, roles=["GROUP_HQ_SUPERVISORY_VIEW"], is_hq_supervisory=True, email="hq@eaop.internal")
    upstreams.register_user(tok_admin_b, tenant_id=tenant_b, user_id=admin_b, roles=["TENANT_ADMIN"], permissions=["reconcilex:read"], email="admin_b@eaop.internal")

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield {
            "client": client,
            "upstreams": upstreams,
            "coordinator": coord,
            "engine": engine,
            "tenant_a": tenant_a,
            "tenant_b": tenant_b,
            "tokens": {
                "admin_a": tok_admin_a,
                "approver_a": tok_approver_a,
                "operator_a": tok_operator_a,
                "hq_a": tok_hq_a,
                "admin_b": tok_admin_b,
            },
        }

    await engine.dispose()
    reset_engine_for_tests(None)
    set_authenticator_for_tests(None)
    set_model_gateway_client_for_tests(None)
    set_agent_engine_client_for_tests(None)
    reset_orch_coordinator_for_tests(None)
