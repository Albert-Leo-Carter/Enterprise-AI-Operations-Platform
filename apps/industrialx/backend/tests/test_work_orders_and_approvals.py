"""Domain 3 tests: Multi-currency spare parts, Group Approval (SHA-256 + SoD 403), and mandatory completion receipt 409."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import json
from uuid import uuid4

import httpx
import pytest

from app.core.config import clear_settings_cache
from app.core.money import CurrencyMismatchError, Money, sum_money_by_currency, to_decimal6
from app.services.approval_client import set_approval_http_transport_for_tests


def test_money_forbids_cross_currency_addition_and_uses_bankers_rounding():
    # ROUND_HALF_EVEN banker's rounding
    assert to_decimal6("10.0000025") == Decimal("10.000002")
    assert to_decimal6("10.0000035") == Decimal("10.000004")

    cny = Money(Decimal("120.50"), "CNY")
    usd = Money(Decimal("45.00"), "USD")
    with pytest.raises(CurrencyMismatchError) as exc_info:
        _ = cny + usd
    assert exc_info.value.status_code == 400
    assert exc_info.value.code == "INDX_CURRENCY_MISMATCH"

    grouped = sum_money_by_currency([cny, Money(Decimal("79.50"), "CNY"), usd])
    assert grouped == {"CNY": Decimal("200.000000"), "USD": Decimal("45.000000")}


@pytest.mark.asyncio
async def test_work_order_multicurrency_group_approval_sod_and_completion_receipt_gate(indx_env, monkeypatch):
    client = indx_env["client"]
    tenant_id = uuid4()
    tok_eng, _, _ = indx_env["make_token"](
        tenant_id=tenant_id,
        roles=("INDX_MAINTENANCE_ENGINEER",),
        email="eng@alpha.eaop",
    )
    tok_dir, _, _ = indx_env["make_token"](
        tenant_id=tenant_id,
        roles=("INDX_PLANT_DIRECTOR",),
        email="director@alpha.eaop",
    )
    eng_headers = {"Authorization": f"Bearer {tok_eng}"}
    dir_headers = {"Authorization": f"Bearer {tok_dir}"}

    # Wire mock Group Approval Center
    dispatched_requests: list[dict] = []
    approval_req_id = str(uuid4())

    async def _approval_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/approvals/requests":
            dispatched_requests.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(201, json={"code": "OK", "data": {"id": approval_req_id}})
        return httpx.Response(404)

    monkeypatch.setenv("APPROVAL_CENTER_BASE_URL", "http://127.0.0.1:8097")
    monkeypatch.setenv("APPROVAL_ALLOWED_HOSTS", "127.0.0.1")
    clear_settings_cache()
    set_approval_http_transport_for_tests(httpx.MockTransport(_approval_handler))

    # 1. Create equipment
    eq = await client.post(
        "/api/v1/indx/equipment",
        json={"equipment_code": "TURB-01", "equipment_name": "Gas Turbine #1"},
        headers=eng_headers,
    )
    assert eq.status_code == 201
    eq_id = eq.json()["data"]["id"]

    # 2. Create high-risk line-stoppage work order with CNY & USD spare parts
    wo_resp = await client.post(
        "/api/v1/indx/work-orders",
        json={
            "equipment_id": eq_id,
            "title": "Main rotor bearing replacement",
            "maintenance_type": "PREDICTIVE",
            "priority": "CRITICAL",
            "requires_line_stoppage": True,
            "estimated_cost": "18500.00",
            "estimated_currency": "CNY",
            "spare_parts": [
                {
                    "part_code": "BRG-6205",
                    "part_name": "Precision Bearing",
                    "quantity": "2",
                    "unit_cost": "1250.500000",
                    "currency": "CNY",
                },
                {
                    "part_code": "SEAL-US9",
                    "part_name": "Imported Ceramic Seal",
                    "quantity": "1",
                    "unit_cost": "420.125000",
                    "currency": "USD",
                },
            ],
        },
        headers=eng_headers,
    )
    assert wo_resp.status_code == 201
    wo = wo_resp.json()["data"]
    wo_id = wo["id"]
    assert wo["requires_group_approval"] is True
    # Multi-currency totals strictly separated by currency
    assert wo["cost_totals_by_currency"] == {"CNY": "2501.000000", "USD": "420.125000"}

    # 3. Submit work order -> dispatches Group Approval Center with canonical SHA-256 snapshot
    sub = await client.post(f"/api/v1/indx/work-orders/{wo_id}/submit", headers=eng_headers)
    assert sub.status_code == 200
    sub_data = sub.json()["data"]
    assert sub_data["status"] == "PENDING_APPROVAL"
    assert sub_data["approval_request_id"] == approval_req_id
    snap_sha = sub_data["approval_snapshot_sha256"]
    assert len(snap_sha) == 64
    assert len(dispatched_requests) == 1
    assert dispatched_requests[0]["expected_snapshot_sha256"] == snap_sha

    # 4. SoD 403: same person (even if TENANT_ADMIN) cannot approve their own work order
    tok_self_admin, _, _ = indx_env["make_token"](
        tenant_id=tenant_id,
        user_id=None,
        roles=("TENANT_ADMIN",),
    )
    # Create a second token with the EXACT SAME user_id as creator/submitter to test SoD
    creator_uid = sub_data["created_by"]
    from uuid import UUID

    tok_same_user, _, _ = indx_env["make_token"](
        tenant_id=tenant_id,
        user_id=UUID(creator_uid),
        roles=("TENANT_ADMIN",),
    )
    sod_fail = await client.post(
        f"/api/v1/indx/work-orders/{wo_id}/approval-decision",
        json={"decision": "APPROVE", "expected_snapshot_sha256": snap_sha, "notes": "Self approve attempt"},
        headers={"Authorization": f"Bearer {tok_same_user}"},
    )
    assert sod_fail.status_code == 403
    assert sod_fail.json()["code"] == "INDX_SOD_VIOLATION"

    # 5. SHA-256 mismatch -> 409 INDX_SNAPSHOT_MISMATCH
    bad_sha = "0" * 64
    sha_fail = await client.post(
        f"/api/v1/indx/work-orders/{wo_id}/approval-decision",
        json={"decision": "APPROVE", "expected_snapshot_sha256": bad_sha, "notes": "Tampered snapshot"},
        headers=dir_headers,
    )
    assert sha_fail.status_code == 409
    assert sha_fail.json()["code"] == "INDX_SNAPSHOT_MISMATCH"

    # 6. Different approver with matching SHA-256 succeeds
    appr = await client.post(
        f"/api/v1/indx/work-orders/{wo_id}/approval-decision",
        json={"decision": "APPROVE", "expected_snapshot_sha256": snap_sha, "notes": "Approved for weekend window"},
        headers=dir_headers,
    )
    assert appr.status_code == 200
    assert appr.json()["data"]["status"] == "APPROVED"

    # 7. Start maintenance work order
    started = await client.post(f"/api/v1/indx/work-orders/{wo_id}/start", headers=eng_headers)
    assert started.status_code == 200
    assert started.json()["data"]["status"] == "IN_PROGRESS"

    # 8. Attempt to CLOSE without completion acceptance receipt -> 409 INDX_COMPLETION_RECEIPT_REQUIRED
    close_blocked = await client.post(
        f"/api/v1/indx/work-orders/{wo_id}/close",
        json={"closure_notes": "Closing without receipt"},
        headers=eng_headers,
    )
    assert close_blocked.status_code == 409
    assert close_blocked.json()["code"] == "INDX_COMPLETION_RECEIPT_REQUIRED"

    # 9. Attach verified completion acceptance receipt, then close succeeds
    receipt_sha = hashlib.sha256(b"QC-PASS-TURB-01-20261230").hexdigest()
    attach = await client.post(
        f"/api/v1/indx/work-orders/{wo_id}/attach-completion-receipt",
        json={
            "receipt_ref": "RCPT-INDX-2026-8891",
            "receipt_sha256": receipt_sha,
            "inspector_notes": "Vibration & thermal tests passed under load",
        },
        headers=eng_headers,
    )
    assert attach.status_code == 200
    assert attach.json()["data"]["completion_receipt_verified"] is True

    closed = await client.post(
        f"/api/v1/indx/work-orders/{wo_id}/close",
        json={"closure_notes": "Returned to production"},
        headers=eng_headers,
    )
    assert closed.status_code == 200
    assert closed.json()["data"]["status"] == "CLOSED"
