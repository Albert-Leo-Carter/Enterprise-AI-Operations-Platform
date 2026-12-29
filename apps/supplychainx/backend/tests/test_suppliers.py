"""Tests for Domain 1: Supplier & Master Data Governance, Blacklist FSM, and PO Blocking."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_supplier_lifecycle_blacklist_fsm_and_po_blocking(scx_env):
    client = scx_env["client"]
    tok, tid, _ = scx_env["make_token"](roles=("TENANT_ADMIN",))
    approver_tok, _, _ = scx_env["make_token"](
        tenant_id=tid, roles=("SCX_PROCUREMENT_MANAGER",), email="mgr@alpha.eaop"
    )
    h = {"Authorization": f"Bearer {tok}"}
    h_mgr = {"Authorization": f"Bearer {approver_tok}"}

    # 1. Create active supplier
    r = await client.post(
        "/api/v1/scx/suppliers",
        headers=h,
        json={
            "supplier_code": "SUP-001",
            "name": "Apex Semiconductor Ltd",
            "category": "ELECTRONICS",
            "qualification_score": "88.50",
            "default_currency": "CNY",
            "contact_phone": "13800138000",
            "contact_email": "sales@apex.example.com",
        },
    )
    assert r.status_code == 201
    sup = r.json()["data"]
    sup_id = sup["id"]
    assert sup["status"] == "ACTIVE"
    assert sup["risk_tier"] == "LOW"

    # 2. Update qualification score -> auto-updates risk tier
    r_q = await client.patch(
        f"/api/v1/scx/suppliers/{sup_id}/qualification",
        headers=h,
        json={"qualification_score": "52.00", "reason": "Q4 delivery KPI drop"},
    )
    assert r_q.status_code == 200
    assert r_q.json()["data"]["risk_tier"] == "HIGH"

    # 3. Create a DRAFT PO and a PENDING_APPROVAL PO while supplier is ACTIVE
    r_draft = await client.post(
        "/api/v1/scx/purchase-orders",
        headers={**h, "Idempotency-Key": "idemp-draft-1"},
        json={
            "po_number": "PO-OLD-DRAFT",
            "supplier_id": sup_id,
            "currency": "CNY",
            "submit_immediately": False,
            "lines": [{"sku_code": "CHIP-A1", "item_name": "MCU Chip", "ordered_qty": "10", "unit_price": "100.00"}],
        },
    )
    assert r_draft.status_code == 201
    draft_po_id = r_draft.json()["data"]["id"]

    r_high = await client.post(
        "/api/v1/scx/purchase-orders",
        headers={**h, "Idempotency-Key": "idemp-high-1"},
        json={
            "po_number": "PO-OLD-PENDING",
            "supplier_id": sup_id,
            "currency": "CNY",
            "submit_immediately": True,
            "lines": [{"sku_code": "CHIP-A1", "item_name": "MCU Chip", "ordered_qty": "1000", "unit_price": "100.00"}],
        },
    )
    assert r_high.status_code == 201
    high_po = r_high.json()["data"]
    assert high_po["status"] == "PENDING_APPROVAL"

    # 4. Transition ACTIVE -> SUSPENDED -> ACTIVE -> BLACKLISTED
    r_sus = await client.post(
        f"/api/v1/scx/suppliers/{sup_id}/status",
        headers=h,
        json={"target_status": "SUSPENDED", "reason": "Quality audit hold"},
    )
    assert r_sus.status_code == 200
    assert r_sus.json()["data"]["status"] == "SUSPENDED"

    r_act = await client.post(
        f"/api/v1/scx/suppliers/{sup_id}/status",
        headers=h,
        json={"target_status": "ACTIVE", "reason": "Audit cleared"},
    )
    assert r_act.status_code == 200

    r_blk = await client.post(
        f"/api/v1/scx/suppliers/{sup_id}/status",
        headers=h,
        json={"target_status": "BLACKLISTED", "reason": "Compliance breach confirmed"},
    )
    assert r_blk.status_code == 200
    assert r_blk.json()["data"]["status"] == "BLACKLISTED"
    assert r_blk.json()["data"]["risk_tier"] == "CRITICAL"

    # 5. BLACKLISTED -> ACTIVE is strictly forbidden by state machine
    r_revive_sup = await client.post(
        f"/api/v1/scx/suppliers/{sup_id}/status",
        headers=h,
        json={"target_status": "ACTIVE", "reason": "Attempt illegal reactivation"},
    )
    assert r_revive_sup.status_code == 409
    assert r_revive_sup.json()["code"] == "SCX_INVALID_STATE_TRANSITION"

    # 6. Creating a NEW PO for blacklisted supplier is blocked
    r_new_po = await client.post(
        "/api/v1/scx/purchase-orders",
        headers={**h, "Idempotency-Key": "idemp-blocked-new"},
        json={
            "po_number": "PO-BLOCKED-NEW",
            "supplier_id": sup_id,
            "currency": "CNY",
            "lines": [{"sku_code": "CHIP-A1", "item_name": "MCU Chip", "ordered_qty": "5", "unit_price": "100.00"}],
        },
    )
    assert r_new_po.status_code == 409
    assert r_new_po.json()["code"] == "SCX_SUPPLIER_BLOCKED"

    # 7. Reviving an OLD DRAFT PO after supplier blacklisting is strictly blocked
    r_submit_old = await client.post(f"/api/v1/scx/purchase-orders/{draft_po_id}/submit", headers=h)
    assert r_submit_old.status_code == 409
    assert r_submit_old.json()["code"] == "SCX_SUPPLIER_BLOCKED"

    # 8. Approving an OLD PENDING_APPROVAL PO after supplier blacklisting is strictly blocked
    r_approve_old = await client.post(
        f"/api/v1/scx/purchase-orders/{high_po['id']}/approval-decision",
        headers=h_mgr,
        json={
            "action": "APPROVE",
            "snapshot_sha256": high_po["approval_snapshot_sha256"],
            "comment": "Attempt approve for blacklisted supplier",
        },
    )
    assert r_approve_old.status_code == 409
    assert r_approve_old.json()["code"] == "SCX_SUPPLIER_BLOCKED"

    # 9. BLACKLISTED -> DEACTIVATED succeeds, and DEACTIVATED is terminal
    r_deact = await client.post(
        f"/api/v1/scx/suppliers/{sup_id}/status",
        headers=h,
        json={"target_status": "DEACTIVATED", "reason": "Permanent vendor offboarding"},
    )
    assert r_deact.status_code == 200
    assert r_deact.json()["data"]["status"] == "DEACTIVATED"

    r_after_deact = await client.post(
        f"/api/v1/scx/suppliers/{sup_id}/status",
        headers=h,
        json={"target_status": "ACTIVE", "reason": "Illegal revive"},
    )
    assert r_after_deact.status_code == 409
