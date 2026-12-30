"""Security & isolation tests: Missing JWT 401, X-Tenant-Id spoofing 403, cross-tenant isolation, HQ read-only & body guard."""

from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.mark.asyncio
async def test_cross_tenant_spoofing_isolation_and_hq_readonly(finx_env):
    client = finx_env["client"]
    tok_a, tid_a, _ = finx_env["make_token"](tenant_code="sub_fin_a", roles=("TENANT_ADMIN",))
    tok_b, tid_b, _ = finx_env["make_token"](tenant_code="sub_fin_b", roles=("TENANT_ADMIN",))
    tok_hq, _, _ = finx_env["make_token"](
        tenant_code="group_hq",
        tenant_type="HQ",
        roles=("GROUP_HQ_SUPERVISORY_VIEW",),
        is_hq_supervisory=True,
    )

    # 1. Missing Bearer token -> 401
    unauth = await client.get("/api/v1/finx/credit-limits")
    assert unauth.status_code == 401

    # 2. Forged X-Tenant-Id header -> 403
    spoof = await client.get(
        "/api/v1/finx/credit-limits",
        headers={"Authorization": f"Bearer {tok_a}", "X-Tenant-Id": str(uuid4())},
    )
    assert spoof.status_code == 403

    # 3. Tenant A creates a credit limit
    create_a = await client.post(
        "/api/v1/finx/credit-limits",
        json={"customer_code": "CUST-ISO-A", "customer_name": "Tenant A Corp", "currency": "CNY", "credit_limit": "88888.000000"},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert create_a.status_code == 201
    limit_a_id = create_a.json()["data"]["id"]

    # 4. Tenant B sees 0 credit limits and gets 404 on Tenant A's limit ID
    list_b = await client.get("/api/v1/finx/credit-limits", headers={"Authorization": f"Bearer {tok_b}"})
    assert list_b.status_code == 200
    assert list_b.json()["data"]["items"] == []

    get_b = await client.get(f"/api/v1/finx/credit-limits/{limit_a_id}", headers={"Authorization": f"Bearer {tok_b}"})
    assert get_b.status_code == 404

    # 5. HQ Supervisory session CAN read across subsidiaries, but CANNOT mutate (403)
    list_hq = await client.get("/api/v1/finx/credit-limits", headers={"Authorization": f"Bearer {tok_hq}"})
    assert list_hq.status_code == 200
    assert len(list_hq.json()["data"]["items"]) == 1
    assert list_hq.json()["data"]["items"][0]["customer_code"] == "CUST-ISO-A"

    write_hq = await client.post(
        "/api/v1/finx/credit-limits",
        json={"customer_code": "CUST-HQ-BAD", "customer_name": "Bad HQ Write", "currency": "CNY", "credit_limit": "1000.000000"},
        headers={"Authorization": f"Bearer {tok_hq}"},
    )
    assert write_hq.status_code == 403


@pytest.mark.asyncio
async def test_request_body_size_guard_and_trace_id_propagation(finx_env):
    client = finx_env["client"]
    res = await client.post(
        "/api/v1/finx/credit-limits",
        content=b"{}",
        headers={"Content-Length": str(5_000_000), "X-Trace-Id": "trace-finx-413"},
    )
    assert res.status_code == 413
    assert res.headers.get("X-Trace-Id") == "trace-finx-413"
    assert res.json()["code"] == "FINX_PAYLOAD_TOO_LARGE"
