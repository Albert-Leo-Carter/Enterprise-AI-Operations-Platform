"""Tests for Domain 3: Transfers, Disposals, Group Approval (SHA-256 + SoD 403), and Handover Receipt Gate 409."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from app.core.config import clear_settings_cache
from app.services.approval_client import set_approval_http_transport_for_tests


@pytest.mark.asyncio
async def test_high_value_transfer_group_approval_sod_snapshot_and_handover_receipt_gate(assetx_env, monkeypatch):
    client = assetx_env["client"]
    tid = uuid4()
    tok_creator, _, _ = assetx_env["make_token"](tenant_id=tid, roles=("TENANT_ADMIN",))
    tok_approver, _, _ = assetx_env["make_token"](tenant_id=tid, roles=("ASSETX_APPROVER",))
    h_creator = {"Authorization": f"Bearer {tok_creator}"}
    h_approver = {"Authorization": f"Bearer {tok_approver}"}

    # Mock Group Approval Center
    dispatched: list[dict] = []
    approval_req_id = str(uuid4())

    async def _approval_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/approvals/requests":
            import json

            dispatched.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(201, json={"code": "OK", "data": {"id": approval_req_id}})
        return httpx.Response(404)

    monkeypatch.setenv("APPROVAL_CENTER_BASE_URL", "http://127.0.0.1:8097")
    clear_settings_cache()
    set_approval_http_transport_for_tests(httpx.MockTransport(_approval_handler))

    # 1. Create high-value asset (NBV 200,000 >= 50,000 threshold -> requires Group Approval)
    asset = (
        await client.post(
            "/api/v1/assetx/assets",
            headers=h_creator,
            json={
                "asset_code": "FA-HV-900",
                "barcode": "BC-HV-900",
                "asset_name": "High-Value Lithography Scanner",
                "department_code": "FAB-01",
                "currency": "CNY",
                "acquisition_cost": "200000.000000",
                "salvage_rate": "0.05",
                "useful_life_months": 60,
            },
        )
    ).json()["data"]

    # 2. Create transfer draft
    tr = (
        await client.post(
            "/api/v1/assetx/transfers",
            headers=h_creator,
            json={
                "transfer_number": "TR-HV-001",
                "asset_id": asset["id"],
                "to_department": "FAB-02",
                "to_custodian": "Chen Bo",
                "reason": "Capacity rebalancing",
            },
        )
    ).json()["data"]
    assert tr["requires_group_approval"] is True
    assert tr["status"] == "DRAFT"

    # 3. Submit -> PENDING_APPROVAL + dispatched to Group Approval Center with SHA-256 snapshot
    sub = await client.post(f"/api/v1/assetx/transfers/{tr['id']}/submit", headers=h_creator)
    assert sub.status_code == 200
    sub_data = sub.json()["data"]
    assert sub_data["status"] == "PENDING_APPROVAL"
    assert sub_data["approval_request_id"] == approval_req_id
    snap_sha = sub_data["approval_snapshot_sha256"]
    assert len(snap_sha) == 64
    assert len(dispatched) == 1
    assert dispatched[0]["expected_snapshot_sha256"] == snap_sha

    # 4. SoD check: creator attempting self-approval -> 403 ASSETX_SOD_VIOLATION
    sod_fail = await client.post(
        f"/api/v1/assetx/transfers/{tr['id']}/approval-decision",
        headers=h_creator,
        json={"decision": "APPROVED", "expected_snapshot_sha256": snap_sha, "notes": "Self approve"},
    )
    assert sod_fail.status_code == 403
    assert sod_fail.json()["code"] == "ASSETX_SOD_VIOLATION"

    # 5. SHA-256 snapshot mismatch -> 409 ASSETX_SNAPSHOT_MISMATCH
    snap_fail = await client.post(
        f"/api/v1/assetx/transfers/{tr['id']}/approval-decision",
        headers=h_approver,
        json={"decision": "APPROVED", "expected_snapshot_sha256": "0" * 64, "notes": "Bad hash"},
    )
    assert snap_fail.status_code == 409
    assert snap_fail.json()["code"] == "ASSETX_SNAPSHOT_MISMATCH"

    # 6. Independent approver with matching SHA-256 -> APPROVED
    ok_app = await client.post(
        f"/api/v1/assetx/transfers/{tr['id']}/approval-decision",
        headers=h_approver,
        json={"decision": "APPROVED", "expected_snapshot_sha256": snap_sha, "notes": "Approved by HQ"},
    )
    assert ok_app.status_code == 200
    assert ok_app.json()["data"]["status"] == "APPROVED"

    # 7. Complete WITHOUT physical handover receipt -> 409 ASSETX_HANDOVER_RECEIPT_REQUIRED
    no_rcpt = await client.post(
        f"/api/v1/assetx/transfers/{tr['id']}/complete",
        headers=h_creator,
        json={"completion_notes": "Trying to close without receipt"},
    )
    assert no_rcpt.status_code == 409
    assert no_rcpt.json()["code"] == "ASSETX_HANDOVER_RECEIPT_REQUIRED"

    # 8. Attach verified handover receipt & complete -> COMPLETED + asset department updated
    rcpt = await client.post(
        f"/api/v1/assetx/transfers/{tr['id']}/handover-receipt",
        headers=h_creator,
        json={"receipt_ref": "RCPT-FAB02-20261230", "receipt_sha256": "a" * 64},
    )
    assert rcpt.status_code == 200
    assert rcpt.json()["data"]["handover_receipt_verified"] is True

    done = await client.post(
        f"/api/v1/assetx/transfers/{tr['id']}/complete",
        headers=h_creator,
        json={"completion_notes": "Physical handover signed"},
    )
    assert done.status_code == 200
    assert done.json()["data"]["status"] == "COMPLETED"

    refreshed_asset = (await client.get(f"/api/v1/assetx/assets/{asset['id']}", headers=h_creator)).json()["data"]
    assert refreshed_asset["department_code"] == "FAB-02"
    assert refreshed_asset["custodian_name"] == "Chen Bo"


@pytest.mark.asyncio
async def test_disposal_currency_mismatch_sod_receipt_gate_and_permanent_disposal(assetx_env):
    client = assetx_env["client"]
    tid = uuid4()
    tok_creator, _, _ = assetx_env["make_token"](tenant_id=tid, roles=("TENANT_ADMIN",))
    tok_approver, _, _ = assetx_env["make_token"](tenant_id=tid, roles=("ASSETX_APPROVER",))
    h_creator = {"Authorization": f"Bearer {tok_creator}"}
    h_approver = {"Authorization": f"Bearer {tok_approver}"}

    asset = (
        await client.post(
            "/api/v1/assetx/assets",
            headers=h_creator,
            json={
                "asset_code": "FA-DISP-001",
                "barcode": "BC-DISP-001",
                "asset_name": "Legacy Chiller Unit",
                "currency": "CNY",
                "acquisition_cost": "80000.000000",
                "salvage_rate": "0.05",
                "useful_life_months": 60,
            },
        )
    ).json()["data"]

    # Cross-currency proceeds -> 400 ASSETX_CURRENCY_MISMATCH
    bad_ccy = await client.post(
        "/api/v1/assetx/disposals",
        headers=h_creator,
        json={
            "disposal_number": "DSP-BAD-CCY",
            "asset_id": asset["id"],
            "disposal_type": "SALE",
            "disposal_reason": "Salvage sale",
            "proceeds_amount": "5000.000000",
            "proceeds_currency": "USD",
        },
    )
    assert bad_ccy.status_code == 400
    assert bad_ccy.json()["code"] == "ASSETX_CURRENCY_MISMATCH"

    # Valid same-currency disposal
    dsp = (
        await client.post(
            "/api/v1/assetx/disposals",
            headers=h_creator,
            json={
                "disposal_number": "DSP-001",
                "asset_id": asset["id"],
                "disposal_type": "SALE",
                "disposal_reason": "Obsolete unit",
                "proceeds_amount": "10000.000000",
                "proceeds_currency": "CNY",
                "requires_group_approval": True,
            },
        )
    ).json()["data"]
    assert dsp["gain_loss_amount"] == "-70000.000000"

    sub = (await client.post(f"/api/v1/assetx/disposals/{dsp['id']}/submit", headers=h_creator)).json()["data"]
    snap_sha = sub["approval_snapshot_sha256"]

    # SoD 403
    sod = await client.post(
        f"/api/v1/assetx/disposals/{dsp['id']}/approval-decision",
        headers=h_creator,
        json={"decision": "APPROVED", "expected_snapshot_sha256": snap_sha},
    )
    assert sod.status_code == 403
    assert sod.json()["code"] == "ASSETX_SOD_VIOLATION"

    # Independent approve
    app_ok = await client.post(
        f"/api/v1/assetx/disposals/{dsp['id']}/approval-decision",
        headers=h_approver,
        json={"decision": "APPROVED", "expected_snapshot_sha256": snap_sha},
    )
    assert app_ok.status_code == 200

    # Complete without disposal receipt -> 409 ASSETX_HANDOVER_RECEIPT_REQUIRED
    no_rcpt = await client.post(
        f"/api/v1/assetx/disposals/{dsp['id']}/complete",
        headers=h_creator,
        json={"completion_notes": "Missing receipt"},
    )
    assert no_rcpt.status_code == 409
    assert no_rcpt.json()["code"] == "ASSETX_HANDOVER_RECEIPT_REQUIRED"

    # Attach disposal receipt & complete -> asset permanently DISPOSED
    await client.post(
        f"/api/v1/assetx/disposals/{dsp['id']}/disposal-receipt",
        headers=h_creator,
        json={"receipt_ref": "DISP-RCPT-20261230", "receipt_sha256": "b" * 64},
    )
    done = await client.post(
        f"/api/v1/assetx/disposals/{dsp['id']}/complete",
        headers=h_creator,
        json={"completion_notes": "Recycler handover signed"},
    )
    assert done.status_code == 200
    assert done.json()["data"]["status"] == "COMPLETED"

    final_asset = (await client.get(f"/api/v1/assetx/assets/{asset['id']}", headers=h_creator)).json()["data"]
    assert final_asset["status"] == "DISPOSED"
