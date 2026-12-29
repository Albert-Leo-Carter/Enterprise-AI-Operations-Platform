"""Unit & security tests for EAOP Group Multi-Level Approval Center (`platform/approval/`).

Covers:
- Amount-tiered multi-currency routing (Decimal(18, 6), zero cross-currency fallback)
- Multi-level SERIAL + COUNTERSIGN (会签) with distinct reviewer enforcement
- Mandatory Dual-Person SoD (reviewed_by != requested_by -> 403)
- SHA-256 business snapshot tamper-proof verification (-> 409)
- Delegation / transfer anti-privilege-escalation (-> 403)
- SSRF blocking (-> 403) + post-commit HMAC-SHA256 signed webhook dispatch
- Deterministic Idempotency-Key deduplication
"""

from __future__ import annotations

from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import update

from approval_engine.models import ApprRequest
from approval_engine.service import set_webhook_transport_for_tests
from approval_engine.webhook import sign_webhook_payload


@pytest.mark.asyncio
async def test_amount_tiered_multicurrency_serial_countersign_sod_and_snapshot(wf_env):
    client = wf_env["client"]
    mint = wf_env["mint"]
    engine = wf_env["engine"]

    tenant_id = uuid4()
    requester_id = uuid4()
    l1_approver_id = uuid4()
    dir1_id = uuid4()
    dir2_id = uuid4()

    req_hdr = {
        "Authorization": f"Bearer {mint(tenant_id=tenant_id, user_id=requester_id, roles=['TENANT_ADMIN', 'FINANCE_APPROVER'])}"
    }
    l1_hdr = {
        "Authorization": f"Bearer {mint(tenant_id=tenant_id, user_id=l1_approver_id, roles=['FINANCE_APPROVER'])}"
    }
    dir1_hdr = {
        "Authorization": f"Bearer {mint(tenant_id=tenant_id, user_id=dir1_id, roles=['FINANCE_DIRECTOR'])}"
    }
    dir2_hdr = {
        "Authorization": f"Bearer {mint(tenant_id=tenant_id, user_id=dir2_id, roles=['FINANCE_DIRECTOR'])}"
    }

    # 1. Create multi-currency tiered template (CNY + USD)
    tpl_resp = await client.post(
        "/api/v1/approvals/templates",
        headers=req_hdr,
        json={
            "template_code": "rx-settlement-tiered",
            "name": "ReconcileX Multi-Currency Tiered Settlement",
            "source_app": "reconcilex",
            "require_sod": True,
            "require_snapshot_hash": True,
            "currency_tiers": {
                "CNY": [
                    {
                        "tier_code": "CNY_L1",
                        "min_amount": "0.000000",
                        "max_amount": "10000.000000",
                        "stages": [
                            {
                                "stage_order": 1,
                                "name": "L1 Finance Review",
                                "mode": "SERIAL",
                                "required_approvals": 1,
                                "approver_roles": ["FINANCE_APPROVER"],
                            }
                        ],
                    },
                    {
                        "tier_code": "CNY_L2",
                        "min_amount": "10000.000000",
                        "max_amount": None,
                        "stages": [
                            {
                                "stage_order": 1,
                                "name": "L1 Finance Review",
                                "mode": "SERIAL",
                                "required_approvals": 1,
                                "approver_roles": ["FINANCE_APPROVER"],
                            },
                            {
                                "stage_order": 2,
                                "name": "L2 Dual Director Countersign",
                                "mode": "COUNTERSIGN",
                                "required_approvals": 2,
                                "approver_roles": ["FINANCE_DIRECTOR"],
                            },
                        ],
                    },
                ],
                "USD": [
                    {
                        "tier_code": "USD_L1",
                        "min_amount": "0.000000",
                        "max_amount": "2000.000000",
                        "stages": [
                            {
                                "stage_order": 1,
                                "name": "USD L1 Review",
                                "mode": "SERIAL",
                                "required_approvals": 1,
                                "approver_roles": ["FINANCE_APPROVER"],
                            }
                        ],
                    }
                ],
            },
        },
    )
    assert tpl_resp.status_code == 201

    # 2. Unconfigured currency EUR -> 422 Fail-Closed (no cross-currency mixing!)
    eur_resp = await client.post(
        "/api/v1/approvals/requests",
        headers=req_hdr,
        json={
            "template_code": "rx-settlement-tiered",
            "business_key": "EUR-001",
            "title": "EUR settlement",
            "amount": "500.000000",
            "currency": "EUR",
            "snapshot_payload": {"order_no": "EUR-001", "amount": "500.000000"},
        },
    )
    assert eur_resp.status_code == 422

    # 3. CNY 5000.123456 -> matches CNY_L1 (1 stage)
    l1_req = await client.post(
        "/api/v1/approvals/requests",
        headers={**req_hdr, "Idempotency-Key": "appr-cny-l1-01"},
        json={
            "template_code": "rx-settlement-tiered",
            "business_key": "CNY-L1-01",
            "title": "Small CNY settlement",
            "amount": "5000.123456",
            "currency": "CNY",
            "snapshot_payload": {"order_no": "CNY-L1-01", "amount": "5000.123456"},
        },
    )
    assert l1_req.status_code == 201
    l1_data = l1_req.json()["data"]
    assert l1_data["matched_tier_code"] == "CNY_L1"
    assert l1_data["total_stages"] == 1
    assert l1_data["amount"] == "5000.123456"

    # Idempotency replay
    l1_replay = await client.post(
        "/api/v1/approvals/requests",
        headers={**req_hdr, "Idempotency-Key": "appr-cny-l1-01"},
        json={
            "template_code": "rx-settlement-tiered",
            "business_key": "CNY-L1-01",
            "title": "Small CNY settlement",
            "amount": "5000.123456",
            "currency": "CNY",
            "snapshot_payload": {"order_no": "CNY-L1-01", "amount": "5000.123456"},
        },
    )
    assert l1_replay.status_code == 201
    assert l1_replay.json()["data"]["id"] == l1_data["id"]
    assert l1_replay.json()["data"]["idempotent_replay"] is True

    # 4. CNY 50000.000000 -> matches CNY_L2 (2 stages: SERIAL + COUNTERSIGN x2)
    l2_req = await client.post(
        "/api/v1/approvals/requests",
        headers=req_hdr,
        json={
            "template_code": "rx-settlement-tiered",
            "business_key": "CNY-L2-01",
            "title": "Large CNY settlement",
            "amount": "50000.000000",
            "currency": "CNY",
            "snapshot_payload": {"order_no": "CNY-L2-01", "amount": "50000.000000", "currency": "CNY"},
        },
    )
    assert l2_req.status_code == 201
    l2_data = l2_req.json()["data"]
    l2_id = l2_data["id"]
    l2_sha = l2_data["snapshot_sha256"]
    assert l2_data["matched_tier_code"] == "CNY_L2"
    assert l2_data["total_stages"] == 2

    # 5. SoD self-review blocked with 403 Forbidden (even though requester has TENANT_ADMIN + FINANCE_APPROVER!)
    self_approve = await client.post(
        f"/api/v1/approvals/requests/{l2_id}/decisions",
        headers=req_hdr,
        json={"action": "APPROVE", "snapshot_sha256": l2_sha, "comment": "Self approve attempt"},
    )
    assert self_approve.status_code == 403
    assert self_approve.json()["code"] == "EAOP_WF_SOD_VIOLATION"

    # 6. SHA-256 snapshot tamper check: wrong hash -> 409 Conflict
    bad_hash = await client.post(
        f"/api/v1/approvals/requests/{l2_id}/decisions",
        headers=l1_hdr,
        json={"action": "APPROVE", "snapshot_sha256": "0" * 64, "comment": "Tampered hash"},
    )
    assert bad_hash.status_code == 409
    assert bad_hash.json()["code"] == "EAOP_WF_SNAPSHOT_TAMPERED"

    # 7. Stage 1 approved by L1 approver -> advances to Stage 2 (COUNTERSIGN)
    s1 = await client.post(
        f"/api/v1/approvals/requests/{l2_id}/decisions",
        headers=l1_hdr,
        json={"action": "APPROVE", "snapshot_sha256": l2_sha, "comment": "L1 OK"},
    )
    assert s1.status_code == 200
    assert s1.json()["data"]["status"] == "PENDING"
    assert s1.json()["data"]["current_stage_order"] == 2

    # 8. Stage 2 COUNTERSIGN: Director 1 approves (1/2) -> still PENDING
    s2_1 = await client.post(
        f"/api/v1/approvals/requests/{l2_id}/decisions",
        headers=dir1_hdr,
        json={"action": "APPROVE", "snapshot_sha256": l2_sha, "comment": "Dir1 OK"},
    )
    assert s2_1.status_code == 200
    assert s2_1.json()["data"]["status"] == "PENDING"

    # Duplicate vote by Director 1 -> 409 Conflict
    s2_dup = await client.post(
        f"/api/v1/approvals/requests/{l2_id}/decisions",
        headers=dir1_hdr,
        json={"action": "APPROVE", "snapshot_sha256": l2_sha, "comment": "Dir1 duplicate"},
    )
    assert s2_dup.status_code == 409

    # Director 2 approves (2/2) -> APPROVED!
    s2_2 = await client.post(
        f"/api/v1/approvals/requests/{l2_id}/decisions",
        headers=dir2_hdr,
        json={"action": "APPROVE", "snapshot_sha256": l2_sha, "comment": "Dir2 OK"},
    )
    assert s2_2.status_code == 200
    assert s2_2.json()["data"]["status"] == "APPROVED"
    assert len(s2_2.json()["data"]["decisions"]) == 3

    # 9. Simulated DB storage tampering on L1 request -> rejected with 409 SNAPSHOT_TAMPERED
    async with engine.begin() as conn:
        await conn.execute(
            update(ApprRequest)
            .where(ApprRequest.id == UUID(l1_data["id"]))
            .values(snapshot_payload_json={"order_no": "CNY-L1-01", "amount": "9999999.000000"})
        )
    tampered_db = await client.post(
        f"/api/v1/approvals/requests/{l1_data['id']}/decisions",
        headers=l1_hdr,
        json={"action": "APPROVE", "snapshot_sha256": l1_data["snapshot_sha256"]},
    )
    assert tampered_db.status_code == 409
    assert tampered_db.json()["code"] == "EAOP_WF_SNAPSHOT_TAMPERED"


@pytest.mark.asyncio
async def test_delegation_anti_privilege_escalation_and_ssrf_signed_webhook(wf_env):
    client = wf_env["client"]
    mint = wf_env["mint"]

    tenant_id = uuid4()
    requester_id = uuid4()
    approver_a = uuid4()
    approver_b = uuid4()
    low_priv_user = uuid4()

    req_hdr = {"Authorization": f"Bearer {mint(tenant_id=tenant_id, user_id=requester_id, roles=['TENANT_ADMIN'])}"}
    appr_a_hdr = {
        "Authorization": f"Bearer {mint(tenant_id=tenant_id, user_id=approver_a, roles=['FINANCE_APPROVER'])}"
    }
    appr_b_hdr = {
        "Authorization": f"Bearer {mint(tenant_id=tenant_id, user_id=approver_b, roles=['FINANCE_APPROVER'])}"
    }

    # 1. SSRF URLs blocked on template creation (loopback, metadata, private IP, .internal)
    for bad_url in (
        "http://127.0.0.1:8080/callback",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal-hook",
        "http://reconcilex.internal/hook",
    ):
        ssrf_resp = await client.post(
            "/api/v1/approvals/templates",
            headers=req_hdr,
            json={
                "template_code": f"ssrf-bad-{uuid4().hex[:6]}",
                "name": "Bad SSRF Template",
                "callback_url": bad_url,
                "default_stages": [
                    {
                        "stage_order": 1,
                        "name": "L1",
                        "mode": "SERIAL",
                        "required_approvals": 1,
                        "approver_roles": ["FINANCE_APPROVER"],
                    }
                ],
            },
        )
        assert ssrf_resp.status_code == 403, f"Expected 403 SSRF block for {bad_url}"
        assert ssrf_resp.json()["code"] == "EAOP_WF_SSRF_BLOCKED"

    # 2. Valid public webhook URL + capture HMAC-SHA256 signature
    captured_webhooks: list[httpx.Request] = []

    def _webhook_handler(request: httpx.Request) -> httpx.Response:
        captured_webhooks.append(request)
        return httpx.Response(200, json={"received": True})

    set_webhook_transport_for_tests(httpx.MockTransport(_webhook_handler))

    tpl_ok = await client.post(
        "/api/v1/approvals/templates",
        headers=req_hdr,
        json={
            "template_code": "iam-role-change",
            "name": "IAM Role Change Approval",
            "source_app": "iam",
            "callback_url": "https://hooks.example.com/eaop/approval-cb",
            "default_stages": [
                {
                    "stage_order": 1,
                    "name": "Finance/IAM Approver",
                    "mode": "SERIAL",
                    "required_approvals": 1,
                    "approver_roles": ["FINANCE_APPROVER", "FINANCE_DIRECTOR"],
                }
            ],
        },
    )
    assert tpl_ok.status_code == 201

    req_created = await client.post(
        "/api/v1/approvals/requests",
        headers=req_hdr,
        json={
            "template_code": "iam-role-change",
            "business_key": "IAM-CHG-001",
            "title": "Grant CFO Role",
            "snapshot_payload": {"target_user": "alice", "role": "CFO"},
        },
    )
    assert req_created.status_code == 201
    appr_id = req_created.json()["data"]["id"]
    snap_sha = req_created.json()["data"]["snapshot_sha256"]

    # 3. Delegation anti-privilege-escalation checks:
    # (a) Cannot delegate back to requester (SoD)
    del_sod = await client.post(
        f"/api/v1/approvals/requests/{appr_id}/delegate",
        headers=appr_a_hdr,
        json={
            "delegate_to_user_id": str(requester_id),
            "delegate_to_roles": ["FINANCE_APPROVER"],
            "reason": "Back to requester",
        },
    )
    assert del_sod.status_code == 403
    assert del_sod.json()["code"] == "EAOP_WF_SOD_VIOLATION"

    # (b) Cannot delegate to user lacking authorized stage role
    del_low = await client.post(
        f"/api/v1/approvals/requests/{appr_id}/delegate",
        headers=appr_a_hdr,
        json={
            "delegate_to_user_id": str(low_priv_user),
            "delegate_to_roles": ["BUSINESS_OPERATOR"],
            "reason": "Unauthorized delegate",
        },
    )
    assert del_low.status_code == 403
    assert del_low.json()["code"] == "EAOP_WF_DELEGATION_PRIVILEGE_ESCALATION"

    # (c) Cannot escalate to FINANCE_DIRECTOR when delegator only holds FINANCE_APPROVER
    del_esc = await client.post(
        f"/api/v1/approvals/requests/{appr_id}/delegate",
        headers=appr_a_hdr,
        json={
            "delegate_to_user_id": str(approver_b),
            "delegate_to_roles": ["FINANCE_DIRECTOR"],
            "reason": "Escalate role",
        },
    )
    assert del_esc.status_code == 403
    assert del_esc.json()["code"] == "EAOP_WF_DELEGATION_PRIVILEGE_ESCALATION"

    # (d) Valid peer delegation (FINANCE_APPROVER -> FINANCE_APPROVER)
    del_ok = await client.post(
        f"/api/v1/approvals/requests/{appr_id}/delegate",
        headers=appr_a_hdr,
        json={
            "delegate_to_user_id": str(approver_b),
            "delegate_to_roles": ["FINANCE_APPROVER"],
            "reason": "Out of office peer handoff",
        },
    )
    assert del_ok.status_code == 200
    assert del_ok.json()["data"]["tasks"][0]["assignee_user_id"] == str(approver_b)

    # 4. Delegated peer approves -> fires post-commit HMAC-SHA256 webhook!
    dec = await client.post(
        f"/api/v1/approvals/requests/{appr_id}/decisions",
        headers=appr_b_hdr,
        json={"action": "APPROVE", "snapshot_sha256": snap_sha, "comment": "Peer approved"},
    )
    assert dec.status_code == 200
    assert dec.json()["data"]["status"] == "APPROVED"
    assert dec.json()["data"]["callback_status"] == "DISPATCHED"

    assert len(captured_webhooks) == 1
    wh = captured_webhooks[0]
    ts = wh.headers["X-EAOP-Timestamp"]
    sig = wh.headers["X-EAOP-Signature-256"]
    expected_sig = sign_webhook_payload(wh.content, ts, "test-webhook-hmac-secret-32bytes")
    assert sig == expected_sig
    assert wh.headers["X-EAOP-Event"] == "approval.completed"
