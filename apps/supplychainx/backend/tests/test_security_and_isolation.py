"""Security tests: X-Tenant-Id spoofing block (403), cross-tenant isolation, HQ read-only, and auth guards."""

from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.mark.asyncio
async def test_cross_tenant_spoofing_isolation_and_hq_readonly(scx_env):
    client = scx_env["client"]
    tok_a, tid_a, _ = scx_env["make_token"](tenant_code="sub_a", roles=("TENANT_ADMIN",))
    tok_b, tid_b, _ = scx_env["make_token"](tenant_code="sub_b", roles=("TENANT_ADMIN",))
    tok_hq, _, _ = scx_env["make_token"](
        tenant_code="group_hq",
        tenant_type="HQ",
        roles=("GROUP_HQ_SUPERVISORY_VIEW",),
        is_hq_supervisory=True,
    )

    # 1. Missing Bearer token -> 401
    assert (await client.get("/api/v1/scx/suppliers")).status_code == 401

    # 2. X-Tenant-Id spoofing -> 403 SCX_FORBIDDEN
    r_spoof = await client.get(
        "/api/v1/scx/suppliers",
        headers={"Authorization": f"Bearer {tok_a}", "X-Tenant-Id": str(tid_b)},
    )
    assert r_spoof.status_code == 403
    assert r_spoof.json()["code"] == "SCX_FORBIDDEN"

    # 3. Tenant A creates supplier; Tenant B sees 0 and cannot GET by ID (404)
    r_sup = await client.post(
        "/api/v1/scx/suppliers",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"supplier_code": "SUP-ISO-A", "name": "Tenant A Vendor"},
    )
    assert r_sup.status_code == 201
    sup_a_id = r_sup.json()["data"]["id"]

    r_b_list = await client.get("/api/v1/scx/suppliers", headers={"Authorization": f"Bearer {tok_b}"})
    assert r_b_list.status_code == 200
    assert r_b_list.json()["data"] == []

    r_b_get = await client.get(f"/api/v1/scx/suppliers/{sup_a_id}", headers={"Authorization": f"Bearer {tok_b}"})
    assert r_b_get.status_code == 404

    # 4. HQ Supervisory Read-Only: CAN read Tenant A's supplier, CANNOT mutate any endpoint (403)
    r_hq_list = await client.get("/api/v1/scx/suppliers", headers={"Authorization": f"Bearer {tok_hq}"})
    assert r_hq_list.status_code == 200
    assert len(r_hq_list.json()["data"]) == 1
    assert r_hq_list.json()["data"][0]["supplier_code"] == "SUP-ISO-A"

    hq_headers = {"Authorization": f"Bearer {tok_hq}"}
    assert (
        await client.post("/api/v1/scx/suppliers", headers=hq_headers, json={"supplier_code": "HQ-1", "name": "Bad"})
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/scx/purchase-orders",
            headers={**hq_headers, "Idempotency-Key": "hq-po"},
            json={
                "po_number": "PO-HQ",
                "supplier_id": sup_a_id,
                "currency": "CNY",
                "lines": [{"sku_code": "S1", "item_name": "N1", "ordered_qty": "1", "unit_price": "1"}],
            },
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/scx/inventory/movements",
            headers=hq_headers,
            json={"warehouse_code": "WH1", "sku_code": "S1", "movement_type": "INBOUND_RECEIPT", "quantity": "1"},
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/scx/risk-assessments",
            headers=hq_headers,
            json={"target_type": "SUPPLIER", "target_id": str(uuid4()), "event_category": "DELIVERY_DELAY"},
        )
    ).status_code == 403


@pytest.mark.asyncio
async def test_request_body_size_guard_and_trace_id_propagation(scx_env):
    client = scx_env["client"]
    r_trace = await client.get("/health/live", headers={"X-Trace-Id": "scx-trace-verify-01"})
    assert r_trace.status_code == 200
    assert r_trace.headers.get("X-Trace-Id") == "scx-trace-verify-01"

    r_big = await client.post(
        "/api/v1/scx/suppliers",
        headers={"Content-Length": str(5_000_000)},
        content=b"{}",
    )
    assert r_big.status_code == 413
    assert r_big.json()["code"] == "SCX_PAYLOAD_TOO_LARGE"
