"""Tests for Domain 3: Concurrent Anti-Oversell Deduction, Multi-Warehouse Ledger, and Safety/Stockout/Slow-Moving Alerts."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.core.ids import utcnow
from app.models.scx_models import InventoryBalance


@pytest.mark.asyncio
async def test_concurrent_inventory_deduction_prevents_overselling(scx_env):
    client = scx_env["client"]
    tok, _, _ = scx_env["make_token"](roles=("TENANT_ADMIN",))
    h = {"Authorization": f"Bearer {tok}"}

    # Setup warehouse & initial stock = 50.000000
    assert (
        await client.post(
            "/api/v1/scx/inventory/warehouses",
            headers=h,
            json={"warehouse_code": "WH-SZ-01", "name": "Shenzhen Hub", "region": "CN-SOUTH"},
        )
    ).status_code == 201

    r_up = await client.post(
        "/api/v1/scx/inventory/thresholds",
        headers=h,
        json={
            "warehouse_code": "WH-SZ-01",
            "sku_code": "BAT-CELL-99",
            "item_name": "Lithium Cell",
            "safety_stock_qty": "20.000000",
            "reorder_point_qty": "30.000000",
            "initial_inbound_qty": "50.000000",
        },
    )
    assert r_up.status_code == 201

    # Fire 10 concurrent outbound deductions of qty 15 each (total demand 150 vs stock 50)
    async def _deduct(i: int):
        return await client.post(
            "/api/v1/scx/inventory/movements",
            headers={**h, "Idempotency-Key": f"deduct-{i}"},
            json={
                "warehouse_code": "WH-SZ-01",
                "sku_code": "BAT-CELL-99",
                "movement_type": "OUTBOUND_DEDUCT",
                "quantity": "15.000000",
                "reference_type": "SALES_ORDER",
                "reference_id": f"SO-{i}",
            },
        )

    responses = await asyncio.gather(*[_deduct(i) for i in range(10)])
    ok_count = sum(1 for r in responses if r.status_code == 201)
    conflict_count = sum(1 for r in responses if r.status_code == 409)

    # Exactly 3 x 15 = 45 deducted, leaving 5.000000; 7 rejected with SCX_INSUFFICIENT_INVENTORY
    assert ok_count == 3
    assert conflict_count == 7

    bal_resp = await client.get("/api/v1/scx/inventory?warehouse_code=WH-SZ-01&sku_code=BAT-CELL-99", headers=h)
    assert bal_resp.status_code == 200
    assert bal_resp.json()["data"][0]["on_hand_qty"] == "5.000000"

    # Immutable ledger must have 1 initial inbound + 3 outbound = 4 entries
    ledger_resp = await client.get("/api/v1/scx/inventory/ledger?warehouse_code=WH-SZ-01&sku_code=BAT-CELL-99", headers=h)
    assert ledger_resp.status_code == 200
    assert len(ledger_resp.json()["data"]) == 4


@pytest.mark.asyncio
async def test_safety_stock_stockout_and_slow_moving_alert_detection(scx_env):
    client = scx_env["client"]
    tok, _, _ = scx_env["make_token"](roles=("TENANT_ADMIN",))
    h = {"Authorization": f"Bearer {tok}"}

    # 1. Stockout SKU (qty 0, safety 10)
    await client.post(
        "/api/v1/scx/inventory/thresholds",
        headers=h,
        json={
            "warehouse_code": "WH-BJ-01",
            "sku_code": "SKU-ZERO",
            "safety_stock_qty": "10",
            "initial_inbound_qty": "0",
        },
    )
    # 2. Below safety stock SKU (qty 5, safety 20)
    await client.post(
        "/api/v1/scx/inventory/thresholds",
        headers=h,
        json={
            "warehouse_code": "WH-BJ-01",
            "sku_code": "SKU-LOW",
            "safety_stock_qty": "20",
            "initial_inbound_qty": "5",
        },
    )
    # 3. Slow-moving SKU (qty 100, safety 10, backdated 120 days)
    await client.post(
        "/api/v1/scx/inventory/thresholds",
        headers=h,
        json={
            "warehouse_code": "WH-BJ-01",
            "sku_code": "SKU-STAGNANT",
            "safety_stock_qty": "10",
            "initial_inbound_qty": "100",
        },
    )
    async with scx_env["session_factory"]() as sess:
        await sess.execute(
            update(InventoryBalance)
            .where(InventoryBalance.sku_code == "SKU-STAGNANT")
            .values(last_movement_at=utcnow() - timedelta(days=120))
        )
        await sess.commit()

    scan_resp = await client.post(
        "/api/v1/scx/alerts/scan",
        headers=h,
        json={"warehouse_code": "WH-BJ-01", "slow_moving_days": 90},
    )
    assert scan_resp.status_code == 201
    scan_data = scan_resp.json()["data"]
    assert scan_data["new_alerts_count"] == 3
    alert_types = {a["alert_type"] for a in scan_data["new_alerts"]}
    assert alert_types == {"STOCKOUT", "BELOW_SAFETY_STOCK", "SLOW_MOVING"}

    # Re-scanning should not duplicate already-OPEN alerts
    rescan_resp = await client.post(
        "/api/v1/scx/alerts/scan",
        headers=h,
        json={"warehouse_code": "WH-BJ-01", "slow_moving_days": 90},
    )
    assert rescan_resp.json()["data"]["new_alerts_count"] == 0

    # Acknowledge & resolve first alert
    alert_id = scan_data["new_alerts"][0]["id"]
    r_ack = await client.patch(f"/api/v1/scx/alerts/{alert_id}", headers=h, json={"status": "RESOLVED"})
    assert r_ack.status_code == 200
    assert r_ack.json()["data"]["status"] == "RESOLVED"
    assert r_ack.json()["data"]["resolved_at"] is not None


@pytest.mark.asyncio
async def test_inventory_reserve_release_and_available_qty_guard(scx_env):
    client = scx_env["client"]
    tok, _, _ = scx_env["make_token"](roles=("SCX_WAREHOUSE_OPERATOR",))
    h = {"Authorization": f"Bearer {tok}"}

    await client.post(
        "/api/v1/scx/inventory/thresholds",
        headers=h,
        json={
            "warehouse_code": "WH-CD-01",
            "sku_code": "MOTOR-X1",
            "safety_stock_qty": "5",
            "initial_inbound_qty": "30",
        },
    )

    # Reserve 20 -> available becomes 10
    r_res = await client.post(
        "/api/v1/scx/inventory/movements",
        headers=h,
        json={
            "warehouse_code": "WH-CD-01",
            "sku_code": "MOTOR-X1",
            "movement_type": "RESERVE",
            "quantity": "20",
            "reference_id": "SO-RES-1",
        },
    )
    assert r_res.status_code == 201
    assert r_res.json()["data"]["balance"]["available_qty"] == "10.000000"

    # Attempting to deduct 15 fails because only 10 is available (20 reserved)
    r_fail = await client.post(
        "/api/v1/scx/inventory/movements",
        headers=h,
        json={
            "warehouse_code": "WH-CD-01",
            "sku_code": "MOTOR-X1",
            "movement_type": "OUTBOUND_DEDUCT",
            "quantity": "15",
            "reference_id": "SO-DED-1",
        },
    )
    assert r_fail.status_code == 409
    assert r_fail.json()["code"] == "SCX_INSUFFICIENT_INVENTORY"

    # Release 10 -> available becomes 20 -> deduct 15 now succeeds
    r_rel = await client.post(
        "/api/v1/scx/inventory/movements",
        headers=h,
        json={
            "warehouse_code": "WH-CD-01",
            "sku_code": "MOTOR-X1",
            "movement_type": "RELEASE",
            "quantity": "10",
            "reference_id": "SO-RES-1",
        },
    )
    assert r_rel.status_code == 201
    assert r_rel.json()["data"]["balance"]["available_qty"] == "20.000000"

    r_ok = await client.post(
        "/api/v1/scx/inventory/movements",
        headers=h,
        json={
            "warehouse_code": "WH-CD-01",
            "sku_code": "MOTOR-X1",
            "movement_type": "OUTBOUND_DEDUCT",
            "quantity": "15",
            "reference_id": "SO-DED-2",
        },
    )
    assert r_ok.status_code == 201
    assert r_ok.json()["data"]["balance"]["on_hand_qty"] == "15.000000"
    assert r_ok.json()["data"]["balance"]["available_qty"] == "5.000000"
