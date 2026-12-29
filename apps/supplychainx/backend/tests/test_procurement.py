"""Tests for Domain 2: Multi-Currency Decimal(18,6), Idempotency, Approval SHA-256 + SoD, and 3-Way Match."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from app.core.config import clear_settings_cache
from app.core.money import CurrencyMismatchError, Money, sum_money_by_currency
from app.services.procurement_service import set_approval_http_transport_for_tests


def test_money_forbids_cross_currency_addition():
    cny = Money(Decimal("100.123456"), "CNY")
    usd = Money(Decimal("50.000000"), "USD")
    with pytest.raises(CurrencyMismatchError):
        _ = cny + usd
    with pytest.raises(CurrencyMismatchError):
        _ = cny - usd

    grouped = sum_money_by_currency([cny, usd, Money(Decimal("0.876544"), "CNY")])
    assert grouped == {"CNY": Decimal("101.000000"), "USD": Decimal("50.000000")}


@pytest.mark.asyncio
async def test_multi_currency_po_idempotency_approval_sod_and_three_way_match(scx_env, monkeypatch):
    client = scx_env["client"]
    buyer_tok, tid, _ = scx_env["make_token"](roles=("SCX_BUYER",), email="buyer@alpha.eaop")
    approver_tok, _, _ = scx_env["make_token"](
        tenant_id=tid, roles=("SCX_PROCUREMENT_MANAGER",), email="approver@alpha.eaop"
    )
    h_buyer = {"Authorization": f"Bearer {buyer_tok}"}
    h_approver = {"Authorization": f"Bearer {approver_tok}"}

    # Create active supplier
    sup_resp = await client.post(
        "/api/v1/scx/suppliers",
        headers=h_buyer,
        json={"supplier_code": "SUP-GLOBAL", "name": "Global Parts Corp", "default_currency": "USD"},
    )
    assert sup_resp.status_code == 201
    sup_id = sup_resp.json()["data"]["id"]

    # 1. Cross-currency PO line strictly rejected (400 SCX_CURRENCY_MISMATCH)
    r_bad_ccy = await client.post(
        "/api/v1/scx/purchase-orders",
        headers={**h_buyer, "Idempotency-Key": "idemp-bad-ccy"},
        json={
            "po_number": "PO-BAD-CCY",
            "supplier_id": sup_id,
            "currency": "USD",
            "lines": [
                {
                    "sku_code": "SKU-1",
                    "item_name": "Sensor",
                    "currency": "CNY",
                    "ordered_qty": "10",
                    "unit_price": "100",
                }
            ],
        },
    )
    assert r_bad_ccy.status_code == 400
    assert r_bad_ccy.json()["code"] == "SCX_CURRENCY_MISMATCH"

    # 2. High-value USD PO (>= 10,000 USD) triggers Approval Center contract dispatch
    dispatched_requests: list[dict] = []
    ext_appr_id = uuid4()

    async def _mock_approval(request: httpx.Request) -> httpx.Response:
        dispatched_requests.append(request.read().decode("utf-8"))
        return httpx.Response(201, json={"code": "OK", "data": {"id": str(ext_appr_id)}})

    monkeypatch.setenv("APPROVAL_CENTER_BASE_URL", "http://127.0.0.1:8097")
    clear_settings_cache()
    set_approval_http_transport_for_tests(httpx.MockTransport(_mock_approval))

    po_payload = {
        "po_number": "PO-USD-001",
        "supplier_id": sup_id,
        "currency": "USD",
        "submit_immediately": True,
        "lines": [
            {
                "sku_code": "GPU-MOD-1",
                "item_name": "Industrial Compute Module",
                "ordered_qty": "10.000000",
                "unit_price": "1234.567890",
                "tax_rate": "0.130000",
            }
        ],
    }
    r_po1 = await client.post(
        "/api/v1/scx/purchase-orders",
        headers={**h_buyer, "Idempotency-Key": "idemp-usd-001"},
        json=po_payload,
    )
    assert r_po1.status_code == 201
    po1 = r_po1.json()["data"]
    assert po1["currency"] == "USD"
    # 10 * 1234.567890 = 12345.678900; tax 13% = 1604.938257; total = 13950.617157
    assert po1["subtotal_amount"] == "12345.678900"
    assert po1["tax_amount"] == "1604.938257"
    assert po1["total_amount"] == "13950.617157"
    assert po1["requires_approval"] is True
    assert po1["status"] == "PENDING_APPROVAL"
    assert po1["approval_request_id"] == str(ext_appr_id)
    assert len(dispatched_requests) == 1

    # 3. Idempotency-Key replay with same payload returns exact same PO (no duplicate!)
    r_replay = await client.post(
        "/api/v1/scx/purchase-orders",
        headers={**h_buyer, "Idempotency-Key": "idemp-usd-001"},
        json=po_payload,
    )
    assert r_replay.status_code == 201
    assert r_replay.json()["data"]["id"] == po1["id"]

    # Idempotency-Key reuse with different payload -> 409 SCX_IDEMPOTENCY_CONFLICT
    r_conflict = await client.post(
        "/api/v1/scx/purchase-orders",
        headers={**h_buyer, "Idempotency-Key": "idemp-usd-001"},
        json={**po_payload, "notes": "mutated"},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["code"] == "SCX_IDEMPOTENCY_CONFLICT"

    # 4. Also create a small CNY PO (auto-approved) to verify grouped multi-currency summary
    r_po_cny = await client.post(
        "/api/v1/scx/purchase-orders",
        headers={**h_buyer, "Idempotency-Key": "idemp-cny-001"},
        json={
            "po_number": "PO-CNY-001",
            "supplier_id": sup_id,
            "currency": "CNY",
            "submit_immediately": True,
            "lines": [
                {
                    "sku_code": "CABLE-01",
                    "item_name": "Shielded Cable",
                    "ordered_qty": "20",
                    "unit_price": "50.00",
                    "tax_rate": "0.06",
                }
            ],
        },
    )
    assert r_po_cny.status_code == 201
    assert r_po_cny.json()["data"]["status"] == "APPROVED"

    r_list = await client.get("/api/v1/scx/purchase-orders", headers=h_buyer)
    assert r_list.status_code == 200
    totals = r_list.json()["data"]["totals_by_currency"]
    assert totals == {"CNY": "1060.000000", "USD": "13950.617157"}

    # 5. SoD check: creator cannot approve own high-value PO (even if admin/approver)
    buyer_admin_tok, _, _ = scx_env["make_token"](
        tenant_id=tid, user_id=po1["created_by"], roles=("TENANT_ADMIN",), email="buyer@alpha.eaop"
    )
    r_sod = await client.post(
        f"/api/v1/scx/purchase-orders/{po1['id']}/approval-decision",
        headers={"Authorization": f"Bearer {buyer_admin_tok}"},
        json={"action": "APPROVE", "snapshot_sha256": po1["approval_snapshot_sha256"]},
    )
    assert r_sod.status_code == 403
    assert r_sod.json()["code"] == "SCX_SOD_VIOLATION"

    # 6. SHA-256 snapshot mismatch check -> 409 SCX_SNAPSHOT_MISMATCH
    r_bad_hash = await client.post(
        f"/api/v1/scx/purchase-orders/{po1['id']}/approval-decision",
        headers=h_approver,
        json={"action": "APPROVE", "snapshot_sha256": "0" * 64},
    )
    assert r_bad_hash.status_code == 409
    assert r_bad_hash.json()["code"] == "SCX_SNAPSHOT_MISMATCH"

    # 7. Valid SoD approver with matching SHA-256 approves PO
    r_ok_appr = await client.post(
        f"/api/v1/scx/purchase-orders/{po1['id']}/approval-decision",
        headers=h_approver,
        json={"action": "APPROVE", "snapshot_sha256": po1["approval_snapshot_sha256"], "comment": "Approved"},
    )
    assert r_ok_appr.status_code == 200
    assert r_ok_appr.json()["data"]["status"] == "APPROVED"

    # 8. 3-Way Match Receipt tests
    po_line_id = po1["lines"][0]["id"]

    # 8a. Over-receipt quantity (> 10) -> 409 SCX_THREE_WAY_MATCH_FAILED
    r_over = await client.post(
        "/api/v1/scx/receipts",
        headers=h_buyer,
        json={
            "receipt_number": "RCV-OVER",
            "po_id": po1["id"],
            "warehouse_code": "WH-SH-01",
            "currency": "USD",
            "invoice_number": "INV-OVER",
            "invoice_amount": "20000.000000",
            "lines": [{"po_line_id": po_line_id, "received_qty": "11.000000"}],
        },
    )
    assert r_over.status_code == 409
    assert r_over.json()["code"] == "SCX_THREE_WAY_MATCH_FAILED"

    # 8b. Invoice amount variance (> tolerance 0.01) -> recorded as AMOUNT_VARIANCE, inventory NOT posted
    r_var = await client.post(
        "/api/v1/scx/receipts",
        headers=h_buyer,
        json={
            "receipt_number": "RCV-VAR-1",
            "po_id": po1["id"],
            "warehouse_code": "WH-SH-01",
            "currency": "USD",
            "invoice_number": "INV-VAR-1",
            "invoice_amount": "7000.000000",  # Expected for qty 5: 6975.308579
            "lines": [{"po_line_id": po_line_id, "received_qty": "5.000000"}],
        },
    )
    assert r_var.status_code == 201
    assert r_var.json()["data"]["match_status"] == "AMOUNT_VARIANCE"
    assert r_var.json()["data"]["match_details_json"]["inventory_posted"] is False

    # 8c. Exact 3-way match for full qty 10 -> MATCHED, PO becomes RECEIVED, inventory credited!
    r_match = await client.post(
        "/api/v1/scx/receipts",
        headers=h_buyer,
        json={
            "receipt_number": "RCV-OK-1",
            "po_id": po1["id"],
            "warehouse_code": "WH-SH-01",
            "currency": "USD",
            "invoice_number": "INV-OK-1",
            "invoice_amount": "13950.617157",
            "lines": [{"po_line_id": po_line_id, "received_qty": "10.000000"}],
        },
    )
    assert r_match.status_code == 201
    assert r_match.json()["data"]["match_status"] == "MATCHED"
    assert r_match.json()["data"]["variance_amount"] == "0.000000"

    r_po_after = await client.get(f"/api/v1/scx/purchase-orders/{po1['id']}", headers=h_buyer)
    assert r_po_after.json()["data"]["status"] == "RECEIVED"

    r_inv = await client.get("/api/v1/scx/inventory?warehouse_code=WH-SH-01", headers=h_buyer)
    assert len(r_inv.json()["data"]) == 1
    assert r_inv.json()["data"][0]["on_hand_qty"] == "10.000000"
