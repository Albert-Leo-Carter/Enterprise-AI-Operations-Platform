"""Phase V1.1-B3 tests: Deterministic clustering, cluster AI attribution, anti-split batch risk, SoD & reverify."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.test_v11_carryover_rollover import (
    _bootstrap_and_login_roles,
    _create_ds_and_tmpl,
    _import_csv,
)


async def test_cluster_ai_and_anti_split_batch_resolutions_with_sod_and_carryover(client: AsyncClient):
    _, h = await _bootstrap_and_login_roles(client, "batchops")
    adm_h, op_h, l1_h, l2_h = h["admin"], h["op"], h["l1"], h["l2"]

    ord_ds, ord_tmpl = await _create_ds_and_tmpl(client, adm_h, "ORD_BO", "ORDER")
    pay_ds, pay_tmpl = await _create_ds_and_tmpl(client, adm_h, "PAY_BO", "PAYMENT")

    rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=adm_h,
            json={
                "name": "Batch Ops Rule",
                "recon_scope": "ORDER_PAYMENT",
                "left_source_id": ord_ds,
                "right_source_id": pay_ds,
                "amount_field": "net_amount",
                "amount_tolerance": "0.0000",
                "cross_period_days": 1,
                "carryover_window_days": 14,
            },
        )
    ).json()["data"]["id"]

    # Build 20 fee-diff orders (each 600 diff -> 12,000.0000 MEDIUM cumulative!)
    # + 5 missing-payment orders (each 12,000 -> 60,000.0000 HIGH cumulative!)
    ord_lines = ["biz_id,order_id,amount,fee,net,status,biz_time"]
    pay_lines = ["biz_id,order_id,amount,fee,net,status,biz_time"]
    for i in range(1, 21):
        ord_lines.append(f"ORD-FEE-{i:03d},ORD-FEE-{i:03d},1000.00,0.00,1000.00,PAID,2026-12-18 10:00:00")
        # Payment gross=1000, fee=600, net=400 -> net_amount diff = 600.00 matching channel fee!
        pay_lines.append(f"PAY-FEE-{i:03d},ORD-FEE-{i:03d},1000.00,600.00,400.00,SETTLED,2026-12-18 10:01:00")
    for j in range(1, 6):
        ord_lines.append(f"ORD-MIS-{j:03d},ORD-MIS-{j:03d},12000.00,0.00,12000.00,PAID,2026-12-18 23:55:00")

    b_l = await _import_csv(client, op_h, ord_ds, ord_tmpl, "2026-12-18", "ord_b.csv", "\n".join(ord_lines), "bo-o1")
    b_r = await _import_csv(client, op_h, pay_ds, pay_tmpl, "2026-12-18", "pay_b.csv", "\n".join(pay_lines), "bo-p1")

    job = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_h, "Idempotency-Key": "bo-job1"},
            json={
                "rule_id": rule_id,
                "biz_date_start": "2026-12-18",
                "biz_date_end": "2026-12-18",
                "input_batch_ids": {"left": [b_l], "right": [b_r]},
            },
        )
    ).json()["data"]
    assert job["exception_count"] == 25
    job_id = job["id"]

    # 1. Deterministic cluster computation
    c_res = await client.post(f"/api/v1/reconciliation/jobs/{job_id}/clusters/compute", headers=op_h)
    assert c_res.status_code == 200
    clusters = c_res.json()["data"]
    assert len(clusters) == 2
    by_type = {c["exception_type"]: c for c in clusters}
    assert by_type["AMOUNT_DIFF"]["member_count"] == 20
    assert by_type["AMOUNT_DIFF"]["total_abs_diff_amount"] == "12000.0000"
    assert by_type["MISSING_RIGHT"]["member_count"] == 5
    assert by_type["MISSING_RIGHT"]["total_abs_diff_amount"] == "60000.0000"

    fee_cluster = by_type["AMOUNT_DIFF"]
    mis_cluster = by_type["MISSING_RIGHT"]

    # 2. LangGraph cluster AI attribution -> cumulative risk policy override!
    ai_fee_res = await client.post(f"/api/v1/exceptions/clusters/{fee_cluster['id']}/ai-analyze", headers=op_h)
    assert ai_fee_res.status_code == 200
    ai_fee = ai_fee_res.json()["data"]
    assert ai_fee["status"] == "COMPLETED"
    assert ai_fee["guardrail_report"]["passed"] is True
    assert len(ai_fee["sampled_exception_ids"]) == 5
    assert ai_fee["suggested_actions"][0]["action_type"] == "WRITE_OFF_FEE"
    # Even though each item is only 600.00 (LOW), cumulative 12,000.00 MUST force MEDIUM!
    assert ai_fee["suggested_actions"][0]["risk_level"] == "MEDIUM"

    ai_mis = (
        await client.post(f"/api/v1/exceptions/clusters/{mis_cluster['id']}/ai-analyze", headers=op_h)
    ).json()["data"]
    assert ai_mis["suggested_actions"][0]["risk_level"] == "HIGH"
    assert ai_mis["suggested_actions"][0]["required_approval_levels"] == 2

    # 3. Validation & anti-split checks on BatchResolution creation
    fee_ids = fee_cluster["open_exception_ids"]
    mis_ids = mis_cluster["open_exception_ids"]

    # Mixed exception types rejected
    mixed_res = await client.post(
        "/api/v1/exceptions/batch-resolutions",
        headers=op_h,
        json={
            "job_id": job_id,
            "exception_ids": [fee_ids[0], mis_ids[0]],
            "action_type": "WRITE_OFF_FEE",
            "adjustment_mode": "MATCH_EXCEPTION_DIFF",
            "reason": "Mixed batch should fail",
            "attachments": ["voucher://fee.pdf"],
        },
    )
    assert mixed_res.status_code == 422

    # Wrong adjustment_mode rejected
    bad_mode = await client.post(
        "/api/v1/exceptions/batch-resolutions",
        headers=op_h,
        json={
            "job_id": job_id,
            "cluster_id": fee_cluster["id"],
            "exception_ids": fee_ids,
            "action_type": "WRITE_OFF_FEE",
            "adjustment_mode": "ZERO_NON_MONETARY",
            "reason": "Bad mode",
            "attachments": ["voucher://fee.pdf"],
        },
    )
    assert bad_mode.status_code == 422

    # Cumulative 12,000 > 10,000 WITHOUT voucher MUST return 422 VOUCHER_REQUIRED_422!
    no_voucher = await client.post(
        "/api/v1/exceptions/batch-resolutions",
        headers=op_h,
        json={
            "job_id": job_id,
            "cluster_id": fee_cluster["id"],
            "ai_cluster_run_id": ai_fee["id"],
            "exception_ids": fee_ids,
            "action_type": "WRITE_OFF_FEE",
            "adjustment_mode": "MATCH_EXCEPTION_DIFF",
            "reason": "20x600 cumulative fee write-off without voucher",
        },
    )
    assert no_voucher.status_code == 422
    assert no_voucher.json()["code"] == "VOUCHER_REQUIRED_422"

    # Valid MEDIUM batch proposal (with voucher)
    b_fee = (
        await client.post(
            "/api/v1/exceptions/batch-resolutions",
            headers=op_h,
            json={
                "job_id": job_id,
                "cluster_id": fee_cluster["id"],
                "ai_cluster_run_id": ai_fee["id"],
                "exception_ids": fee_ids,
                "action_type": "WRITE_OFF_FEE",
                "adjustment_mode": "MATCH_EXCEPTION_DIFF",
                "reason": "Approved channel fee adjustment batch",
                "attachments": ["voucher://gateway_fee_notice.pdf"],
            },
        )
    )
    assert b_fee.status_code == 200
    b_fee_data = b_fee.json()["data"]
    assert b_fee_data["risk_level"] == "MEDIUM"
    assert b_fee_data["required_approval_levels"] == 1
    assert b_fee_data["total_adjustment_amount"] == "12000.0000"
    assert b_fee_data["item_count"] == 20

    # Concurrent lock check: single resolution OR overlapping batch on locked member MUST return 409!
    single_race = await client.post(
        f"/api/v1/exceptions/{fee_ids[0]}/resolutions",
        headers=op_h,
        json={"action_type": "WRITE_OFF_FEE", "adjustment_amount": "600.0000", "reason": "Race attempt"},
    )
    assert single_race.status_code == 409

    # Reject first, ensure all 20 unlock as REJECTED, then re-propose and approve!
    rej = await client.post(
        f"/api/v1/approvals/batches/{b_fee_data['id']}/decision",
        headers=l1_h,
        json={"decision": "REJECTED", "comment": "Need screenshot attachment"},
    )
    assert rej.status_code == 200 and rej.json()["data"]["status"] == "REJECTED"

    b_fee2 = (
        await client.post(
            "/api/v1/exceptions/batch-resolutions",
            headers=op_h,
            json={
                "job_id": job_id,
                "cluster_id": fee_cluster["id"],
                "ai_cluster_run_id": ai_fee["id"],
                "exception_ids": fee_ids,
                "action_type": "WRITE_OFF_FEE",
                "adjustment_mode": "MATCH_EXCEPTION_DIFF",
                "reason": "Re-proposed with complete voucher",
                "attachments": ["voucher://gateway_fee_notice.pdf", "voucher://bank_statement.png"],
            },
        )
    ).json()["data"]

    # SoD: proposer cannot approve own batch
    assert (
        await client.post(
            f"/api/v1/approvals/batches/{b_fee2['id']}/decision",
            headers=op_h,
            json={"decision": "APPROVED"},
        )
    ).status_code == 403

    # L1 approves <=50 batch -> automatically reverifies all 20 items cleanly!
    app_fee = await client.post(
        f"/api/v1/approvals/batches/{b_fee2['id']}/decision",
        headers=l1_h,
        json={"decision": "APPROVED", "comment": "Verified fee diff batch"},
    )
    assert app_fee.status_code == 200
    assert app_fee.json()["data"]["status"] == "VERIFIED"
    assert all(it["verify_status"] == "VERIFIED" for it in app_fee.json()["data"]["items"])

    # Verify individual exception detail also carries ReverificationRun with batch_resolution_id
    ex_detail = (await client.get(f"/api/v1/exceptions/{fee_ids[0]}", headers=op_h)).json()["data"]
    assert ex_detail["exception"]["status"] == "CLOSED_VERIFIED"
    assert ex_detail["reverifications"][0]["verify_detail"]["batch_resolution_id"] == b_fee2["id"]

    # 4. HIGH risk (60,000 > 50,000) batch MARK_CROSS_PERIOD -> L1 + L2 dual approval + opens 5 carryovers!
    b_mis = (
        await client.post(
            "/api/v1/exceptions/batch-resolutions",
            headers=op_h,
            json={
                "job_id": job_id,
                "cluster_id": mis_cluster["id"],
                "ai_cluster_run_id": ai_mis["id"],
                "exception_ids": mis_ids,
                "action_type": "MARK_CROSS_PERIOD",
                "adjustment_mode": "ZERO_NON_MONETARY",
                "reason": "Late night cutoff orders moving to next settlement batch",
                "attachments": ["voucher://settlement_calendar.pdf"],
            },
        )
    ).json()["data"]
    assert b_mis["risk_level"] == "HIGH"
    assert b_mis["required_approval_levels"] == 2

    # Pending batches check for L1 vs L2
    l1_pending = (await client.get("/api/v1/approvals/batches/pending", headers=l1_h)).json()["data"]
    assert any(b["id"] == b_mis["id"] for b in l1_pending)

    l1_dec = (
        await client.post(
            f"/api/v1/approvals/batches/{b_mis['id']}/decision",
            headers=l1_h,
            json={"decision": "APPROVED", "comment": "L1 OK"},
        )
    ).json()["data"]
    assert l1_dec["status"] == "PENDING_APPROVAL" and l1_dec["current_approval_level"] == 1

    # Same L1 cannot approve L2!
    assert (
        await client.post(
            f"/api/v1/approvals/batches/{b_mis['id']}/decision",
            headers=l1_h,
            json={"decision": "APPROVED"},
        )
    ).status_code == 403

    l2_dec = (
        await client.post(
            f"/api/v1/approvals/batches/{b_mis['id']}/decision",
            headers=l2_h,
            json={"decision": "APPROVED", "comment": "L2 OK"},
        )
    ).json()["data"]
    assert l2_dec["status"] == "VERIFIED"

    # All 5 missing orders automatically entered cross_period_carryovers & Job is CLOSED!
    co_open = (await client.get("/api/v1/carryovers?status=OPEN_CARRYOVER", headers=op_h)).json()["data"]["items"]
    assert len(co_open) == 5

    job_after = (await client.get(f"/api/v1/reconciliation/jobs/{job_id}", headers=op_h)).json()["data"]
    assert job_after["unresolved_exception_count"] == 0
    assert job_after["net_diff_amount"] == "0.0000"
    assert job_after["status"] == "CLOSED"


async def test_cluster_guardrails_low_confidence_hallucination_and_max_batch_size(client: AsyncClient):
    from uuid import uuid4
    from app.ai.guardrails import run_cluster_policy_guardrail_check

    # Hallucinated evidence ID must fail guardrail
    ok_hal, errs_hal, _ = run_cluster_policy_guardrail_check(
        sample_diff_amount_str="100.0000",
        total_abs_diff_amount_str="60000.0000",
        evidence_items=[{"record_id": "real-tx-1"}],
        cited_record_ids=["fake-tx-999"],
        confidence_score_str="0.9000",
        suggested_actions=[{"action_type": "WRITE_OFF_FEE", "adjustment_amount": "100.0000", "rationale": "x"}],
    )
    assert ok_hal is False
    assert any("HALLUCINATED_EVIDENCE_ID" in e for e in errs_hal)

    # Low confidence (<0.65) escalates AND enforces HIGH batch cumulative risk (> 50,000)
    ok_low, errs_low, acts_low = run_cluster_policy_guardrail_check(
        sample_diff_amount_str="100.0000",
        total_abs_diff_amount_str="60000.0000",
        evidence_items=[{"record_id": "real-tx-1"}],
        cited_record_ids=["real-tx-1"],
        confidence_score_str="0.5000",
        suggested_actions=[{"action_type": "WRITE_OFF_FEE", "adjustment_amount": "100.0000", "rationale": "x"}],
    )
    assert ok_low is True
    assert "LOW_CONFIDENCE_ESCALATED" in errs_low
    assert acts_low[0]["action_type"] == "ESCALATE_MANUAL_INVESTIGATION"
    assert acts_low[0]["risk_level"] == "HIGH"
    assert acts_low[0]["required_approval_levels"] == 2

    # MAX_BATCH_SIZE = 500 enforced by Pydantic/service validation
    _, h = await _bootstrap_and_login_roles(client, "maxbatch")
    oversized = await client.post(
        "/api/v1/exceptions/batch-resolutions",
        headers=h["op"],
        json={
            "job_id": str(uuid4()),
            "exception_ids": [str(uuid4()) for _ in range(501)],
            "action_type": "WRITE_OFF_FEE",
            "adjustment_mode": "MATCH_EXCEPTION_DIFF",
            "reason": "Too many items",
        },
    )
    assert oversized.status_code == 422
