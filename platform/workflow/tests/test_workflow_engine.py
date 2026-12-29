"""Unit & security tests for EAOP Group Common Workflow Engine (`platform/workflow/`)."""

from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.mark.asyncio
async def test_workflow_versioned_definitions_dag_cycle_and_conditional_routing(wf_env):
    client = wf_env["client"]
    mint = wf_env["mint"]
    tenant_a = uuid4()
    admin_a = uuid4()
    tok = mint(tenant_id=tenant_a, user_id=admin_a, roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. DAG cycle must be rejected (422)
    cyclic = await client.post(
        "/api/v1/workflows/definitions",
        headers=headers,
        json={
            "workflow_code": "bad-cyclic-dag",
            "name": "Cyclic DAG",
            "engine_mode": "DAG",
            "nodes": [
                {"node_id": "start", "node_type": "START", "name": "Start"},
                {"node_id": "a", "node_type": "TASK", "name": "Task A"},
                {"node_id": "b", "node_type": "TASK", "name": "Task B"},
            ],
            "edges": [
                {"from_node": "start", "to_node": "a"},
                {"from_node": "a", "to_node": "b"},
                {"from_node": "b", "to_node": "a"},
            ],
        },
    )
    assert cyclic.status_code == 422

    # 2. Valid conditional routing DAG (v1)
    def_payload = {
        "workflow_code": "expense-route",
        "name": "Expense Conditional Routing",
        "engine_mode": "DAG",
        "source_app": "reconcilex",
        "nodes": [
            {"node_id": "start", "node_type": "START", "name": "Start"},
            {"node_id": "check", "node_type": "CONDITION", "name": "Amount Check"},
            {"node_id": "fast_track", "node_type": "TASK", "name": "Fast Track Auto-Settle"},
            {"node_id": "manual_audit", "node_type": "TASK", "name": "Manual Audit Prep"},
            {"node_id": "done", "node_type": "END", "name": "Complete"},
        ],
        "edges": [
            {"from_node": "start", "to_node": "check"},
            {
                "from_node": "check",
                "to_node": "manual_audit",
                "condition_key": "amount",
                "condition_op": "gte",
                "condition_value": "10000",
            },
            {
                "from_node": "check",
                "to_node": "fast_track",
                "condition_key": "amount",
                "condition_op": "lt",
                "condition_value": "10000",
            },
            {"from_node": "fast_track", "to_node": "done"},
            {"from_node": "manual_audit", "to_node": "done"},
        ],
    }
    r1 = await client.post("/api/v1/workflows/definitions", headers=headers, json=def_payload)
    assert r1.status_code == 201
    assert r1.json()["data"]["version"] == 1

    # Creating same workflow_code again bumps version to 2
    r2 = await client.post("/api/v1/workflows/definitions", headers=headers, json=def_payload)
    assert r2.status_code == 201
    assert r2.json()["data"]["version"] == 2

    # 3. Start high-amount instance -> routes through manual_audit
    inst_hi = await client.post(
        "/api/v1/workflows/instances",
        headers={**headers, "Idempotency-Key": "idemp-hi-001"},
        json={
            "workflow_code": "expense-route",
            "business_key": "BIZ-HI-001",
            "context": {"amount": "25000.000000"},
        },
    )
    assert inst_hi.status_code == 201
    d_hi = inst_hi.json()["data"]
    assert d_hi["status"] == "SUCCEEDED"
    assert d_hi["idempotent_replay"] is False
    assert "manual_audit" in d_hi["completed_nodes"]
    assert "fast_track" not in d_hi["completed_nodes"]
    assert d_hi["fencing_token"] >= 1

    # 4. Deterministic Idempotency-Key replay returns same instance without re-running
    replay = await client.post(
        "/api/v1/workflows/instances",
        headers={**headers, "Idempotency-Key": "idemp-hi-001"},
        json={
            "workflow_code": "expense-route",
            "business_key": "BIZ-HI-001",
            "context": {"amount": "25000.000000"},
        },
    )
    assert replay.status_code == 201
    assert replay.json()["data"]["id"] == d_hi["id"]
    assert replay.json()["data"]["idempotent_replay"] is True

    # 5. Illegal FSM transition: cancelling already SUCCEEDED instance -> 409
    cancel_bad = await client.post(
        f"/api/v1/workflows/instances/{d_hi['id']}/cancel",
        headers=headers,
        json={"reason": "Too late"},
    )
    assert cancel_bad.status_code == 409
    assert cancel_bad.json()["code"] == "EAOP_WF_INVALID_STATE_TRANSITION"


@pytest.mark.asyncio
async def test_workflow_checkpoint_recovery_and_approval_bridge(wf_env):
    client = wf_env["client"]
    mint = wf_env["mint"]
    tenant_a = uuid4()
    requester = uuid4()
    approver = uuid4()

    req_hdr = {"Authorization": f"Bearer {mint(tenant_id=tenant_a, user_id=requester, roles=['TENANT_ADMIN'])}"}
    appr_hdr = {
        "Authorization": f"Bearer {mint(tenant_id=tenant_a, user_id=approver, roles=['FINANCE_APPROVER'])}"
    }

    # 1. Create approval template for workflow APPROVAL node
    tpl = await client.post(
        "/api/v1/approvals/templates",
        headers=req_hdr,
        json={
            "template_code": "wf-reconcile-hitl",
            "name": "ReconcileX HITL Writeoff",
            "source_app": "reconcilex",
            "require_sod": True,
            "require_snapshot_hash": True,
            "default_stages": [
                {
                    "stage_order": 1,
                    "name": "L1 Finance Approver",
                    "mode": "SERIAL",
                    "required_approvals": 1,
                    "approver_roles": ["FINANCE_APPROVER"],
                }
            ],
        },
    )
    assert tpl.status_code == 201

    # 2. Create workflow definition with an APPROVAL node
    wf_def = await client.post(
        "/api/v1/workflows/definitions",
        headers=req_hdr,
        json={
            "workflow_code": "reconcile-writeoff",
            "name": "ReconcileX Write-off Flow",
            "engine_mode": "DAG",
            "source_app": "reconcilex",
            "nodes": [
                {"node_id": "start", "node_type": "START", "name": "Start"},
                {"node_id": "prep", "node_type": "TASK", "name": "Prepare Ledger"},
                {
                    "node_id": "hitl",
                    "node_type": "APPROVAL",
                    "name": "Finance Approval",
                    "approval_template_code": "wf-reconcile-hitl",
                },
                {"node_id": "finalize", "node_type": "END", "name": "Post Ledger"},
            ],
            "edges": [
                {"from_node": "start", "to_node": "prep"},
                {"from_node": "prep", "to_node": "hitl"},
                {"from_node": "hitl", "to_node": "finalize"},
            ],
        },
    )
    assert wf_def.status_code == 201

    # 3. Start workflow -> pauses at WAITING_APPROVAL with checkpoint & linked approval_id
    started = await client.post(
        "/api/v1/workflows/instances",
        headers=req_hdr,
        json={
            "workflow_code": "reconcile-writeoff",
            "business_key": "WRITEOFF-2026-01",
            "context": {"amount": "8800.000000", "currency": "CNY"},
        },
    )
    assert started.status_code == 201
    inst = started.json()["data"]
    assert inst["status"] == "WAITING_APPROVAL"
    assert inst["waiting_approval_id"] is not None
    appr_id = inst["waiting_approval_id"]

    # Fetch approval to get its canonical SHA-256 snapshot digest
    appr_detail = await client.get(f"/api/v1/approvals/requests/{appr_id}", headers=appr_hdr)
    assert appr_detail.status_code == 200
    snap_sha = appr_detail.json()["data"]["snapshot_sha256"]

    # 4. Different reviewer approves -> linked workflow automatically resumes and SUCCEEDS!
    dec = await client.post(
        f"/api/v1/approvals/requests/{appr_id}/decisions",
        headers=appr_hdr,
        json={"action": "APPROVE", "snapshot_sha256": snap_sha, "comment": "Verified ledger"},
    )
    assert dec.status_code == 200
    assert dec.json()["data"]["status"] == "APPROVED"

    inst_after = await client.get(f"/api/v1/workflows/instances/{inst['id']}", headers=req_hdr)
    assert inst_after.status_code == 200
    after_data = inst_after.json()["data"]
    assert after_data["status"] == "SUCCEEDED"
    assert "hitl" in after_data["completed_nodes"]
    assert "finalize" in after_data["completed_nodes"]
    assert after_data["fencing_token"] > inst["fencing_token"]
    assert len(after_data["checkpoints"]) >= 3
    assert len(after_data["events"]) >= 4

    # 5. Breakpoint recovery test on a DRAFT (auto_execute=False) instance
    draft = await client.post(
        "/api/v1/workflows/instances",
        headers=req_hdr,
        json={
            "workflow_code": "reconcile-writeoff",
            "business_key": "WRITEOFF-2026-RECOVER",
            "context": {"amount": "100.000000", "currency": "CNY"},
            "auto_execute": False,
        },
    )
    assert draft.status_code == 201
    assert draft.json()["data"]["status"] == "DRAFT"
    rec = await client.post(
        f"/api/v1/workflows/instances/{draft.json()['data']['id']}/recover",
        headers=req_hdr,
        json={"worker_id": "recovery-node-1"},
    )
    assert rec.status_code == 200
    assert rec.json()["data"]["status"] == "WAITING_APPROVAL"
    assert rec.json()["data"]["fencing_token"] >= 1


@pytest.mark.asyncio
async def test_cross_tenant_spoofing_and_hq_supervisory_readonly(wf_env):
    client = wf_env["client"]
    mint = wf_env["mint"]
    tenant_a = uuid4()
    tenant_b = uuid4()
    tenant_hq = uuid4()
    user_a = uuid4()
    user_b = uuid4()
    user_hq = uuid4()

    tok_a = mint(tenant_id=tenant_a, user_id=user_a, roles=["TENANT_ADMIN"])
    tok_b = mint(tenant_id=tenant_b, user_id=user_b, roles=["TENANT_ADMIN"])
    tok_hq = mint(
        tenant_id=tenant_hq,
        user_id=user_hq,
        roles=["GROUP_HQ_SUPERVISORY_VIEW"],
        tenant_type="GROUP_HQ",
        is_hq_supervisory=True,
    )

    # 1. Spoofing X-Tenant-Id header -> 403 Forbidden
    spoof = await client.get(
        "/api/v1/workflows/definitions",
        headers={"Authorization": f"Bearer {tok_a}", "X-Tenant-Id": str(tenant_b)},
    )
    assert spoof.status_code == 403

    # 2. Tenant A creates definition; Tenant B cannot see it
    created = await client.post(
        "/api/v1/workflows/definitions",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={
            "workflow_code": "tenant-a-only",
            "name": "Tenant A Flow",
            "nodes": [{"node_id": "s", "node_type": "START", "name": "Start"}],
        },
    )
    assert created.status_code == 201
    def_id = created.json()["data"]["id"]

    get_b = await client.get(f"/api/v1/workflows/definitions/{def_id}", headers={"Authorization": f"Bearer {tok_b}"})
    assert get_b.status_code == 404

    # 3. HQ Supervisory Read-Only: CAN read Tenant A definition, CANNOT create
    get_hq = await client.get(
        f"/api/v1/workflows/definitions/{def_id}", headers={"Authorization": f"Bearer {tok_hq}"}
    )
    assert get_hq.status_code == 200
    assert get_hq.json()["data"]["workflow_code"] == "tenant-a-only"

    post_hq = await client.post(
        "/api/v1/workflows/definitions",
        headers={"Authorization": f"Bearer {tok_hq}"},
        json={
            "workflow_code": "hq-write-blocked",
            "name": "Blocked",
            "nodes": [{"node_id": "s", "node_type": "START", "name": "Start"}],
        },
    )
    assert post_hq.status_code == 403


@pytest.mark.asyncio
async def test_workflow_approval_rejection_and_cancel_states(wf_env):
    client = wf_env["client"]
    mint = wf_env["mint"]
    tenant_a = uuid4()
    requester = uuid4()
    approver = uuid4()

    req_hdr = {"Authorization": f"Bearer {mint(tenant_id=tenant_a, user_id=requester, roles=['TENANT_ADMIN'])}"}
    appr_hdr = {
        "Authorization": f"Bearer {mint(tenant_id=tenant_a, user_id=approver, roles=['FINANCE_APPROVER'])}"
    }

    await client.post(
        "/api/v1/approvals/templates",
        headers=req_hdr,
        json={
            "template_code": "m5-hitl-plan",
            "name": "M5 Plan HITL",
            "source_app": "orchestration",
            "default_stages": [
                {
                    "stage_order": 1,
                    "name": "Plan Approver",
                    "mode": "SERIAL",
                    "required_approvals": 1,
                    "approver_roles": ["FINANCE_APPROVER"],
                }
            ],
        },
    )
    await client.post(
        "/api/v1/workflows/definitions",
        headers=req_hdr,
        json={
            "workflow_code": "m5-plan-gate",
            "name": "M5 Plan Gate",
            "source_app": "orchestration",
            "nodes": [
                {"node_id": "start", "node_type": "START", "name": "Start"},
                {
                    "node_id": "gate",
                    "node_type": "APPROVAL",
                    "name": "Plan Gate",
                    "approval_template_code": "m5-hitl-plan",
                },
                {"node_id": "end", "node_type": "END", "name": "Done"},
            ],
            "edges": [
                {"from_node": "start", "to_node": "gate"},
                {"from_node": "gate", "to_node": "end"},
            ],
        },
    )

    # 1. Rejection propagates from Approval -> Workflow REJECTED
    inst_rej = await client.post(
        "/api/v1/workflows/instances",
        headers=req_hdr,
        json={"workflow_code": "m5-plan-gate", "business_key": "M5-PLAN-REJ"},
    )
    assert inst_rej.status_code == 201
    inst_id = inst_rej.json()["data"]["id"]
    appr_id = inst_rej.json()["data"]["waiting_approval_id"]
    snap_sha = (await client.get(f"/api/v1/approvals/requests/{appr_id}", headers=appr_hdr)).json()["data"][
        "snapshot_sha256"
    ]

    rej = await client.post(
        f"/api/v1/approvals/requests/{appr_id}/decisions",
        headers=appr_hdr,
        json={"action": "REJECT", "snapshot_sha256": snap_sha, "comment": "High risk plan rejected"},
    )
    assert rej.status_code == 200
    assert rej.json()["data"]["status"] == "REJECTED"

    inst_after = (await client.get(f"/api/v1/workflows/instances/{inst_id}", headers=req_hdr)).json()["data"]
    assert inst_after["status"] == "REJECTED"

    # 2. Cancelling a WAITING_APPROVAL workflow -> CANCELLED
    inst_can = await client.post(
        "/api/v1/workflows/instances",
        headers=req_hdr,
        json={"workflow_code": "m5-plan-gate", "business_key": "M5-PLAN-CAN"},
    )
    can_id = inst_can.json()["data"]["id"]
    can_resp = await client.post(
        f"/api/v1/workflows/instances/{can_id}/cancel",
        headers=req_hdr,
        json={"reason": "Operator cancelled"},
    )
    assert can_resp.status_code == 200
    assert can_resp.json()["data"]["status"] == "CANCELLED"

