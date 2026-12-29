"""Domain 1 tests: Multi-currency Decimal(18,6) credit limits, concurrency anti-overdraw, freeze/revoke blocking & unfreeze SoD."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from app.core.money import CurrencyMismatchError, Money, sum_money_by_currency, to_decimal6


def test_money_forbids_cross_currency_addition_and_uses_bankers_rounding():
    # ROUND_HALF_EVEN check
    assert to_decimal6("10.0000025") == Decimal("10.000002")
    assert to_decimal6("10.0000035") == Decimal("10.000004")

    cny = Money("1000.000000", "CNY")
    usd = Money("500.000000", "USD")
    with pytest.raises(CurrencyMismatchError):
        _ = cny + usd
    with pytest.raises(CurrencyMismatchError):
        _ = cny - usd

    grouped = sum_money_by_currency([cny, usd, Money("250.500000", "CNY")])
    assert grouped == {"CNY": Decimal("1250.500000"), "USD": Decimal("500.000000")}


@pytest.mark.asyncio
async def test_concurrent_credit_drawdown_prevents_over_utilization(finx_env):
    client = finx_env["client"]
    tok, _, _ = finx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # Create a 50.000000 USD credit line
    res = await client.post(
        "/api/v1/finx/credit-limits",
        json={
            "customer_code": "CUST-CONC-01",
            "customer_name": "Concurrent Corp",
            "currency": "USD",
            "credit_limit": "50.000000",
        },
        headers=headers,
    )
    assert res.status_code == 201
    limit_id = res.json()["data"]["id"]

    # Launch 10 concurrent drawdowns of 15.000000 USD each (total demand 150 vs 50 limit)
    # Exactly 3 MUST succeed (45.000000 utilized, 5.000000 available) and 7 MUST fail with 409!
    async def _attempt(i: int):
        return await client.post(
            f"/api/v1/finx/credit-limits/{limit_id}/drawdowns",
            json={"amount": "15.000000", "currency": "USD", "mode": "SUBMIT", "purpose": f"Loan #{i}"},
            headers={**headers, "Idempotency-Key": f"conc-dd-{i}"},
        )

    responses = await asyncio.gather(*[_attempt(i) for i in range(10)])
    succeeded = [r for r in responses if r.status_code == 201]
    rejected = [r for r in responses if r.status_code == 409]

    assert len(succeeded) == 3
    assert len(rejected) == 7
    assert all(r.json()["code"] in {"FINX_CREDIT_LIMIT_EXCEEDED", "FINX_CONFLICT"} for r in rejected)

    final_limit = (await client.get(f"/api/v1/finx/credit-limits/{limit_id}", headers=headers)).json()["data"]
    assert final_limit["utilized_amount"] == "45.000000"
    assert final_limit["available_amount"] == "5.000000"


@pytest.mark.asyncio
async def test_freeze_revoke_blocks_new_drawdowns_and_old_draft_submission_and_unfreeze_sod(finx_env):
    client = finx_env["client"]
    tok_op, tid, _ = finx_env["make_token"](roles=("TENANT_ADMIN",))
    tok_approver, _, _ = finx_env["make_token"](tenant_id=tid, roles=("FINX_RISK_APPROVER",))
    h_op = {"Authorization": f"Bearer {tok_op}"}
    h_app = {"Authorization": f"Bearer {tok_approver}"}

    # Create CNY and EUR credit lines to verify multi-currency grouping
    r_cny = await client.post(
        "/api/v1/finx/credit-limits",
        json={"customer_code": "CUST-FRZ-01", "customer_name": "Freeze Test Ltd", "currency": "CNY", "credit_limit": "100000.000000"},
        headers=h_op,
    )
    assert r_cny.status_code == 201
    limit_id = r_cny.json()["data"]["id"]

    r_eur = await client.post(
        "/api/v1/finx/credit-limits",
        json={"customer_code": "CUST-FRZ-01", "customer_name": "Freeze Test Ltd", "currency": "EUR", "credit_limit": "20000.000000"},
        headers=h_op,
    )
    assert r_eur.status_code == 201

    list_res = await client.get("/api/v1/finx/credit-limits", headers=h_op)
    assert list_res.status_code == 200
    totals = list_res.json()["data"]["totals_by_currency"]
    assert totals["CNY"]["credit_limit"] == "100000.000000"
    assert totals["EUR"]["credit_limit"] == "20000.000000"

    # 1. Create a DRAFT drawdown BEFORE freezing
    draft_res = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/drawdowns",
        json={"amount": "10000.000000", "currency": "CNY", "mode": "DRAFT", "purpose": "Pre-freeze draft"},
        headers={**h_op, "Idempotency-Key": "draft-pre-freeze-1"},
    )
    assert draft_res.status_code == 201
    draft_id = draft_res.json()["data"]["id"]
    assert draft_res.json()["data"]["status"] == "DRAFT"

    # 2. Freeze the credit limit
    frz_res = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/status",
        json={"action": "FREEZE", "reason": "Suspected overdue default"},
        headers=h_op,
    )
    assert frz_res.status_code == 200
    assert frz_res.json()["data"]["status"] == "FROZEN"

    # 3. New drawdown MUST be blocked with 409 FINX_CREDIT_LINE_BLOCKED
    new_dd = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/drawdowns",
        json={"amount": "5000.000000", "currency": "CNY", "mode": "SUBMIT"},
        headers={**h_op, "Idempotency-Key": "new-dd-after-freeze"},
    )
    assert new_dd.status_code == 409
    assert new_dd.json()["code"] == "FINX_CREDIT_LINE_BLOCKED"

    # 4. Submitting the OLD DRAFT drawdown MUST also be blocked with 409 FINX_CREDIT_LINE_BLOCKED
    old_draft_submit = await client.post(f"/api/v1/finx/credit-limits/drawdowns/{draft_id}/submit", headers=h_op)
    assert old_draft_submit.status_code == 409
    assert old_draft_submit.json()["code"] == "FINX_CREDIT_LINE_BLOCKED"

    # 5. Request unfreeze -> generates SHA-256 snapshot
    unfrz_req = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/status",
        json={"action": "REQUEST_UNFREEZE", "reason": "Overdue settled with bank confirmation"},
        headers=h_op,
    )
    assert unfrz_req.status_code == 200
    snap_sha = unfrz_req.json()["data"]["approval_snapshot_sha256"]
    assert len(snap_sha) == 64

    # 6. Same user attempting to approve unfreeze -> 403 FINX_SOD_VIOLATION
    sod_fail = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/unfreeze-approve",
        json={"decision": "APPROVE", "expected_snapshot_sha256": snap_sha},
        headers=h_op,
    )
    assert sod_fail.status_code == 403
    assert sod_fail.json()["code"] == "FINX_SOD_VIOLATION"

    # 7. Different approver with wrong SHA-256 -> 409 FINX_SNAPSHOT_MISMATCH
    sha_fail = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/unfreeze-approve",
        json={"decision": "APPROVE", "expected_snapshot_sha256": "0" * 64},
        headers=h_app,
    )
    assert sha_fail.status_code == 409
    assert sha_fail.json()["code"] == "FINX_SNAPSHOT_MISMATCH"

    # 8. Different approver with exact SHA-256 -> ACTIVE again
    ok_unfrz = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/unfreeze-approve",
        json={"decision": "APPROVE", "expected_snapshot_sha256": snap_sha, "comment": "Cleared"},
        headers=h_app,
    )
    assert ok_unfrz.status_code == 200
    assert ok_unfrz.json()["data"]["status"] == "ACTIVE"

    # 9. Revoke is terminal
    rev_res = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/status",
        json={"action": "REVOKE", "reason": "Permanent credit termination"},
        headers=h_op,
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["data"]["status"] == "REVOKED"

    # Cannot transition out of REVOKED
    rev_again = await client.post(
        f"/api/v1/finx/credit-limits/{limit_id}/status",
        json={"action": "REQUEST_UNFREEZE", "reason": "Try revive"},
        headers=h_op,
    )
    assert rev_again.status_code == 409
    assert rev_again.json()["code"] == "FINX_INVALID_STATE_TRANSITION"
