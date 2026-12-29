"""Tests for `data/lineage/` (table & field DAG registration, cycle prevention, impact analysis, provenance)."""

from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.mark.asyncio
async def test_lineage_dag_cycle_prevention_impact_and_provenance(data_env):
    client = data_env["client"]
    token = data_env["mint"](tenant_id=uuid4(), user_id=uuid4(), roles=["DATA_ENGINEER"])
    headers = {"Authorization": f"Bearer {token}"}

    # Register 4 field-level nodes: ODS -> DWD -> DWS -> ADS
    nodes = {}
    for layer in ["ods_orders", "dwd_orders", "dws_daily_gmv", "ads_exec_dashboard"]:
        r = await client.post(
            "/api/v1/data/lineage/nodes",
            headers=headers,
            json={
                "node_type": "FIELD",
                "asset_qualified_name": f"eaop_dw.public.{layer}",
                "field_name": "net_amount",
            },
        )
        assert r.status_code == 200
        nodes[layer] = r.json()["data"]["id"]

    # Create DAG edges: ODS -> DWD -> DWS -> ADS
    for up, down, ttype in [
        ("ods_orders", "dwd_orders", "DIRECT"),
        ("dwd_orders", "dws_daily_gmv", "AGGREGATE"),
        ("dws_daily_gmv", "ads_exec_dashboard", "DERIVED"),
    ]:
        er = await client.post(
            "/api/v1/data/lineage/edges",
            headers=headers,
            json={
                "upstream_node_id": nodes[up],
                "downstream_node_id": nodes[down],
                "transformation_type": ttype,
            },
        )
        assert er.status_code == 200

    # 1. Self-loop MUST be rejected with 409 DATA_LINEAGE_CYCLE_DETECTED
    self_loop = await client.post(
        "/api/v1/data/lineage/edges",
        headers=headers,
        json={
            "upstream_node_id": nodes["ods_orders"],
            "downstream_node_id": nodes["ods_orders"],
        },
    )
    assert self_loop.status_code == 409
    assert self_loop.json()["code"] == "DATA_LINEAGE_CYCLE_DETECTED"

    # 2. Transitive cycle (ADS -> ODS) MUST be rejected with 409 DATA_LINEAGE_CYCLE_DETECTED
    trans_cycle = await client.post(
        "/api/v1/data/lineage/edges",
        headers=headers,
        json={
            "upstream_node_id": nodes["ads_exec_dashboard"],
            "downstream_node_id": nodes["ods_orders"],
        },
    )
    assert trans_cycle.status_code == 409
    assert trans_cycle.json()["code"] == "DATA_LINEAGE_CYCLE_DETECTED"

    # 3. Downstream Impact Analysis from ODS
    impact = await client.get(f"/api/v1/data/lineage/nodes/{nodes['ods_orders']}/impact", headers=headers)
    assert impact.status_code == 200
    imp_data = impact.json()["data"]
    assert imp_data["direction"] == "downstream"
    assert imp_data["total_related_nodes"] == 3
    assert [n["hop_distance"] for n in imp_data["nodes"]] == [1, 2, 3]
    assert imp_data["nodes"][-1]["node_key"] == "eaop_dw.public.ads_exec_dashboard#net_amount"

    # 4. Upstream Provenance from ADS
    prov = await client.get(f"/api/v1/data/lineage/nodes/{nodes['ads_exec_dashboard']}/provenance", headers=headers)
    assert prov.status_code == 200
    prov_data = prov.json()["data"]
    assert prov_data["direction"] == "upstream"
    assert prov_data["total_related_nodes"] == 3
    assert prov_data["nodes"][-1]["node_key"] == "eaop_dw.public.ods_orders#net_amount"
