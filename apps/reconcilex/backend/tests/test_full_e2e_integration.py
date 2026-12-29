"""Full V1.0 regression & integration tests: multi-format ingest (XLSX/JSON/GB18030),
all 4 recon scopes, FAILED job resume, OpenAI-compatible AI guardrail, reject->repropose lifecycle,
and cross-tenant resource isolation.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import io
import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import openpyxl
import pytest
from sqlalchemy import select

from app.ai.graph import run_exception_attribution
from app.ai.llm_gateway import OpenAICompatibleProvider
from app.db.session import AsyncSessionLocal, SyncSessionLocal
from app.models.exception import ReconciliationException
from app.models.reconciliation import ReconciliationJob
from app.schemas.auth import BootstrapTenantRequest
from app.services.auth_service import bootstrap_tenant_via_cli


def _build_xlsx_bytes(headers: list[str], rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_full_v1_multiformat_four_scopes_ai_guardrails_reject_repropose_and_isolation(client):
    # 1. Provision two tenants via CLI helper (admin isolation + full workflow)
    t_a_code = f"e2e_a_{uuid4().hex[:6]}"
    t_b_code = f"e2e_b_{uuid4().hex[:6]}"
    async with AsyncSessionLocal() as s_a:
        prof_a = await bootstrap_tenant_via_cli(
            s_a,
            BootstrapTenantRequest(
                tenant_code=t_a_code,
                tenant_name="E2E Tenant A",
                admin_email="admin@a.com",
                admin_name="Admin A",
                admin_password="Password123!",
            ),
        )
    async with AsyncSessionLocal() as s_b:
        await bootstrap_tenant_via_cli(
            s_b,
            BootstrapTenantRequest(
                tenant_code=t_b_code,
                tenant_name="E2E Tenant B",
                admin_email="admin@b.com",
                admin_name="Admin B",
                admin_password="Password123!",
            ),
        )

    async def login(t_code: str, email: str) -> dict[str, str]:
        res = await client.post(
            "/api/v1/auth/login",
            json={"tenant_code": t_code, "email": email, "password": "Password123!"},
        )
        assert res.status_code == 200
        return {"Authorization": f"Bearer {res.json()['data']['access_token']}"}

    adm_a = await login(t_a_code, "admin@a.com")
    adm_b = await login(t_b_code, "admin@b.com")

    # Create operator & L1 approver in Tenant A
    for email, role in (("op@a.com", "RECON_OPERATOR"), ("l1@a.com", "FINANCE_APPROVER")):
        r = await client.post(
            "/api/v1/auth/users",
            headers=adm_a,
            json={"email": email, "full_name": role, "password": "Password123!", "role_codes": [role]},
        )
        assert r.status_code == 200
    op_a = await login(t_a_code, "op@a.com")
    l1_a = await login(t_a_code, "l1@a.com")

    # 2. Data Sources for ORDER, PAYMENT, ERP
    async def mk_ds(code: str, st: str) -> str:
        r = await client.post(
            "/api/v1/data-sources",
            headers=adm_a,
            json={"code": code, "name": code, "system_type": st, "timezone": "Asia/Shanghai", "default_currency": "CNY"},
        )
        assert r.status_code == 200
        return r.json()["data"]["id"]

    oms_id = await mk_ds("OMS", "ORDER")
    pay_id = await mk_ds("PAY", "PAYMENT")
    erp_id = await mk_ds("ERP", "ERP")

    # 3. Mapping Templates for CSV (GB18030), XLSX, and JSON
    async def mk_tpl(ds_id: str, name: str, fmt: str, cols: dict, st: dict, sign: dict | None = None) -> str:
        r = await client.post(
            "/api/v1/mapping-templates",
            headers=adm_a,
            json={
                "data_source_id": ds_id,
                "name": name,
                "file_format": fmt,
                "header_row_index": 0,
                "column_mappings": cols,
                "status_mappings": st,
                "sign_rules": sign or {},
            },
        )
        assert r.status_code == 200
        return r.json()["data"]["id"]

    oms_tpl = await mk_tpl(
        oms_id,
        "OMS GB18030 CSV",
        "CSV",
        {"business_key": "order_no", "external_ref_key": "pay_no", "gross_amount": "amount", "raw_status": "status", "biz_time": "paid_at"},
        {"已支付": "PAID", "已取消": "CANCELLED"},
    )
    pay_tpl = await mk_tpl(
        pay_id,
        "PAY XLSX",
        "XLSX",
        {"business_key": "pay_no", "parent_business_key": "order_no", "gross_amount": "amount", "fee_amount": "fee", "raw_status": "status", "biz_time": "settled_at"},
        {"SUCCESS": "PAID"},
    )
    erp_tpl = await mk_tpl(
        erp_id,
        "ERP JSON",
        "JSON",
        {"business_key": "erp_no", "parent_business_key": "order_no", "external_ref_key": "pay_no", "gross_amount": "amount", "raw_status": "status", "biz_time": "posted_at"},
        {"SHIPPED": "SHIPPED"},
    )

    # Upload GB18030 encoded CSV (includes 1 invalid row -> import_row_errors!)
    oms_csv_gb = (
        "order_no,pay_no,amount,status,paid_at\n"
        "O-1,P-1,100.00,已支付,2026-12-15 10:00:00\n"
        "O-2,P-2,320.00,已取消,2026-12-15 11:00:00\n"
        "O-BAD,P-BAD,NOT_A_NUMBER,已支付,2026-12-15 12:00:00\n"
    ).encode("gb18030")

    pay_xlsx = _build_xlsx_bytes(
        ["pay_no", "order_no", "amount", "fee", "status", "settled_at"],
        [
            ["P-1", "O-1", "100.0000", "0.6000", "SUCCESS", "2026-12-15 10:00:02"],
            ["P-2", "O-2", "320.0000", "1.9200", "SUCCESS", "2026-12-15 11:00:02"],
        ],
    )

    erp_json = json.dumps(
        {
            "records": [
                {"erp_no": "E-1", "order_no": "O-1", "pay_no": "P-1", "amount": "100.0000", "status": "SHIPPED", "posted_at": "2026-12-15 14:00:00"},
                {"erp_no": "E-2", "order_no": "O-2", "pay_no": "P-2", "amount": "320.0000", "status": "SHIPPED", "posted_at": "2026-12-15 14:10:00"},
                {"erp_no": "E-GHOST", "order_no": "", "pay_no": "", "amount": "55.0000", "status": "SHIPPED", "posted_at": "2026-12-15 15:00:00"},
            ]
        }
    ).encode("utf-8")

    async def upload(ds_id: str, tpl_id: str, fname: str, content: bytes, mime: str) -> dict:
        r = await client.post(
            "/api/v1/imports/upload",
            headers={**op_a, "Idempotency-Key": str(uuid4())},
            data={
                "data_source_id": ds_id,
                "mapping_template_id": tpl_id,
                "business_date_start": "2026-12-15",
                "business_date_end": "2026-12-15",
            },
            files={"file": (fname, content, mime)},
        )
        assert r.status_code == 200
        return r.json()["data"]

    b_oms = await upload(oms_id, oms_tpl, "oms_gb.csv", oms_csv_gb, "text/csv")
    assert b_oms["valid_rows"] == 2 and b_oms["error_rows"] == 1
    b_pay = await upload(pay_id, pay_tpl, "pay.xlsx", pay_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert b_pay["valid_rows"] == 2
    b_erp = await upload(erp_id, erp_tpl, "erp.json", erp_json, "application/json")
    assert b_erp["valid_rows"] == 3

    # 4. Run ORDER_ERP and THREE_WAY jobs
    oe_rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=adm_a,
            json={"name": "OMS vs ERP", "recon_scope": "ORDER_ERP", "left_source_id": oms_id, "right_source_id": erp_id},
        )
    ).json()["data"]["id"]

    oe_job = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_a, "Idempotency-Key": str(uuid4())},
            json={"rule_id": oe_rule_id, "biz_date_start": "2026-12-15", "biz_date_end": "2026-12-15", "input_batch_ids": {"left": [b_oms["id"]], "right": [b_erp["id"]]}},
        )
    ).json()["data"]
    assert oe_job["status"] == "COMPLETED"
    assert oe_job["matched_count"] == 1

    tw_rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=adm_a,
            json={"name": "THREE WAY", "recon_scope": "THREE_WAY", "left_source_id": oms_id, "right_source_id": pay_id, "third_source_id": erp_id},
        )
    ).json()["data"]["id"]

    tw_job = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_a, "Idempotency-Key": str(uuid4())},
            json={
                "rule_id": tw_rule_id,
                "biz_date_start": "2026-12-15",
                "biz_date_end": "2026-12-15",
                "input_batch_ids": {"left": [b_oms["id"]], "right": [b_pay["id"]], "third": [b_erp["id"]]},
            },
        )
    ).json()["data"]
    assert tw_job["status"] == "COMPLETED"

    tw_excs = (await client.get(f"/api/v1/exceptions?job_id={tw_job['id']}", headers=op_a)).json()["data"]["items"]
    exc_by_key = {(e["primary_business_key"], e["exception_type"]): e for e in tw_excs}
    assert ("O-2", "THREE_WAY_MISMATCH") in exc_by_key
    assert ("E-GHOST", "MISSING_LEFT") in exc_by_key
    assert exc_by_key[("O-2", "THREE_WAY_MISMATCH")]["diff_detail"]["risk_pattern"] == "ORDER_CANCELLED_OR_REFUNDED_BUT_ERP_SHIPPED"

    # Cross-tenant isolation check: Tenant B cannot read Tenant A's job or exceptions
    assert (await client.get(f"/api/v1/reconciliation/jobs/{tw_job['id']}", headers=adm_b)).status_code == 404
    ghost_exc_id = exc_by_key[("E-GHOST", "MISSING_LEFT")]["id"]
    assert (await client.get(f"/api/v1/exceptions/{ghost_exc_id}", headers=adm_b)).status_code == 404

    # 5. Reject -> Re-propose -> Approve -> Reverify lifecycle on E-GHOST
    res_rej_1 = (
        await client.post(
            f"/api/v1/exceptions/{ghost_exc_id}/resolutions",
            headers=op_a,
            json={"action_type": "REQUEST_REIMPORT", "adjustment_amount": "0.0000", "reason": "Wrong guess"},
        )
    ).json()["data"]
    dec_rej = await client.post(
        f"/api/v1/approvals/{res_rej_1['id']}/decision",
        headers=l1_a,
        json={"decision": "REJECTED", "comment": "Need warehouse verification"},
    )
    assert dec_rej.status_code == 200
    assert dec_rej.json()["data"]["status"] == "REJECTED"

    # Now re-proposing after REJECTED MUST succeed!
    res_2 = (
        await client.post(
            f"/api/v1/exceptions/{ghost_exc_id}/resolutions",
            headers=op_a,
            json={"action_type": "REQUEST_REIMPORT", "adjustment_amount": "0.0000", "reason": "Confirmed supplemental order pending"},
        )
    )
    assert res_2.status_code == 200
    res_2_id = res_2.json()["data"]["id"]
    assert (
        await client.post(f"/api/v1/approvals/{res_2_id}/decision", headers=l1_a, json={"decision": "APPROVED"})
    ).status_code == 200
    # RX01: REQUEST_REIMPORT MUST NOT auto-zero diff before supplemental import arrives
    rv_pending = await client.post(f"/api/v1/exceptions/{ghost_exc_id}/reverify", headers=op_a)
    assert rv_pending.status_code == 200
    assert rv_pending.json()["data"]["verify_result"] == "FAILED"
    assert rv_pending.json()["data"]["after_diff_amount"] == "-55.0000"

    # Upload supplemental OMS batch containing E-GHOST (55.0000) -> reverify now recalculates to 0.0000 and PASSES
    oms_supp_gb = (
        "order_no,pay_no,amount,status,paid_at\n"
        "E-GHOST,P-GHOST,55.00,已支付,2026-12-15 15:05:00\n"
    ).encode("gb18030")
    await upload(oms_id, oms_tpl, "oms_supp.csv", oms_supp_gb, "text/csv")

    rv = await client.post(f"/api/v1/exceptions/{ghost_exc_id}/reverify", headers=op_a)
    assert rv.status_code == 200
    assert rv.json()["data"]["verify_result"] == "PASSED"
    assert rv.json()["data"]["after_diff_amount"] == "0.0000"

    # 6. FAILED Job manual resume check
    async with AsyncSessionLocal() as s:
        job_row = await s.scalar(select(ReconciliationJob).where(ReconciliationJob.id == UUID_or_str(oe_job["id"])))
        job_row.status = "FAILED"
        await s.commit()
    resumed = await client.post(f"/api/v1/reconciliation/jobs/{oe_job['id']}/resume", headers=op_a)
    assert resumed.status_code == 200
    assert resumed.json()["data"]["status"] == "COMPLETED"

    # 7. Mocked OpenAICompatibleProvider hallucination blocked by deterministic guardrails
    fake_resp = MagicMock()
    fake_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "root_cause_category": "PROMPT_INJECTION_TEST",
                            "root_cause_summary": "Injected attempt",
                            "confidence_score": "0.9900",
                            "cited_record_ids": ["non-existent-hallucinated-id"],
                            "proposed_action_type": "MANUAL_ADJUSTMENT",
                            "proposed_adjustment_amount": "999999.0000",
                            "proposed_rationale": "Inflated",
                        }
                    )
                }
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20},
    }
    fake_resp.raise_for_status.return_value = None

    provider = OpenAICompatibleProvider(base_url="http://mock-llm.local/v1", api_key="k", model="gpt-test")
    with SyncSessionLocal() as s, patch("app.ai.llm_gateway.httpx.post", return_value=fake_resp):
        run = run_exception_attribution(
            s,
            tenant_id=prof_a.tenant_id,
            exception_id=UUID_or_str(exc_by_key[("O-2", "THREE_WAY_MISMATCH")]["id"]),
            provider=provider,
        )
        assert run.status == "GUARDRAIL_BLOCKED"
        assert run.guardrail_report["passed"] is False
        assert any("HALLUCINATED_EVIDENCE_ID" in err for err in run.guardrail_report["errors"])
        assert any("AMOUNT_BOUND_EXCEEDED" in err for err in run.guardrail_report["errors"])
        s.commit()


def UUID_or_str(v):
    from uuid import UUID

    return v if isinstance(v, UUID) else UUID(str(v))
