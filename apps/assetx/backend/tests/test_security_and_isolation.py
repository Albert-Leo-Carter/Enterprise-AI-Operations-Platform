"""Security & multi-tenant isolation tests: JWT 401, X-Tenant-Id spoofing 403, HQ read-only, body guard 413."""

from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.mark.asyncio
async def test_cross_tenant_spoofing_isolation_and_hq_readonly(assetx_env):
    client = assetx_env["client"]
    tok_a, tid_a, _ = assetx_env["make_token"](tenant_code="sub_alpha")
    tok_b, tid_b, _ = assetx_env["make_token"](tenant_code="sub_beta")
    tok_hq, _, _ = assetx_env["make_token"](
        tenant_code="group_hq",
        tenant_type="GROUP_HQ",
        roles=("GROUP_HQ_SUPERVISORY_VIEW",),
        is_hq_supervisory=True,
    )

    # 1. Missing JWT -> 401
    unauth = await client.get("/api/v1/assetx/assets")
    assert unauth.status_code == 401

    # 2. Forged X-Tenant-Id header -> 403
    spoof = await client.get(
        "/api/v1/assetx/assets",
        headers={"Authorization": f"Bearer {tok_a}", "X-Tenant-Id": str(tid_b)},
    )
    assert spoof.status_code == 403

    # 3. Tenant A creates an asset
    created = await client.post(
        "/api/v1/assetx/assets",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={
            "asset_code": "FA-ISO-A1",
            "barcode": "BC-ISO-A1",
            "asset_name": "Alpha Tenant Crane",
            "currency": "CNY",
            "acquisition_cost": "90000.000000",
        },
    )
    assert created.status_code == 201
    asset_id = created.json()["data"]["id"]

    # 4. Tenant B cannot see Tenant A's asset (list = 0, get = 404)
    list_b = await client.get("/api/v1/assetx/assets", headers={"Authorization": f"Bearer {tok_b}"})
    assert list_b.status_code == 200
    assert list_b.json()["data"] == []

    get_b = await client.get(f"/api/v1/assetx/assets/{asset_id}", headers={"Authorization": f"Bearer {tok_b}"})
    assert get_b.status_code == 404

    # 5. HQ supervisory session can READ across subsidiaries, but CANNOT mutate (403)
    list_hq = await client.get("/api/v1/assetx/assets", headers={"Authorization": f"Bearer {tok_hq}"})
    assert list_hq.status_code == 200
    assert len(list_hq.json()["data"]) == 1
    assert list_hq.json()["data"][0]["asset_code"] == "FA-ISO-A1"

    hq_write = await client.post(
        "/api/v1/assetx/assets",
        headers={"Authorization": f"Bearer {tok_hq}"},
        json={
            "asset_code": "FA-HQ-FORBIDDEN",
            "barcode": "BC-HQ-FORBIDDEN",
            "asset_name": "Should Fail",
            "currency": "CNY",
            "acquisition_cost": "1000.000000",
        },
    )
    assert hq_write.status_code == 403


@pytest.mark.asyncio
async def test_request_body_size_guard_and_trace_id_propagation(assetx_env):
    client = assetx_env["client"]
    tok, _, _ = assetx_env["make_token"]()
    trace_id = f"trace-{uuid4().hex[:8]}"

    ok = await client.get("/health/live", headers={"X-Trace-Id": trace_id})
    assert ok.status_code == 200
    assert ok.headers["X-Trace-Id"] == trace_id

    too_big = await client.post(
        "/api/v1/assetx/assets",
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Length": str(5 * 1024 * 1024),
            "X-Trace-Id": trace_id,
        },
        content=b"{}",
    )
    assert too_big.status_code == 413
    assert too_big.json()["code"] == "ASSETX_PAYLOAD_TOO_LARGE"
    assert too_big.headers["X-Trace-Id"] == trace_id
