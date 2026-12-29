"""Categories 9, 10 & 18: Tool Calling (Function/REST/MCP), IAM permission intersection, SSRF & HITL SoD approvals."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAgentError
from app.core.iam_auth import AgentIdentity
from app.core.security import validate_tool_endpoint
from app.services import registry_service
from app.tools.executor import ToolExecutor
from tests.conftest import RS256TestIssuer


@pytest.mark.asyncio
async def test_tool_permission_intersection_denies_low_privilege_user(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    tid = uuid4()
    admin_tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_t", roles=["TENANT_ADMIN"])
    biz_tok, _ = rs256_issuer.mint_token(
        tenant_id=tid, tenant_code="sub_t", roles=["FINANCE_OPERATOR"], permissions=[]
    )
    h_admin = {"Authorization": f"Bearer {admin_tok}"}
    h_biz = {"Authorization": f"Bearer {biz_tok}"}

    # Register tool requiring explicit `reconcilex:erp:write` permission
    assert (
        await client.post(
            "/api/v1/ai/tools",
            headers=h_admin,
            json={
                "tool_name": "restricted_finance_tool",
                "tool_type": "FUNCTION_CALLING",
                "description": "Restricted tool",
                "permissions": ["reconcilex:erp:write"],
                "risk_level": "MEDIUM",
                "execution_config": {"handler": "eaop_echo"},
            },
        )
    ).status_code == 200

    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=h_admin,
            json={
                "agent_code": "finance_agent",
                "agent_name": "Finance Agent",
                "tool_permissions": ["restricted_finance_tool"],
            },
        )
    ).json()["data"]["agent_id"]

    # Business user WITHOUT `reconcilex:erp:write` runs agent -> tool MUST be denied (NO privilege escalation!)
    r = await client.post(
        "/api/v1/ai/runs",
        headers=h_biz,
        json={
            "agent_id": aid,
            "prompt": 'Invoke [CALL_TOOL:restricted_finance_tool:{"message":"escalate"}]',
        },
    )
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["status"] == "FAILED"
    assert data["error_code"] == "TOOL_PERMISSION_DENIED"

    tool_calls = (await client.get(f"/api/v1/ai/runs/{data['run_id']}/tool-calls", headers=h_admin)).json()["data"]
    assert len(tool_calls) == 1
    assert tool_calls[0]["status"] == "DENIED_PERMISSION"


@pytest.mark.asyncio
async def test_hitl_high_risk_approval_sod_and_resume(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    tid = uuid4()
    initiator_tok, init_uid = rs256_issuer.mint_token(
        tenant_id=tid, tenant_code="sub_hitl", roles=["TENANT_ADMIN"], email="init@sub.internal"
    )
    reviewer_tok, rev_uid = rs256_issuer.mint_token(
        tenant_id=tid, tenant_code="sub_hitl", roles=["TENANT_ADMIN"], email="reviewer@sub.internal"
    )
    assert init_uid != rev_uid
    h_init = {"Authorization": f"Bearer {initiator_tok}"}
    h_rev = {"Authorization": f"Bearer {reviewer_tok}"}

    # Register HIGH risk ERP writeback tool (requires_approval forced True)
    assert (
        await client.post(
            "/api/v1/ai/tools",
            headers=h_init,
            json={
                "tool_name": "erp_writeback_action",
                "tool_type": "FUNCTION_CALLING",
                "description": "Write adjustment voucher to ERP",
                "input_schema": {
                    "type": "object",
                    "required": ["order_no", "amount"],
                    "properties": {"order_no": {"type": "string"}, "amount": {"type": "string"}},
                },
                "permissions": ["ai:agent:run"],
                "risk_level": "HIGH",
                "requires_approval": True,
            },
        )
    ).status_code == 200

    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=h_init,
            json={
                "agent_code": "erp_ops_agent",
                "agent_name": "ERP Ops Agent",
                "tool_permissions": ["erp_writeback_action"],
            },
        )
    ).json()["data"]["agent_id"]

    # 1. Trigger high-risk tool -> run pauses cleanly in WAITING state with PENDING approval
    run_resp = await client.post(
        "/api/v1/ai/runs",
        headers=h_init,
        json={
            "agent_id": aid,
            "prompt": 'Push adjustment [CALL_TOOL:erp_writeback_action:{"order_no":"ORD-9001","amount":"68000.00"}]',
        },
    )
    assert run_resp.status_code == 200
    run_data = run_resp.json()["data"]
    assert run_data["status"] == "WAITING"
    approval_id = run_data["output_payload"]["waiting_approval_id"]
    assert approval_id is not None

    # 2. SoD Enforcement: initiator attempting to approve their OWN action MUST receive 409 SOD_VIOLATION!
    self_approve = await client.post(
        f"/api/v1/ai/approvals/{approval_id}/review",
        headers=h_init,
        json={"decision": "APPROVED", "comment": "Self approving"},
    )
    assert self_approve.status_code == 409
    assert self_approve.json()["code"] == "SOD_VIOLATION"

    # 3. Different authorized reviewer approves -> run resumes from PG checkpoint and finishes SUCCEEDED!
    approved = await client.post(
        f"/api/v1/ai/approvals/{approval_id}/review",
        headers=h_rev,
        json={"decision": "APPROVED", "comment": "Verified voucher against ERP ledger", "auto_resume": True},
    )
    assert approved.status_code == 200
    res_data = approved.json()["data"]
    assert res_data["approval"]["status"] == "APPROVED"
    assert res_data["run"]["status"] == "SUCCEEDED"
    assert "ORD-9001" in res_data["run"]["output_payload"]["answer"]

    # Verify tool call audit carries the approved approval_id
    tcalls = (await client.get(f"/api/v1/ai/runs/{run_data['run_id']}/tool-calls", headers=h_rev)).json()["data"]
    assert len(tcalls) == 1
    assert tcalls[0]["status"] == "SUCCEEDED"
    assert tcalls[0]["approval_id"] == approval_id

    # 4. Also verify REJECTED path transitions waiting run to FAILED cleanly
    run2 = (
        await client.post(
            "/api/v1/ai/runs",
            headers=h_init,
            json={
                "agent_id": aid,
                "prompt": 'Push bad adjustment [CALL_TOOL:erp_writeback_action:{"order_no":"ORD-9002","amount":"99999.00"}]',
            },
        )
    ).json()["data"]
    ap2 = run2["output_payload"]["waiting_approval_id"]
    rej = await client.post(
        f"/api/v1/ai/approvals/{ap2}/review",
        headers=h_rev,
        json={"decision": "REJECTED", "comment": "Amount mismatch"},
    )
    assert rej.status_code == 200
    assert rej.json()["data"]["run"]["status"] == "FAILED"


@pytest.mark.asyncio
async def test_internal_rest_mcp_adapters_and_ssrf_guard(db_session: AsyncSession, monkeypatch) -> None:
    import socket

    # SSRF guard blocks metadata & private IPs
    with pytest.raises(ValidationAgentError):
        validate_tool_endpoint("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValidationAgentError):
        validate_tool_endpoint("http://127.0.0.1:5433/db")

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _h, p, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))],
    )

    tid = uuid4()
    uid = uuid4()
    ident = AgentIdentity(
        tenant_id=tid,
        tenant_code="sub_ext",
        tenant_type="SUBSIDIARY",
        user_id=uid,
        email="ops@sub.internal",
        display_name="Ops",
        application_id="eaop_console",
        roles=("TENANT_ADMIN",),
        permissions=frozenset({"ai:agent:run"}),
        is_hq_supervisory=False,
        trace_id="agtr-ext",
        raw_bearer_token="rs256-test-tok",
    )

    def _mock_ext(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/erp/orders":
            return httpx.Response(200, json={"order_status": "PAID", "secret_token": "Bearer should-be-redacted-1234567890"})
        if request.url.path == "/mcp":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": "agtr-ext", "result": {"rows": 3}})
        return httpx.Response(404)

    rest_tool = await registry_service.register_or_update_tool(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        tool_name="erp_rest_lookup",
        tool_type="INTERNAL_REST",
        description="REST lookup",
        input_schema={"type": "object", "required": ["order_id"], "properties": {"order_id": {"type": "string"}}},
        output_schema={},
        version="1.0.0",
        permissions=["ai:agent:run"],
        risk_level="LOW",
        requires_approval=False,
        timeout_seconds=10,
        retry_policy={"max_retries": 0},
        execution_config={"endpoint": "https://erp.example.com/erp/orders", "method": "POST"},
    )
    mcp_tool = await registry_service.register_or_update_tool(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        tool_name="mcp_inventory_check",
        tool_type="MCP",
        description="MCP inventory tool",
        input_schema={"type": "object", "properties": {"sku": {"type": "string"}}},
        output_schema={},
        version="1.0.0",
        permissions=["ai:agent:run"],
        risk_level="LOW",
        requires_approval=False,
        timeout_seconds=10,
        retry_policy={"max_retries": 0},
        execution_config={"endpoint": "https://mcp.example.com/mcp", "mcp_tool_name": "check_sku"},
    )

    executor = ToolExecutor(http_transport=httpx.MockTransport(_mock_ext))
    r_rest = await executor.execute_authorized_tool(
        db_session, tool=rest_tool, identity=ident, args={"order_id": "O-1"}, run_id=uuid4(), agent_id=uuid4(), step_number=1
    )
    assert r_rest.status == "SUCCEEDED"
    assert r_rest.output["order_status"] == "PAID"
    assert r_rest.output["secret_token"] == "[REDACTED]"  # Sensitive key automatically redacted!

    r_mcp = await executor.execute_authorized_tool(
        db_session, tool=mcp_tool, identity=ident, args={"sku": "SKU-9"}, run_id=uuid4(), agent_id=uuid4(), step_number=2
    )
    assert r_mcp.status == "SUCCEEDED"
    assert r_mcp.output["rows"] == 3
