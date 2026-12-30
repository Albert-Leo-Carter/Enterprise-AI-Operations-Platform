"""Tests for Domain 1: Fixed/Intangible Asset Lifecycle & Irreversible DISPOSED Terminal Guard."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_asset_state_machine_and_disposed_blocks_checkout_transfers_and_old_drafts(assetx_env):
    client = assetx_env["client"]
    tok, _, _ = assetx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Create a FIXED asset
    resp = await client.post(
        "/api/v1/assetx/assets",
        headers=headers,
        json={
            "asset_code": "FA-CNC-001",
            "barcode": "BC-FA-001",
            "asset_name": "5-Axis CNC Machining Center",
            "asset_type": "FIXED",
            "department_code": "MFG-01",
            "currency": "CNY",
            "acquisition_cost": "120000.000000",
            "salvage_rate": "0.05",
            "useful_life_months": 60,
            "depreciation_method": "STRAIGHT_LINE",
        },
    )
    assert resp.status_code == 201
    asset = resp.json()["data"]
    asset_id = asset["id"]
    assert asset["status"] == "IN_USE"
    assert asset["salvage_value"] == "6000.000000"
    assert asset["net_book_value"] == "120000.000000"

    # 2. Assign asset while IN_USE -> succeeds
    asn = await client.post(
        f"/api/v1/assetx/assets/{asset_id}/assign",
        headers=headers,
        json={"department_code": "MFG-02", "custodian_name": "Lin Wei", "purpose": "Line B shift"},
    )
    assert asn.status_code == 201
    assert asn.json()["data"]["department_code"] == "MFG-02"

    # 3. Create a DRAFT transfer before disposal (to test old-draft submission block after disposal)
    tr_draft = await client.post(
        "/api/v1/assetx/transfers",
        headers=headers,
        json={
            "transfer_number": "TR-OLD-DRAFT-001",
            "asset_id": asset_id,
            "to_department": "MFG-03",
            "to_custodian": "Zhang Min",
        },
    )
    assert tr_draft.status_code == 201
    old_draft_transfer_id = tr_draft.json()["data"]["id"]

    # 4. Controlled state transitions: IN_USE -> MAINTENANCE -> IDLE -> DISPOSED
    t1 = await client.post(
        f"/api/v1/assetx/assets/{asset_id}/transition",
        headers=headers,
        json={"target_status": "MAINTENANCE", "reason": "Spindle overhaul"},
    )
    assert t1.status_code == 200
    assert t1.json()["data"]["status"] == "MAINTENANCE"

    t2 = await client.post(
        f"/api/v1/assetx/assets/{asset_id}/transition",
        headers=headers,
        json={"target_status": "IDLE", "reason": "Standby"},
    )
    assert t2.status_code == 200
    assert t2.json()["data"]["status"] == "IDLE"

    t3 = await client.post(
        f"/api/v1/assetx/assets/{asset_id}/transition",
        headers=headers,
        json={"target_status": "DISPOSED", "reason": "End of economic life"},
    )
    assert t3.status_code == 200
    assert t3.json()["data"]["status"] == "DISPOSED"
    assert t3.json()["data"]["disposed_at"] is not None

    # 5. Irreversible DISPOSED: cannot transition back to IN_USE
    rev = await client.post(
        f"/api/v1/assetx/assets/{asset_id}/transition",
        headers=headers,
        json={"target_status": "IN_USE", "reason": "Attempt revive"},
    )
    assert rev.status_code == 409
    assert rev.json()["code"] == "ASSETX_ASSET_DISPOSED"

    # 6. DISPOSED blocks new checkout/assignment
    asn_blocked = await client.post(
        f"/api/v1/assetx/assets/{asset_id}/assign",
        headers=headers,
        json={"department_code": "MFG-04", "custodian_name": "Should Fail"},
    )
    assert asn_blocked.status_code == 409
    assert asn_blocked.json()["code"] == "ASSETX_ASSET_DISPOSED"

    # 7. DISPOSED blocks new transfer creation
    tr_new_blocked = await client.post(
        "/api/v1/assetx/transfers",
        headers=headers,
        json={"transfer_number": "TR-AFTER-DISPOSE", "asset_id": asset_id, "to_department": "MFG-04"},
    )
    assert tr_new_blocked.status_code == 409
    assert tr_new_blocked.json()["code"] == "ASSETX_ASSET_DISPOSED"

    # 8. DISPOSED blocks submission of pre-existing old DRAFT transfer!
    tr_old_submit_blocked = await client.post(
        f"/api/v1/assetx/transfers/{old_draft_transfer_id}/submit",
        headers=headers,
    )
    assert tr_old_submit_blocked.status_code == 409
    assert tr_old_submit_blocked.json()["code"] == "ASSETX_ASSET_DISPOSED"
