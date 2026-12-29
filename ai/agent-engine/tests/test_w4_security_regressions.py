"""QSR-W4 (T-05) Security & Reliability Regression Suite for Agent Engine (M4-01/02/04/05/07/08)."""

from __future__ import annotations

import socket
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.model_gateway import GatewayModelResult, ModelGatewayClient
from app.core.config import get_settings
from app.core.errors import AgentErrorCode, AgentEngineError, ConflictError, ForbiddenError, ValidationAgentError
from app.core.iam_auth import AgentIdentity, _derive_agent_permissions
from app.core.security import validate_tool_endpoint
from app.models.agent import AgentApproval, AgentRun, AgentTool
from app.runtime.coordinator import RunCoordinator
from app.services import registry_service, run_service
from app.tools.executor import ToolExecutor
from tests.conftest import RS256TestIssuer


@pytest.mark.asyncio
async def test_m4_01_multi_tool_batch_policy_gate_four_mixed_scenarios(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    """T-05 / M4-01: Verify ALL 4 multi-tool mixed blocking & per-tool approval scenarios."""
    tid = uuid4()
    admin_tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_mt", roles=["TENANT_ADMIN"], email="a@sub.test")
    rev_tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_mt", roles=["TENANT_ADMIN"], email="r@sub.test")
    h_admin = {"Authorization": f"Bearer {admin_tok}"}
    h_rev = {"Authorization": f"Bearer {rev_tok}"}

    # Register 4 tools: low_ok, disabled_tool, high_a, high_b
    for payload in [
        {
            "tool_name": "low_ok",
            "tool_type": "FUNCTION_CALLING",
            "description": "Low risk echo",
            "permissions": ["ai:agent:run"],
            "risk_level": "LOW",
            "execution_config": {"handler": "eaop_echo"},
            "enabled": True,
        },
        {
            "tool_name": "disabled_tool",
            "tool_type": "FUNCTION_CALLING",
            "description": "Disabled tool",
            "permissions": ["ai:agent:run"],
            "risk_level": "LOW",
            "execution_config": {"handler": "eaop_echo"},
            "enabled": False,
        },
        {
            "tool_name": "high_write_a",
            "tool_type": "FUNCTION_CALLING",
            "description": "High risk write A",
            "permissions": ["ai:agent:run"],
            "risk_level": "HIGH",
            "requires_approval": True,
            "execution_config": {"handler": "erp_writeback_action"},
            "enabled": True,
        },
        {
            "tool_name": "high_write_b",
            "tool_type": "FUNCTION_CALLING",
            "description": "High risk write B",
            "permissions": ["ai:agent:run"],
            "risk_level": "HIGH",
            "requires_approval": True,
            "execution_config": {"handler": "erp_writeback_action"},
            "enabled": True,
        },
    ]:
        assert (await client.post("/api/v1/ai/tools", headers=h_admin, json=payload)).status_code == 200

    # Agent allowlist includes low_ok, disabled_tool, high_write_a, high_write_b (NOT secret_unlisted)
    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=h_admin,
            json={
                "agent_code": "multi_tool_agent",
                "agent_name": "Multi Tool Agent",
                "tool_permissions": ["low_ok", "disabled_tool", "high_write_a", "high_write_b"],
            },
        )
    ).json()["data"]["agent_id"]

    # Scenario 1: [low_ok, unlisted_tool] -> ENTIRE batch rejected, ZERO tools executed!
    r1 = await client.post(
        "/api/v1/ai/runs",
        headers=h_admin,
        json={
            "agent_id": aid,
            "prompt": '[CALL_TOOL:low_ok:{"message":"ok"}] [CALL_TOOL:secret_unlisted:{"x":1}]',
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1["status"] == "FAILED"
    assert d1["error_code"] == "TOOL_PERMISSION_DENIED"
    tc1 = (await client.get(f"/api/v1/ai/runs/{d1['run_id']}/tool-calls", headers=h_admin)).json()["data"]
    assert not any(c["status"] == "SUCCEEDED" for c in tc1)

    # Scenario 2: [low_ok, disabled_tool] -> ENTIRE batch rejected, ZERO tools executed!
    r2 = await client.post(
        "/api/v1/ai/runs",
        headers=h_admin,
        json={
            "agent_id": aid,
            "prompt": '[CALL_TOOL:low_ok:{"message":"ok"}] [CALL_TOOL:disabled_tool:{"message":"no"}]',
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()["data"]
    assert d2["status"] == "FAILED"
    assert d2["error_code"] == "TOOL_PERMISSION_DENIED"
    tc2 = (await client.get(f"/api/v1/ai/runs/{d2['run_id']}/tool-calls", headers=h_admin)).json()["data"]
    assert not any(c["status"] == "SUCCEEDED" for c in tc2)

    # Scenario 3: [low_ok, high_write_a] -> pauses WAITING before executing ANY tool; resumes after approval!
    r3 = await client.post(
        "/api/v1/ai/runs",
        headers=h_admin,
        json={
            "agent_id": aid,
            "prompt": '[CALL_TOOL:low_ok:{"message":"first"}] [CALL_TOOL:high_write_a:{"order_no":"A1","amount":"10"}]',
        },
    )
    assert r3.status_code == 200
    d3 = r3.json()["data"]
    assert d3["status"] == "WAITING"
    tc3_before = (await client.get(f"/api/v1/ai/runs/{d3['run_id']}/tool-calls", headers=h_admin)).json()["data"]
    assert len(tc3_before) == 0  # Neither low_ok nor high_write_a executed yet!
    ap3_id = d3["output_payload"]["waiting_approval_id"]
    rev3 = await client.post(
        f"/api/v1/ai/approvals/{ap3_id}/review",
        headers=h_rev,
        json={"decision": "APPROVED", "comment": "Approved mixed batch", "auto_resume": True},
    )
    assert rev3.status_code == 200
    assert rev3.json()["data"]["run"]["status"] == "SUCCEEDED"
    tc3_after = (await client.get(f"/api/v1/ai/runs/{d3['run_id']}/tool-calls", headers=h_admin)).json()["data"]
    assert [c["tool_name"] for c in tc3_after] == ["low_ok", "high_write_a"]
    assert all(c["status"] == "SUCCEEDED" for c in tc3_after)
    assert tc3_after[1]["approval_id"] == ap3_id

    # Scenario 4: [high_write_a, high_write_b] -> creates TWO distinct approvals; both must be approved to resume!
    r4 = await client.post(
        "/api/v1/ai/runs",
        headers=h_admin,
        json={
            "agent_id": aid,
            "prompt": '[CALL_TOOL:high_write_a:{"order_no":"B1","amount":"20"}] [CALL_TOOL:high_write_b:{"order_no":"B2","amount":"30"}]',
        },
    )
    assert r4.status_code == 200
    d4 = r4.json()["data"]
    assert d4["status"] == "WAITING"
    ap_ids = d4["output_payload"]["waiting_approval_ids"]
    assert len(ap_ids) == 2

    # Approving only the 1st keeps the run in WAITING!
    rev4_1 = await client.post(
        f"/api/v1/ai/approvals/{ap_ids[0]}/review",
        headers=h_rev,
        json={"decision": "APPROVED", "comment": "Approve first", "auto_resume": True},
    )
    assert rev4_1.status_code == 200
    assert rev4_1.json()["data"]["run"]["status"] == "WAITING"

    # Approving the 2nd completes both and succeeds!
    rev4_2 = await client.post(
        f"/api/v1/ai/approvals/{ap_ids[1]}/review",
        headers=h_rev,
        json={"decision": "APPROVED", "comment": "Approve second", "auto_resume": True},
    )
    assert rev4_2.status_code == 200
    assert rev4_2.json()["data"]["run"]["status"] == "SUCCEEDED"
    tc4 = (await client.get(f"/api/v1/ai/runs/{d4['run_id']}/tool-calls", headers=h_admin)).json()["data"]
    assert len(tc4) == 2
    assert {c["approval_id"] for c in tc4} == set(ap_ids)


@pytest.mark.asyncio
async def test_m4_01_executor_defense_in_depth_rejects_unapproved_or_tampered(db_session: AsyncSession) -> None:
    """M4-01: execute_authorized_tool independently enforces enabled, allowlist, IAM perms, and approval hash."""
    tid, uid, rev_uid, aid, rid = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    ident = AgentIdentity(
        tenant_id=tid,
        tenant_code="sub_did",
        tenant_type="SUBSIDIARY",
        user_id=uid,
        email="u@sub.test",
        display_name="U",
        application_id="eaop_console",
        roles=("TENANT_ADMIN",),
        permissions=frozenset({"ai:agent:run"}),
        is_hq_supervisory=False,
        trace_id="tr-did",
    )
    tool = AgentTool(
        tenant_id=tid,
        tool_name="high_erp",
        tool_type="FUNCTION_CALLING",
        description="High risk",
        permissions=["ai:agent:run"],
        risk_level="HIGH",
        requires_approval=True,
        execution_config={"handler": "erp_writeback_action"},
        enabled=True,
        created_by=uid,
    )
    db_session.add(tool)
    await db_session.commit()

    executor = ToolExecutor()
    # 1. Missing approval_id -> ForbiddenError
    with pytest.raises(ForbiddenError):
        await executor.execute_authorized_tool(
            db_session,
            tool=tool,
            identity=ident,
            args={"order_no": "X1", "amount": "100"},
            run_id=rid,
            agent_id=aid,
            step_number=1,
            approval_id=None,
            agent_tool_allowlist=["high_erp"],
        )

    # 2. Not in agent allowlist -> ForbiddenError
    with pytest.raises(ForbiddenError):
        await executor.execute_authorized_tool(
            db_session,
            tool=tool,
            identity=ident,
            args={"order_no": "X1", "amount": "100"},
            run_id=rid,
            agent_id=aid,
            step_number=1,
            approval_id=None,
            agent_tool_allowlist=["other_tool"],
        )

    # 3. Approved for amount=100, but caller tampers args to amount=999999 -> ForbiddenError!
    from app.core.security import canonical_tool_args_sha256

    ap = AgentApproval(
        tenant_id=tid,
        run_id=rid,
        agent_id=aid,
        tool_name="high_erp",
        risk_level="HIGH",
        proposed_action={
            "tool_name": "high_erp",
            "tool_call_id": "call_1",
            "args_sha256": canonical_tool_args_sha256({"order_no": "X1", "amount": "100"}),
        },
        status="APPROVED",
        requested_by=uid,
        reviewed_by=rev_uid,
    )
    db_session.add(ap)
    await db_session.commit()

    with pytest.raises(ForbiddenError):
        await executor.execute_authorized_tool(
            db_session,
            tool=tool,
            identity=ident,
            args={"order_no": "X1", "amount": "999999"},
            run_id=rid,
            agent_id=aid,
            step_number=1,
            approval_id=ap.id,
            tool_call_id="call_1",
            agent_tool_allowlist=["high_erp"],
        )


@pytest.mark.asyncio
async def test_m4_02_ssrf_dns_redirect_and_jwt_forwarding_allowlist(db_session: AsyncSession, monkeypatch) -> None:
    """T-05 / M4-02: DNS rebinding blocked, 302 redirect blocked, RS256 JWT only forwarded to allowlisted hosts."""
    # 1. DNS resolution to private/loopback/IPv4-mapped IPv6 blocked
    with pytest.raises(ValidationAgentError) as e1:
        validate_tool_endpoint(
            "https://rebind.evil.test/api",
            resolver=lambda _h, p, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", p))],
        )
    assert e1.value.code == AgentErrorCode.SSRF_BLOCKED

    with pytest.raises(ValidationAgentError) as e2:
        validate_tool_endpoint(
            "https://rebind6.evil.test/api",
            resolver=lambda _h, p, **_kw: [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::ffff:169.254.169.254", p, 0, 0))],
        )
    assert e2.value.code == AgentErrorCode.SSRF_BLOCKED

    # 2. HTTP 302 redirect blocked & JWT forwarding strictly gated by ALLOWED_INTERNAL_TOOL_HOSTS
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _h, p, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))],
    )
    captured_auth: dict[str, str | None] = {}

    def _handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/redirect":
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
        captured_auth[req.url.host] = req.headers.get("Authorization")
        return httpx.Response(200, json={"ok": True})

    tid, uid = uuid4(), uuid4()
    ident = AgentIdentity(
        tenant_id=tid,
        tenant_code="sub_jwt",
        tenant_type="SUBSIDIARY",
        user_id=uid,
        email="u@sub.test",
        display_name="U",
        application_id="eaop_console",
        roles=("TENANT_ADMIN",),
        permissions=frozenset({"ai:agent:run"}),
        is_hq_supervisory=False,
        trace_id="tr-jwt",
        raw_bearer_token="eyJ.secret.rs256.jwt",
    )
    executor = ToolExecutor(http_transport=httpx.MockTransport(_handler))

    # Non-allowlisted external host -> NO Authorization header forwarded!
    ext_tool = AgentTool(
        tenant_id=tid,
        tool_name="ext_rest",
        tool_type="INTERNAL_REST",
        description="External REST",
        permissions=["ai:agent:run"],
        risk_level="LOW",
        execution_config={"endpoint": "https://partner.public.test/data", "method": "POST"},
        enabled=True,
        created_by=uid,
    )
    redir_tool = AgentTool(
        tenant_id=tid,
        tool_name="redir_rest",
        tool_type="INTERNAL_REST",
        description="Redirecting REST",
        permissions=["ai:agent:run"],
        risk_level="LOW",
        execution_config={"endpoint": "https://partner.public.test/redirect", "method": "POST"},
        enabled=True,
        created_by=uid,
    )
    db_session.add_all([ext_tool, redir_tool])
    await db_session.commit()

    r_ext = await executor.execute_authorized_tool(
        db_session, tool=ext_tool, identity=ident, args={"k": "v"}, run_id=uuid4(), agent_id=uuid4(), step_number=1
    )
    assert r_ext.status == "SUCCEEDED"
    assert captured_auth["partner.public.test"] is None  # JWT NOT leaked!

    # 302 redirect -> FAILED with SSRF message
    r_redir = await executor.execute_authorized_tool(
        db_session, tool=redir_tool, identity=ident, args={"k": "v"}, run_id=uuid4(), agent_id=uuid4(), step_number=1
    )
    assert r_redir.status == "FAILED"
    assert "redirect" in (r_redir.error_message or "").lower()

    # Allowlisted internal host -> Authorization Bearer IS forwarded!
    monkeypatch.setenv("ALLOWED_INTERNAL_TOOL_HOSTS", "reconcilex.eaop.internal")
    get_settings.cache_clear()
    try:
        int_tool = AgentTool(
            tenant_id=tid,
            tool_name="int_rest",
            tool_type="INTERNAL_REST",
            description="Internal REST",
            permissions=["ai:agent:run"],
            risk_level="LOW",
            execution_config={"endpoint": "http://reconcilex.eaop.internal:8000/api", "method": "POST"},
            enabled=True,
            created_by=uid,
        )
        db_session.add(int_tool)
        await db_session.commit()
        r_int = await executor.execute_authorized_tool(
            db_session, tool=int_tool, identity=ident, args={"k": "v"}, run_id=uuid4(), agent_id=uuid4(), step_number=1
        )
        assert r_int.status == "SUCCEEDED"
        assert captured_auth["reconcilex.eaop.internal"] == "Bearer eyJ.secret.rs256.jwt"
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_m4_04_hitl_manual_resume_blocked_cross_tenant_and_no_privilege_escalation(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    """T-05 / M4-04: Block manual /resume while PENDING; block cross-tenant review; prevent reviewer privilege escalation."""
    tid_a = uuid4()
    tid_b = uuid4()
    admin_a_tok, _ = rs256_issuer.mint_token(tenant_id=tid_a, tenant_code="sub_a", roles=["TENANT_ADMIN"], email="adm@a.test")
    # Low-privilege initiator has ai:agent:run (via FINANCE_OPERATOR) but NOT admin-only `erp:super_write`
    low_a_tok, _ = rs256_issuer.mint_token(
        tenant_id=tid_a, tenant_code="sub_a", roles=["FINANCE_OPERATOR"], permissions=[], email="op@a.test"
    )
    admin_b_tok, _ = rs256_issuer.mint_token(tenant_id=tid_b, tenant_code="sub_b", roles=["TENANT_ADMIN"], email="adm@b.test")

    h_admin_a = {"Authorization": f"Bearer {admin_a_tok}"}
    h_low_a = {"Authorization": f"Bearer {low_a_tok}"}
    h_admin_b = {"Authorization": f"Bearer {admin_b_tok}"}

    # Register high-risk tool requiring ai:agent:run (accessible to FINANCE_OPERATOR)
    assert (
        await client.post(
            "/api/v1/ai/tools",
            headers=h_admin_a,
            json={
                "tool_name": "high_op_tool",
                "tool_type": "FUNCTION_CALLING",
                "description": "High op",
                "permissions": ["ai:agent:run"],
                "risk_level": "HIGH",
                "requires_approval": True,
                "execution_config": {"handler": "erp_writeback_action"},
            },
        )
    ).status_code == 200
    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=h_admin_a,
            json={
                "agent_code": "hitl_guard_agent",
                "agent_name": "HITL Guard Agent",
                "tool_permissions": ["high_op_tool"],
            },
        )
    ).json()["data"]["agent_id"]

    # Low-priv user triggers high-risk tool -> WAITING
    run_res = await client.post(
        "/api/v1/ai/runs",
        headers=h_low_a,
        json={"agent_id": aid, "prompt": '[CALL_TOOL:high_op_tool:{"order_no":"E1","amount":"50"}]'},
    )
    assert run_res.status_code == 200
    run_data = run_res.json()["data"]
    assert run_data["status"] == "WAITING"
    ap_id = run_data["output_payload"]["waiting_approval_id"]

    # 1. Manual /resume without approval while PENDING approval exists -> 409 CONFLICT!
    man_resume = await client.post(f"/api/v1/ai/runs/{run_data['run_id']}/resume", headers=h_low_a, json={})
    assert man_resume.status_code == 409

    # 2. Cross-tenant admin attempting to approve Tenant A's approval -> 404 NOT_FOUND!
    xt_review = await client.post(
        f"/api/v1/ai/approvals/{ap_id}/review",
        headers=h_admin_b,
        json={"decision": "APPROVED", "comment": "Cross tenant attempt"},
    )
    assert xt_review.status_code == 404

    # 3. Now escalate tool's required permission to `ai:agent:manage` (which TENANT_ADMIN has, but FINANCE_OPERATOR does NOT!)
    # When TENANT_ADMIN approves with auto_resume=True, resumed run MUST NOT inherit TENANT_ADMIN's `ai:agent:manage`!
    assert (
        await client.post(
            "/api/v1/ai/tools",
            headers=h_admin_a,
            json={
                "tool_name": "high_op_tool",
                "tool_type": "FUNCTION_CALLING",
                "description": "High op now admin-only",
                "permissions": ["ai:agent:manage"],
                "risk_level": "HIGH",
                "requires_approval": True,
                "execution_config": {"handler": "erp_writeback_action"},
            },
        )
    ).status_code == 200

    approved = await client.post(
        f"/api/v1/ai/approvals/{ap_id}/review",
        headers=h_admin_a,
        json={"decision": "APPROVED", "comment": "Admin approving low-priv run", "auto_resume": True},
    )
    assert approved.status_code == 200
    # Because auto_resume uses initiator's permission intersection (lacking ai:agent:manage), execution MUST FAIL!
    resumed_run = approved.json()["data"]["run"]
    assert resumed_run["status"] == "FAILED"
    assert resumed_run["error_code"] == "TOOL_PERMISSION_DENIED"


@pytest.mark.asyncio
async def test_m4_05_coordinator_fail_closed_on_redis_error() -> None:
    """M4-05: When REDIS_URL is configured and fail_closed=True, Redis outage MUST return 503 (zero split-brain fallback)."""
    from redis.exceptions import ConnectionError as RedisConnError

    class _DeadRedis:
        async def set(self, *_a, **_kw):
            raise RedisConnError("Redis down")

        async def aclose(self) -> None:
            pass

    coord = RunCoordinator(
        redis_url="redis://127.0.0.1:6399/2",
        key_prefix="eaop:ai:agent:",
        fail_closed_on_redis_error=True,
    )
    coord._get_redis = lambda: _DeadRedis()  # type: ignore[method-assign]

    with pytest.raises(AgentEngineError) as exc_info:
        await coord.acquire_run_lease(
            tenant_id=uuid4(),
            agent_id=uuid4(),
            run_id=uuid4(),
            worker_id="w-fc",
        )
    assert exc_info.value.status_code == 503
    assert exc_info.value.code == AgentErrorCode.UPSTREAM_UNAVAILABLE


def test_m4_07_unknown_role_gets_zero_implicit_run_permission() -> None:
    """M4-07: Unknown/unrecognized roles must NOT receive implicit `ai:agent:run` permission."""
    perms = _derive_agent_permissions(("EXTERNAL_GUEST", "CUSTOM_VIEWER"), frozenset(), is_hq_supervisory=False)
    assert "ai:agent:run" not in perms
    assert "ai:model:invoke" not in perms
    assert len(perms) == 0


@pytest.mark.asyncio
async def test_m4_08_multi_step_cross_currency_costs_never_mixed(db_session: AsyncSession) -> None:
    """M4-08: Multi-step runs across USD and CNY models record separate per-currency totals."""
    from app.core.db import get_session_factory

    session_factory = get_session_factory()
    tid, uid = uuid4(), uuid4()
    ident = AgentIdentity(
        tenant_id=tid,
        tenant_code="sub_fx",
        tenant_type="SUBSIDIARY",
        user_id=uid,
        email="fx@sub.test",
        display_name="FX",
        application_id="eaop_console",
        roles=("TENANT_ADMIN",),
        permissions=frozenset({"ai:agent:run", "ai:agent:manage", "ai:tool:manage"}),
        is_hq_supervisory=False,
        trace_id="tr-fx",
    )
    await registry_service.register_or_update_tool(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        tool_name="fx_echo",
        tool_type="FUNCTION_CALLING",
        description="Echo",
        input_schema={"type": "object", "properties": {"message": {"type": "string"}}},
        output_schema={},
        version="1.0.0",
        permissions=["ai:agent:run"],
        risk_level="LOW",
        requires_approval=False,
        timeout_seconds=10,
        retry_policy={},
        execution_config={"handler": "eaop_echo"},
    )
    from app.models.agent import AgentDefinition

    agent = AgentDefinition(
        tenant_id=tid,
        agent_code="fx_agent",
        agent_name="FX Agent",
        description="Multi-currency test",
        model_policy={"model_name": "mock-fx"},
        tool_permissions=["fx_echo"],
        system_prompt="You are FX agent",
        configuration={"max_steps": 5},
        status="ACTIVE",
        created_by=uid,
    )
    db_session.add(agent)
    await db_session.commit()
    await db_session.refresh(agent)

    step_calls = {"n": 0}

    class _CrossCurrencyGateway(ModelGatewayClient):
        async def chat_completion(self, **_kwargs) -> GatewayModelResult:
            step_calls["n"] += 1
            if step_calls["n"] == 1:
                return GatewayModelResult(
                    request_id="req-usd",
                    model_name="gpt-4o",
                    provider_type="openai",
                    content="",
                    finish_reason="tool_calls",
                    tool_calls=[
                        {"id": "c1", "type": "function", "function": {"name": "fx_echo", "arguments": '{"message":"hi"}'}}
                    ],
                    input_tokens=100,
                    output_tokens=20,
                    total_tokens=120,
                    total_cost=Decimal("0.015000"),
                    currency="USD",
                )
            return GatewayModelResult(
                request_id="req-cny",
                model_name="qwen-max",
                provider_type="qwen",
                content="Done in CNY",
                finish_reason="stop",
                tool_calls=[],
                input_tokens=150,
                output_tokens=30,
                total_tokens=180,
                total_cost=Decimal("0.120000"),
                currency="CNY",
            )

    run, _ = await run_service.create_run(
        db_session,
        identity=ident,
        agent_id=agent.id,
        prompt="Run cross currency",
        session_factory=session_factory,
        model_client=_CrossCurrencyGateway(allow_mock_fallback=False),
    )
    assert run.status == "SUCCEEDED"
    cbc = (run.output_payload or {}).get("costs_by_currency") or {}
    assert cbc == {"USD": "0.015000", "CNY": "0.120000"}

    summary = await run_service.get_agent_observability_summary(db_session, tenant_id=tid)
    assert summary["costs_by_currency"] == {"CNY": "0.120000", "USD": "0.015000"}
