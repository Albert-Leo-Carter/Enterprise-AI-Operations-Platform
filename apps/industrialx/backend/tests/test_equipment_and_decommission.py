"""Domain 1 tests: Production lines, equipment state machine, and DECOMMISSIONED full-chain block."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_equipment_state_machine_and_decommissioned_blocks_new_and_old_work_orders(indx_env):
    client = indx_env["client"]
    tok, _, _ = indx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Create production line
    line_resp = await client.post(
        "/api/v1/indx/equipment/lines",
        json={"line_code": "LINE-SMT-01", "line_name": "SMT Assembly Line 1", "plant_code": "SZ-01"},
        headers=headers,
    )
    assert line_resp.status_code == 201
    line_id = line_resp.json()["data"]["id"]

    # 2. Register equipment on the line
    eq_resp = await client.post(
        "/api/v1/indx/equipment",
        json={
            "equipment_code": "CNC-A01",
            "equipment_name": "5-Axis CNC Mill #1",
            "line_id": line_id,
            "asset_type": "CNC_MACHINE",
            "status": "RUNNING",
            "health_score": "96.50",
        },
        headers=headers,
    )
    assert eq_resp.status_code == 201
    eq_id = eq_resp.json()["data"]["id"]

    # 3. Create a DRAFT work order while equipment is RUNNING
    draft_wo = await client.post(
        "/api/v1/indx/work-orders",
        json={
            "equipment_id": eq_id,
            "title": "Spindle lubrication check",
            "maintenance_type": "PREVENTIVE",
            "priority": "MEDIUM",
        },
        headers=headers,
    )
    assert draft_wo.status_code == 201
    draft_wo_id = draft_wo.json()["data"]["id"]

    # 4. Transition RUNNING -> MAINTENANCE -> STOPPED -> DECOMMISSIONED
    t1 = await client.post(
        f"/api/v1/indx/equipment/{eq_id}/transition",
        json={"target_status": "MAINTENANCE", "reason": "Scheduled inspection"},
        headers=headers,
    )
    assert t1.status_code == 200
    assert t1.json()["data"]["status"] == "MAINTENANCE"

    t2 = await client.post(
        f"/api/v1/indx/equipment/{eq_id}/transition",
        json={"target_status": "STOPPED", "reason": "Power off for decommissioning"},
        headers=headers,
    )
    assert t2.status_code == 200
    assert t2.json()["data"]["status"] == "STOPPED"

    t3 = await client.post(
        f"/api/v1/indx/equipment/{eq_id}/transition",
        json={"target_status": "DECOMMISSIONED", "reason": "Asset retired after 12 years"},
        headers=headers,
    )
    assert t3.status_code == 200
    assert t3.json()["data"]["status"] == "DECOMMISSIONED"
    assert t3.json()["data"]["health_score"] == "0.00"

    # 5. DECOMMISSIONED is terminal & irreversible
    reopen = await client.post(
        f"/api/v1/indx/equipment/{eq_id}/transition",
        json={"target_status": "RUNNING", "reason": "Attempt revive"},
        headers=headers,
    )
    assert reopen.status_code == 409
    assert reopen.json()["code"] == "INDX_EQUIPMENT_DECOMMISSIONED"

    # 6. Creating a NEW work order for DECOMMISSIONED equipment is blocked (409 INDX_EQUIPMENT_DECOMMISSIONED)
    new_wo = await client.post(
        "/api/v1/indx/work-orders",
        json={"equipment_id": eq_id, "title": "Should be blocked"},
        headers=headers,
    )
    assert new_wo.status_code == 409
    assert new_wo.json()["code"] == "INDX_EQUIPMENT_DECOMMISSIONED"

    # 7. Submitting the OLD DRAFT work order for DECOMMISSIONED equipment is ALSO blocked (409 INDX_EQUIPMENT_DECOMMISSIONED)
    submit_old = await client.post(f"/api/v1/indx/work-orders/{draft_wo_id}/submit", headers=headers)
    assert submit_old.status_code == 409
    assert submit_old.json()["code"] == "INDX_EQUIPMENT_DECOMMISSIONED"

    # 8. Ingesting telemetry for DECOMMISSIONED equipment is ALSO blocked (409 INDX_EQUIPMENT_DECOMMISSIONED)
    ingest_blocked = await client.post(
        "/api/v1/indx/telemetry/ingest",
        json={"equipment_id": eq_id, "metric_type": "TEMPERATURE", "metric_value": "45.0", "unit": "C"},
        headers={**headers, "Idempotency-Key": "idem-decomm-1"},
    )
    assert ingest_blocked.status_code == 409
    assert ingest_blocked.json()["code"] == "INDX_EQUIPMENT_DECOMMISSIONED"
