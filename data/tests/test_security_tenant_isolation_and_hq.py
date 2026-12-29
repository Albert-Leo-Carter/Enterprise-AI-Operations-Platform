"""Security tests: X-Tenant-Id spoofing 403, cross-tenant isolation, and HQ read-only supervisory lock."""

from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.mark.asyncio
async def test_x_tenant_id_spoofing_blocked_with_403(data_env):
    client = data_env["client"]
    tenant_a = uuid4()
    tenant_b = uuid4()
    token_a = data_env["mint"](tenant_id=tenant_a, user_id=uuid4(), roles=["DATA_PLATFORM_ADMIN"])

    # Spoofing X-Tenant-Id with Tenant B's UUID -> 403 Forbidden
    spoof = await client.get(
        "/api/v1/data/metadata/assets",
        headers={"Authorization": f"Bearer {token_a}", "X-Tenant-Id": str(tenant_b)},
    )
    assert spoof.status_code == 403
    assert spoof.json()["code"] == "DATA_FORBIDDEN"


@pytest.mark.asyncio
async def test_cross_tenant_isolation_and_hq_supervisory_read_only(data_env):
    client = data_env["client"]
    tenant_a = uuid4()
    tenant_b = uuid4()
    tenant_hq = uuid4()

    tok_a = data_env["mint"](tenant_id=tenant_a, user_id=uuid4(), roles=["DATA_PLATFORM_ADMIN"], tenant_code="SUB-A")
    tok_b = data_env["mint"](tenant_id=tenant_b, user_id=uuid4(), roles=["DATA_PLATFORM_ADMIN"], tenant_code="SUB-B")
    tok_hq = data_env["mint"](
        tenant_id=tenant_hq,
        user_id=uuid4(),
        roles=["GROUP_HQ_SUPERVISORY_VIEW"],
        tenant_code="GROUP-HQ",
        tenant_type="HQ",
        is_hq_supervisory=True,
    )

    # Tenant A creates an asset
    created = await client.post(
        "/api/v1/data/metadata/assets",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={
            "database_name": "sub_a_db",
            "schema_name": "public",
            "table_name": "secret_sales",
            "business_owner": "owner-a",
            "pii_level": "CONFIDENTIAL",
        },
    )
    assert created.status_code == 200
    asset_id = created.json()["data"]["id"]

    # Tenant B CANNOT see or read Tenant A's asset
    b_list = await client.get("/api/v1/data/metadata/assets", headers={"Authorization": f"Bearer {tok_b}"})
    assert b_list.status_code == 200
    assert b_list.json()["data"] == []

    b_get = await client.get(f"/api/v1/data/metadata/assets/{asset_id}", headers={"Authorization": f"Bearer {tok_b}"})
    assert b_get.status_code == 404

    # HQ Supervisory CAN read across subsidiaries
    hq_list = await client.get("/api/v1/data/metadata/assets", headers={"Authorization": f"Bearer {tok_hq}"})
    assert hq_list.status_code == 200
    assert len(hq_list.json()["data"]) == 1
    assert hq_list.json()["data"][0]["id"] == asset_id

    # HQ Supervisory CANNOT mutate any subdomain (403 Forbidden across all 5 subdomains)
    hq_headers = {"Authorization": f"Bearer {tok_hq}"}
    for method, path, body in [
        (
            "post",
            "/api/v1/data/integrations/connectors",
            {"connector_code": "hq_c", "name": "HQ", "connector_type": "HTTP", "endpoint_url": "https://api.example.com"},
        ),
        (
            "post",
            "/api/v1/data/metadata/assets",
            {"database_name": "hq", "table_name": "t", "business_owner": "hq"},
        ),
        (
            "post",
            "/api/v1/data/governance/masking-rules",
            {"rule_code": "hq_m", "name": "HQ Mask", "target_field": "phone", "strategy": "FULL_MASK"},
        ),
        (
            "post",
            "/api/v1/data/quality/rules",
            {"rule_code": "hq_q", "name": "HQ Q", "asset_qualified_name": "a.b.c", "field_name": "f", "rule_type": "COMPLETENESS"},
        ),
        (
            "post",
            "/api/v1/data/lineage/nodes",
            {"node_type": "TABLE", "asset_qualified_name": "a.b.c"},
        ),
    ]:
        r = await getattr(client, method)(path, headers=hq_headers, json=body)
        assert r.status_code == 403, f"HQ mutation should be 403 on {path}, got {r.status_code}"
