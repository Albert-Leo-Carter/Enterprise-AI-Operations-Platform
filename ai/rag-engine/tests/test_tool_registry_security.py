"""Unit & security tests for Tool Registry: OpenAPI/MCP contracts, IAM secondary authz (403), SSRF & Fail-Closed RL."""

from __future__ import annotations

import httpx
import pytest

from app.services.tool_registry_service import (
    set_rate_limiter_for_tests,
    set_tool_http_transport_for_tests,
)
from eaop_tool_registry import ToolRateLimiter


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:8090/api/v1/auth/me",
        "http://localhost:5433/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://[::ffff:127.0.0.1]:8095/metrics",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://internal.local/secret",
    ],
)
async def test_tool_registry_ssrf_blocks_forbidden_endpoints(m6_env, bad_url):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]

    resp = await client.post(
        "/api/v1/ai/tool-registry/tools",
        headers=_auth(t_admin),
        json={
            "tool_code": "ssrf-probe",
            "name": "SSRF Probe",
            "protocol": "REST",
            "endpoint_url": bad_url,
        },
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "EAOP_M6_SSRF_BLOCKED"


@pytest.mark.asyncio
async def test_tool_registry_iam_secondary_authz_403_and_grants(m6_env):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]
    t_user1 = m6_env["tokens"]["a_user1"]  # org-fin, BUSINESS_OPERATOR
    t_user2 = m6_env["tokens"]["a_user2"]  # org-hr, BUSINESS_OPERATOR
    t_hq = m6_env["tokens"]["a_hq_sup"]    # HQ supervisory read-only

    # 1. Invalid OpenAPI contract rejected with 422
    bad_openapi = await client.post(
        "/api/v1/ai/tool-registry/tools",
        headers=_auth(t_admin),
        json={
            "tool_code": "bad-openapi",
            "name": "Bad OpenAPI",
            "protocol": "OPENAPI",
            "endpoint_url": "mock://erp-ledger",
            "contract_schema": {"invalid": True},
        },
    )
    assert bad_openapi.status_code == 422

    # 2. Register restricted MCP tool requiring explicit permission & org grant
    reg = await client.post(
        "/api/v1/ai/tool-registry/tools",
        headers=_auth(t_admin),
        json={
            "tool_code": "erp.ledger.query",
            "name": "ERP Ledger Query MCP",
            "protocol": "MCP",
            "endpoint_url": "mock://erp-mcp",
            "contract_schema": {"method": "tools/call", "tool_name": "erp_ledger_query"},
            "required_permissions": ["ai:tool:invoke"],
            "allowed_roles": ["FINANCE_APPROVER"],
            "rate_limit_rpm": 2,
        },
    )
    assert reg.status_code == 200
    tool_id = reg.json()["data"]["id"]

    # 3. Unauthorized operator (not FINANCE_APPROVER and no grant) -> 403 Forbidden!
    denied = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/invoke",
        headers=_auth(t_user1),
        json={"arguments": {"voucher_no": "V-1001", "password": "secret-value"}},
    )
    assert denied.status_code == 403

    # 4. HQ supervisory read-only session -> 403 Forbidden!
    hq_denied = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/invoke",
        headers=_auth(t_hq),
        json={"arguments": {"voucher_no": "V-1001"}},
    )
    assert hq_denied.status_code == 403

    # 5. Tenant Admin grants ORG `org-fin` access with max_rpm_override=2
    grant = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/grants",
        headers=_auth(t_admin),
        json={"grantee_type": "ORG", "grantee_id": "org-fin", "max_rpm_override": 2},
    )
    assert grant.status_code == 200

    # 6. User1 (org-fin) now succeeds twice, then hits 429 rate limit on 3rd call!
    ok1 = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/invoke",
        headers=_auth(t_user1),
        json={"arguments": {"voucher_no": "V-1001"}},
    )
    assert ok1.status_code == 200
    assert ok1.json()["data"]["status"] == "SUCCESS"

    ok2 = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/invoke",
        headers=_auth(t_user1),
        json={"arguments": {"voucher_no": "V-1002"}},
    )
    assert ok2.status_code == 200

    rl3 = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/invoke",
        headers=_auth(t_user1),
        json={"arguments": {"voucher_no": "V-1003"}},
    )
    assert rl3.status_code == 429
    assert rl3.json()["code"] == "EAOP_M6_RATE_LIMITED"

    # 7. User2 (org-hr) still gets 403!
    u2_denied = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/invoke",
        headers=_auth(t_user2),
        json={"arguments": {"voucher_no": "V-1001"}},
    )
    assert u2_denied.status_code == 403

    # 8. Verify Append-Only audit trail captured FORBIDDEN_403, SUCCESS, RATE_LIMITED & redacted password
    audits = (await client.get("/api/v1/ai/tool-registry/audits", headers=_auth(t_admin))).json()["data"]
    statuses = {a["status"] for a in audits}
    assert {"FORBIDDEN_403", "SUCCESS", "RATE_LIMITED"}.issubset(statuses)
    for a in audits:
        if "password" in a["request_summary_redacted"]:
            assert a["request_summary_redacted"]["password"] == "[REDACTED]"


@pytest.mark.asyncio
async def test_tool_invoke_redis_fail_closed_and_tenant_spoofing_403(m6_env, monkeypatch):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]
    other_tid = str(m6_env["tenant_ids"]["tenant_b"])

    # X-Tenant-Id spoofing is rejected with 403
    spoof = await client.get(
        "/api/v1/ai/tool-registry/tools",
        headers={**_auth(t_admin), "X-Tenant-Id": other_tid},
    )
    assert spoof.status_code == 403

    # Register tool and test Redis Fail-Closed rate limiter (503)
    reg = await client.post(
        "/api/v1/ai/tool-registry/tools",
        headers=_auth(t_admin),
        json={
            "tool_code": "mcp.health.ping",
            "name": "MCP Ping",
            "protocol": "MCP",
            "endpoint_url": "mock://ping",
            "contract_schema": {"method": "tools/call", "tool_name": "ping"},
        },
    )
    tool_id = reg.json()["data"]["id"]

    class _BrokenRedis:
        async def eval(self, *args, **kwargs):
            raise ConnectionError("redis down")

    set_rate_limiter_for_tests(
        ToolRateLimiter(redis_client_getter=lambda: _BrokenRedis(), fail_closed=True, allow_in_memory=False)
    )
    res = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/invoke",
        headers=_auth(t_admin),
        json={"arguments": {}},
    )
    assert res.status_code == 503
    assert res.json()["code"] == "EAOP_M6_REDIS_UNAVAILABLE"


@pytest.mark.asyncio
async def test_tool_mcp_http_invocation_allowlisted_host(m6_env, monkeypatch):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]
    monkeypatch.setenv("SSRF_ALLOWED_HOSTS", "mcp.partner.example")
    monkeypatch.setenv("SSRF_RESOLVE_DNS", "false")
    from app.core.config import clear_settings_cache
    clear_settings_cache()

    captured: dict[str, object] = {}

    def _mcp_handler(request: httpx.Request) -> httpx.Response:
        import json
        captured["body"] = json.loads(request.read())
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": "1", "result": {"ok": True}})

    set_tool_http_transport_for_tests(httpx.MockTransport(_mcp_handler))

    reg = await client.post(
        "/api/v1/ai/tool-registry/tools",
        headers=_auth(t_admin),
        json={
            "tool_code": "partner.mcp.search",
            "name": "Partner MCP",
            "protocol": "MCP",
            "endpoint_url": "https://mcp.partner.example/rpc",
            "contract_schema": {"method": "tools/call", "tool_name": "search_orders"},
        },
    )
    assert reg.status_code == 200
    tool_id = reg.json()["data"]["id"]

    inv = await client.post(
        f"/api/v1/ai/tool-registry/tools/{tool_id}/invoke",
        headers=_auth(t_admin),
        json={"arguments": {"order_id": "ORD-42"}},
    )
    assert inv.status_code == 200
    assert inv.json()["data"]["result"]["result"]["ok"] is True
    assert captured["body"]["jsonrpc"] == "2.0"
    assert captured["body"]["params"]["name"] == "search_orders"
