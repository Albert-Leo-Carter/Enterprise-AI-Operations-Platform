"""Domain 3 tests: Mandatory receipt verification before case close (409), Group Approval SHA-256 & SoD (403)."""

from __future__ import annotations

import json
from uuid import uuid4

import httpx
import pytest

from app.core.config import clear_settings_cache
from app.services.approval_client import set_approval_http_transport_for_tests


@pytest.mark.asyncio
async def test_case_forbids_close_without_receipt_and_enforces_group_approval_sod(finx_env, monkeypatch):
    client = finx_env["client"]
    tok_op, tid, _ = finx_env["make_token"](roles=("TENANT_ADMIN",))
    tok_approver, _, _ = finx_env["make_token"](tenant_id=tid, roles=("FINX_RISK_APPROVER",))
    h_op = {"Authorization": f"Bearer {tok_op}"}
    h_app = {"Authorization": f"Bearer {tok_approver}"}

    # Configure mock Group Approval Center
    captured_approval_reqs: list[dict] = []
    mock_approval_id = str(uuid4())

    async def _approval_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/approvals/requests":
            captured_approval_reqs.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(201, json={"code": "OK", "data": {"id": mock_approval_id}})
        return httpx.Response(404)

    monkeypatch.setenv("APPROVAL_CENTER_BASE_URL", "http://eaop-workflow-api:8097")
    monkeypatch.setenv("APPROVAL_ALLOWED_HOSTS", "127.0.0.1,eaop-workflow-api")
    clear_settings_cache()
    set_approval_http_transport_for_tests(httpx.MockTransport(_approval_handler))

    # 1. Trigger a BLOCK evaluation to auto-open a RiskCase
    await client.post(
        "/api/v1/finx/risk-rules/blacklist",
        json={"entity_type": "COUNTERPARTY", "entity_value": "HIGH-RISK-CP", "reason": "Sanctioned"},
        headers=h_op,
    )
    ev = await client.post(
        "/api/v1/finx/transactions/evaluate",
        json={
            "transaction_ref": "TXN-CASE-01",
            "customer_code": "CUST-CASE-01",
            "counterparty_code": "HIGH-RISK-CP",
            "currency": "USD",
            "amount": "25000.000000",
        },
        headers={**h_op, "Idempotency-Key": "idemp-case-01"},
    )
    assert ev.status_code == 201
    case_id = ev.json()["data"]["case_id"]
    assert case_id is not None

    # 2. Attempting to close WITHOUT verified receipt -> MUST fail with 409 FINX_RECEIPT_REQUIRED
    close_no_receipt = await client.post(
        f"/api/v1/finx/cases/{case_id}/close",
        json={"disposition_action": "BLOCK_CONFIRMED", "resolution_notes": "Trying to close without receipt"},
        headers=h_op,
    )
    assert close_no_receipt.status_code == 409
    assert close_no_receipt.json()["code"] == "FINX_RECEIPT_REQUIRED"

    # 3. Request high-risk OVERRIDE_RELEASE -> calls Group Approval Center with SHA-256 snapshot
    rel_req = await client.post(
        f"/api/v1/finx/cases/{case_id}/request-release",
        json={"justification": "Verified false positive with Treasury SWIFT proof"},
        headers=h_op,
    )
    assert rel_req.status_code == 200
    rel_data = rel_req.json()["data"]
    assert rel_data["status"] == "PENDING_APPROVAL"
    assert rel_data["approval_request_id"] == mock_approval_id
    snap_sha = rel_data["approval_snapshot_sha256"]
    assert len(snap_sha) == 64
    assert len(captured_approval_reqs) == 1
    assert captured_approval_reqs[0]["expected_snapshot_sha256"] == snap_sha

    # 4. SoD check: submitter attempting to approve own release -> 403 FINX_SOD_VIOLATION
    sod_err = await client.post(
        f"/api/v1/finx/cases/{case_id}/approval-decision",
        json={"decision": "APPROVE", "expected_snapshot_sha256": snap_sha},
        headers=h_op,
    )
    assert sod_err.status_code == 403
    assert sod_err.json()["code"] == "FINX_SOD_VIOLATION"

    # 5. Tampered SHA-256 by different approver -> 409 FINX_SNAPSHOT_MISMATCH
    sha_err = await client.post(
        f"/api/v1/finx/cases/{case_id}/approval-decision",
        json={"decision": "APPROVE", "expected_snapshot_sha256": "a" * 64},
        headers=h_app,
    )
    assert sha_err.status_code == 409
    assert sha_err.json()["code"] == "FINX_SNAPSHOT_MISMATCH"

    # 6. Valid approval by different approver -> APPROVED_RELEASE
    ok_app = await client.post(
        f"/api/v1/finx/cases/{case_id}/approval-decision",
        json={"decision": "APPROVE", "expected_snapshot_sha256": snap_sha, "comment": "Approved by Risk Director"},
        headers=h_app,
    )
    assert ok_app.status_code == 200
    assert ok_app.json()["data"]["status"] == "APPROVED_RELEASE"

    # 7. Attach mismatched receipt amount -> 409 FINX_RECEIPT_MISMATCH
    bad_rcpt = await client.post(
        f"/api/v1/finx/cases/{case_id}/attach-receipt",
        json={
            "receipt_type": "RELEASE_APPROVAL_RECEIPT",
            "receipt_reference": "RCPT-BAD-001",
            "receipt_currency": "USD",
            "receipt_amount": "100.000000",
            "issuer_system": "CORE-BANKING",
            "receipt_sha256": "b" * 64,
        },
        headers=h_op,
    )
    assert bad_rcpt.status_code == 409
    assert bad_rcpt.json()["code"] == "FINX_RECEIPT_MISMATCH"

    # 8. Attach valid verified receipt -> allows closing the case & auto-resolves alert
    ok_rcpt = await client.post(
        f"/api/v1/finx/cases/{case_id}/attach-receipt",
        json={
            "receipt_type": "RELEASE_APPROVAL_RECEIPT",
            "receipt_reference": "RCPT-20261230-001",
            "receipt_currency": "USD",
            "receipt_amount": "25000.000000",
            "issuer_system": "CORE-BANKING",
            "receipt_sha256": "c" * 64,
        },
        headers=h_op,
    )
    assert ok_rcpt.status_code == 200
    assert ok_rcpt.json()["data"]["receipt_verified"] is True

    closed = await client.post(
        f"/api/v1/finx/cases/{case_id}/close",
        json={"disposition_action": "OVERRIDE_RELEASE", "resolution_notes": "Released with dual sign-off & receipt"},
        headers=h_op,
    )
    assert closed.status_code == 200
    assert closed.json()["data"]["status"] == "CLOSED"

    alerts = (await client.get("/api/v1/finx/alerts", headers=h_op)).json()["data"]
    assert alerts[0]["status"] == "RESOLVED"
