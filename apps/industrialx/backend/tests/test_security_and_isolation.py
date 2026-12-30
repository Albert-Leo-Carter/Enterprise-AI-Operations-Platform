"""Security, cross-tenant isolation, X-Tenant-Id spoofing block, HQ read-only, and request guard tests."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.config import clear_settings_cache


@pytest.mark.asyncio
async def test_cross_tenant_spoofing_isolation_and_hq_readonly(indx_env):
    client = indx_env["client"]
    tok_a, tid_a, _ = indx_env["make_token"](tenant_code="sub_plant_a")
    tok_b, tid_b, _ = indx_env["make_token"](tenant_code="sub_plant_b")
    tok_hq, _, _ = indx_env["make_token"](
        tenant_code="group_hq",
        tenant_type="HQ",
        roles=("GROUP_HQ_SUPERVISORY_VIEW",),
        is_hq_supervisory=True,
    )

    # 1. Missing JWT -> 401
    unauth = await client.get("/api/v1/indx/equipment")
    assert unauth.status_code == 401

    # 2. X-Tenant-Id spoofing -> 403
    spoof = await client.get(
        "/api/v1/indx/equipment",
        headers={"Authorization": f"Bearer {tok_a}", "X-Tenant-Id": str(tid_b)},
    )
    assert spoof.status_code == 403

    # 3. Tenant A creates equipment
    created = await client.post(
        "/api/v1/indx/equipment",
        json={"equipment_code": "EQ-ISO-A", "equipment_name": "Plant A Furnace"},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert created.status_code == 201
    eq_a_id = created.json()["data"]["id"]

    # 4. Tenant B cannot list or fetch Tenant A's equipment
    list_b = await client.get("/api/v1/indx/equipment", headers={"Authorization": f"Bearer {tok_b}"})
    assert list_b.status_code == 200
    assert list_b.json()["data"]["count"] == 0

    get_b = await client.get(f"/api/v1/indx/equipment/{eq_a_id}", headers={"Authorization": f"Bearer {tok_b}"})
    assert get_b.status_code == 404

    # 5. HQ supervisory session can READ across subsidiaries, but CANNOT mutate (403)
    list_hq = await client.get("/api/v1/indx/equipment", headers={"Authorization": f"Bearer {tok_hq}"})
    assert list_hq.status_code == 200
    assert list_hq.json()["data"]["count"] == 1

    write_hq = await client.post(
        "/api/v1/indx/equipment",
        json={"equipment_code": "EQ-HQ-DENY", "equipment_name": "Forbidden HQ Asset"},
        headers={"Authorization": f"Bearer {tok_hq}"},
    )
    assert write_hq.status_code == 403


@pytest.mark.asyncio
async def test_request_body_size_guard_and_trace_id_propagation(indx_env, monkeypatch):
    client = indx_env["client"]
    monkeypatch.setenv("MAX_REQUEST_BODY_BYTES", "1024")
    clear_settings_cache()

    trace_id = f"trace-indx-{uuid4().hex[:8]}"
    live = await client.get("/health/live", headers={"X-Trace-Id": trace_id})
    assert live.status_code == 200
    assert live.headers.get("X-Trace-Id") == trace_id

    oversized = await client.post(
        "/api/v1/indx/equipment",
        content="x" * 2048,
        headers={"Content-Type": "application/json", "X-Trace-Id": trace_id},
    )
    assert oversized.status_code == 413
    assert oversized.json()["code"] == "INDX_PAYLOAD_TOO_LARGE"
    assert oversized.headers.get("X-Trace-Id") == trace_id
