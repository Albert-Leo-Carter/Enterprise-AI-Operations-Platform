"""Phase 3 tests: LangGraph AI attribution, guardrails, PII masking, tiered approval/SoD, and re-verification."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.ai.guardrails import run_policy_guardrail_check
from app.ai.pii import mask_pii_dict


def test_pii_masking_masks_phone_card_email_and_sensitive_keys():
    raw = {
        "order_no": "ORD-1",
        "buyer_name": "张三",
        "phone": "13812345678",
        "note": "联系 13900001111 或 test.user@example.com 卡号 6222021234567890",
    }
    masked = mask_pii_dict(raw)
    assert masked["order_no"] == "ORD-1"
    assert masked["buyer_name"] == "***MASKED***"
    assert masked["phone"] == "***MASKED***"
    assert "13900001111" not in masked["note"]
    assert "test.user@example.com" not in masked["note"]
    assert "6222021234567890" not in masked["note"]


def test_ai_guardrails_block_hallucinated_evidence_inflated_amount_and_low_confidence():
    evidence = [{"record_id": "tx-real-1", "system_type": "PAYMENT", "key_fields": {"fee_amount": "6.0000"}}]

    # 1. Hallucinated evidence ID -> blocked
    passed, errs, sanitized = run_policy_guardrail_check(
        diff_amount_str="6.0000",
        evidence_items=evidence,
        cited_record_ids=["tx-fake-999"],
        confidence_score_str="0.9500",
        suggested_actions=[{"action_type": "WRITE_OFF_FEE", "adjustment_amount": "6.0000", "rationale": "x"}],
    )
    assert passed is False
    assert any("HALLUCINATED_EVIDENCE_ID" in e for e in errs)
    assert sanitized == []

    # 2. Inflated adjustment exceeding deterministic diff -> blocked
    passed, errs, sanitized = run_policy_guardrail_check(
        diff_amount_str="6.0000",
        evidence_items=evidence,
        cited_record_ids=["tx-real-1"],
        confidence_score_str="0.9500",
        suggested_actions=[{"action_type": "MANUAL_ADJUSTMENT", "adjustment_amount": "100.0000", "rationale": "x"}],
    )
    assert passed is False
    assert any("AMOUNT_BOUND_EXCEEDED" in e for e in errs)

    # 3. Unauthorized command action -> blocked
    passed, errs, _ = run_policy_guardrail_check(
        diff_amount_str="6.0000",
        evidence_items=evidence,
        cited_record_ids=["tx-real-1"],
        confidence_score_str="0.9500",
        suggested_actions=[{"action_type": "DROP_TABLE", "adjustment_amount": "0.0000", "rationale": "x"}],
    )
    assert passed is False
    assert any("UNAUTHORIZED_ACTION_TYPE" in e for e in errs)

    # 4. Low confidence -> automatically downgraded to ESCALATE_MANUAL_INVESTIGATION
    passed, errs, sanitized = run_policy_guardrail_check(
        diff_amount_str="6.0000",
        evidence_items=evidence,
        cited_record_ids=["tx-real-1"],
        confidence_score_str="0.4000",
        suggested_actions=[{"action_type": "WRITE_OFF_FEE", "adjustment_amount": "6.0000", "rationale": "x"}],
    )
    assert passed is True
    assert errs == ["LOW_CONFIDENCE_ESCALATED"]
    assert sanitized[0]["action_type"] == "ESCALATE_MANUAL_INVESTIGATION"

    # 5. Deterministic risk override for > 50,000 (ignores LLM optimism)
    passed, errs, sanitized = run_policy_guardrail_check(
        diff_amount_str="60000.0000",
        evidence_items=evidence,
        cited_record_ids=["tx-real-1"],
        confidence_score_str="0.9500",
        suggested_actions=[
            {
                "action_type": "MANUAL_ADJUSTMENT",
                "adjustment_amount": "60000.0000",
                "rationale": "big diff",
                "risk_level": "LOW",
                "required_approval_levels": 1,
            }
        ],
    )
    assert passed is True
    assert sanitized[0]["risk_level"] == "HIGH"
    assert sanitized[0]["required_approval_levels"] == 2


@pytest.mark.asyncio
async def test_phase3_full_closed_loop_ai_tiered_approval_sod_and_reverify(client):
    t_code = f"p3_{uuid4().hex[:6]}"
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": t_code,
            "tenant_name": "Phase3 Corp",
            "admin_email": "admin@p3.com",
            "admin_name": "Admin",
            "admin_password": "Password123!",
        },
    )
    admin_h = {"Authorization": f"Bearer {boot.json()['data']['access_token']}"}

    async def mk_user(email: str, role: str) -> dict[str, str]:
        assert (
            await client.post(
                "/api/v1/auth/users",
                headers=admin_h,
                json={"email": email, "full_name": role, "password": "Password123!", "role_codes": [role]},
            )
        ).status_code == 200
        tok = (
            await client.post(
                "/api/v1/auth/login",
                json={"tenant_code": t_code, "email": email, "password": "Password123!"},
            )
        ).json()["data"]["access_token"]
        return {"Authorization": f"Bearer {tok}"}

    op_h = await mk_user("op@p3.com", "RECON_OPERATOR")
    l1_h = await mk_user("l1@p3.com", "FINANCE_APPROVER")
    l2_h = await mk_user("l2@p3.com", "SENIOR_APPROVER")

    oms_id = (
        await client.post(
            "/api/v1/data-sources",
            headers=admin_h,
            json={"code": "OMS", "name": "OMS", "system_type": "ORDER", "timezone": "Asia/Shanghai", "default_currency": "CNY"},
        )
    ).json()["data"]["id"]
    pay_id = (
        await client.post(
            "/api/v1/data-sources",
            headers=admin_h,
            json={"code": "PAY", "name": "PAY", "system_type": "PAYMENT", "timezone": "Asia/Shanghai", "default_currency": "CNY"},
        )
    ).json()["data"]["id"]

    oms_tpl = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=admin_h,
            json={
                "data_source_id": oms_id,
                "name": "oms_tpl",
                "file_format": "CSV",
                "header_row_index": 0,
                "column_mappings": {"business_key": "order_no", "gross_amount": "amount", "raw_status": "status", "biz_time": "paid_at"},
                "status_mappings": {"PAID": "PAID"},
                "sign_rules": {},
            },
        )
    ).json()["data"]["id"]
    pay_tpl = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=admin_h,
            json={
                "data_source_id": pay_id,
                "name": "pay_tpl",
                "file_format": "CSV",
                "header_row_index": 0,
                "column_mappings": {
                    "business_key": "pay_no",
                    "parent_business_key": "order_no",
                    "gross_amount": "amount",
                    "fee_amount": "fee",
                    "raw_status": "status",
                    "biz_time": "settled_at",
                },
                "status_mappings": {"SUCCESS": "PAID"},
                "sign_rules": {},
            },
        )
    ).json()["data"]["id"]

    # 3 exceptions:
    # - O-SMALL: fee diff 6.0000 (<= 10,000 -> LOW, L1)
    # - O-MED: diff 25,000.0000 (10,000~50,000 -> MEDIUM, L1 + mandatory voucher)
    # - O-BIG: diff 60,000.0000 (> 50,000 -> HIGH, L1 + L2 dual approval)
    oms_csv = (
        "order_no,amount,status,paid_at\n"
        "O-SMALL,1000.0000,PAID,2026-12-15 10:00:00\n"
        "O-MED,25000.0000,PAID,2026-12-15 11:00:00\n"
        "O-BIG,60000.0000,PAID,2026-12-15 12:00:00\n"
    ).encode("utf-8")
    pay_csv = (
        "pay_no,order_no,amount,fee,status,settled_at\n"
        "P-SMALL,O-SMALL,994.0000,6.0000,SUCCESS,2026-12-15 10:00:02\n"
    ).encode("utf-8")

    b_oms = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**op_h, "Idempotency-Key": str(uuid4())},
            data={"data_source_id": oms_id, "mapping_template_id": oms_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("oms.csv", oms_csv, "text/csv")},
        )
    ).json()["data"]["id"]
    b_pay = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**op_h, "Idempotency-Key": str(uuid4())},
            data={"data_source_id": pay_id, "mapping_template_id": pay_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("pay.csv", pay_csv, "text/csv")},
        )
    ).json()["data"]["id"]

    rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=admin_h,
            json={"name": "OMS vs PAY", "recon_scope": "ORDER_PAYMENT", "left_source_id": oms_id, "right_source_id": pay_id},
        )
    ).json()["data"]["id"]

    job_id = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_h, "Idempotency-Key": str(uuid4())},
            json={
                "rule_id": rule_id,
                "biz_date_start": "2026-12-15",
                "biz_date_end": "2026-12-15",
                "input_batch_ids": {"left": [b_oms], "right": [b_pay]},
            },
        )
    ).json()["data"]["id"]

    excs = (await client.get(f"/api/v1/exceptions?job_id={job_id}", headers=op_h)).json()["data"]["items"]
    exc_by_key = {e["primary_business_key"]: e for e in excs}
    assert set(exc_by_key.keys()) == {"O-SMALL", "O-MED", "O-BIG"}

    # 1. AI analyze O-SMALL -> detects exact 6.0000 channel fee, passes guardrails, does NOT close exception
    ai_res = await client.post(f"/api/v1/exceptions/{exc_by_key['O-SMALL']['id']}/ai-analyze", headers=op_h)
    assert ai_res.status_code == 200
    ai_data = ai_res.json()["data"]
    assert ai_data["status"] == "COMPLETED"
    assert ai_data["root_cause_category"] == "CHANNEL_FEE_NOT_DEDUCTED_IN_OMS"
    assert ai_data["guardrail_report"]["passed"] is True
    assert ai_data["suggested_actions"][0]["action_type"] == "WRITE_OFF_FEE"
    assert ai_data["suggested_actions"][0]["risk_level"] == "LOW"

    # Exception remains unclosed (AI only suggests!)
    detail_small = (await client.get(f"/api/v1/exceptions/{exc_by_key['O-SMALL']['id']}", headers=op_h)).json()["data"]
    assert detail_small["exception"]["status"] == "AI_ANALYZED"

    # 2. Small fee write-off: operator proposes -> L1 approves -> reverify -> CLOSED_VERIFIED
    res_small = (
        await client.post(
            f"/api/v1/exceptions/{exc_by_key['O-SMALL']['id']}/resolutions",
            headers=op_h,
            json={
                "action_type": "WRITE_OFF_FEE",
                "adjustment_amount": "6.0000",
                "reason": "渠道手续费核销",
                "ai_analysis_id": ai_data["id"],
            },
        )
    ).json()["data"]
    assert res_small["risk_level"] == "LOW"
    assert res_small["required_approval_levels"] == 1

    # SoD: operator cannot approve
    assert (
        await client.post(
            f"/api/v1/approvals/{res_small['id']}/decision",
            headers=op_h,
            json={"decision": "APPROVED"},
        )
    ).status_code == 403

    # L1 approves
    app_small = await client.post(
        f"/api/v1/approvals/{res_small['id']}/decision",
        headers=l1_h,
        json={"decision": "APPROVED", "comment": "同意核销"},
    )
    assert app_small.status_code == 200
    assert app_small.json()["data"]["status"] == "APPROVED"

    # 3. Medium diff (25,000): requires voucher!
    no_voucher = await client.post(
        f"/api/v1/exceptions/{exc_by_key['O-MED']['id']}/resolutions",
        headers=l1_h,
        json={"action_type": "MANUAL_ADJUSTMENT", "adjustment_amount": "25000.0000", "reason": "无凭证尝试"},
    )
    assert no_voucher.status_code == 422
    assert no_voucher.json()["code"] == "VOUCHER_REQUIRED_422"

    # Submit by l1_h with voucher -> l1_h self-approval MUST fail with SOD_VIOLATION_403!
    res_med = (
        await client.post(
            f"/api/v1/exceptions/{exc_by_key['O-MED']['id']}/resolutions",
            headers=l1_h,
            json={
                "action_type": "MANUAL_ADJUSTMENT",
                "adjustment_amount": "25000.0000",
                "reason": "附银行回单调账",
                "attachments": ["voucher://bank_slip_20261215.pdf"],
            },
        )
    ).json()["data"]
    assert res_med["risk_level"] == "MEDIUM"
    self_app = await client.post(
        f"/api/v1/approvals/{res_med['id']}/decision",
        headers=l1_h,
        json={"decision": "APPROVED"},
    )
    assert self_app.status_code == 403
    assert self_app.json()["code"] == "SOD_VIOLATION_403"

    # l2_h approves medium resolution
    assert (
        await client.post(
            f"/api/v1/approvals/{res_med['id']}/decision",
            headers=l2_h,
            json={"decision": "APPROVED"},
        )
    ).status_code == 200

    # 4. Big diff (60,000): requires L1 + L2 dual approval by TWO distinct approvers
    res_big = (
        await client.post(
            f"/api/v1/exceptions/{exc_by_key['O-BIG']['id']}/resolutions",
            headers=op_h,
            json={
                "action_type": "MANUAL_ADJUSTMENT",
                "adjustment_amount": "60000.0000",
                "reason": "大额调账申请",
                "attachments": ["voucher://director_memo.pdf"],
            },
        )
    ).json()["data"]
    assert res_big["risk_level"] == "HIGH"
    assert res_big["required_approval_levels"] == 2

    # L1 approves -> still PENDING_APPROVAL (level 1/2)
    big_l1 = await client.post(
        f"/api/v1/approvals/{res_big['id']}/decision",
        headers=l1_h,
        json={"decision": "APPROVED"},
    )
    assert big_l1.status_code == 200
    assert big_l1.json()["data"]["status"] == "PENDING_APPROVAL"
    assert big_l1.json()["data"]["current_approval_level"] == 1

    # L1 cannot approve L2
    assert (
        await client.post(
            f"/api/v1/approvals/{res_big['id']}/decision",
            headers=l1_h,
            json={"decision": "APPROVED"},
        )
    ).status_code == 403

    # L2 (distinct Senior Approver) approves -> APPROVED!
    big_l2 = await client.post(
        f"/api/v1/approvals/{res_big['id']}/decision",
        headers=l2_h,
        json={"decision": "APPROVED"},
    )
    assert big_l2.status_code == 200
    assert big_l2.json()["data"]["status"] == "APPROVED"

    # 5. Deterministic batch re-verification closes ALL 3 exceptions & closes job with net_diff == 0.0000!
    rv_res = await client.post(f"/api/v1/reconciliation/jobs/{job_id}/reverify", headers=op_h)
    assert rv_res.status_code == 200
    rv_items = rv_res.json()["data"]
    assert len(rv_items) == 3
    assert all(i["verify_result"] == "PASSED" and i["after_diff_amount"] == "0.0000" for i in rv_items)

    job_final = (await client.get(f"/api/v1/reconciliation/jobs/{job_id}", headers=op_h)).json()["data"]
    assert job_final["status"] == "CLOSED"
    assert job_final["unresolved_exception_count"] == 0
    assert job_final["net_diff_amount"] == "0.0000"
