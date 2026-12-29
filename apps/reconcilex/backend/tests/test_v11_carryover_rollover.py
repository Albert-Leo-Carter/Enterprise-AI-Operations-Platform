"""Phase V1.1-B2 tests: Cross-period rollover lifecycle, THREE_WAY carryover, retry rollback, watchdog & reopen."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.tenant import apply_sync_rls_context
from app.db.session import SyncSessionLocal
from app.models.carryover import CrossPeriodCarryover
from app.models.reconciliation import ReconciliationJob
from app.services.carryover_service import expire_overdue_carryovers_sync
from app.services.recon_service import run_reconciliation_job_sync


async def _bootstrap_and_login_roles(client: AsyncClient, suffix: str) -> tuple[str, dict[str, dict[str, str]]]:
    t_code = f"v11_co_{suffix}"
    res = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": t_code,
            "tenant_name": f"V11 Carryover Corp {suffix}",
            "admin_email": f"admin@{suffix}.com",
            "admin_name": "Admin",
            "admin_password": "Password123!",
        },
    )
    assert res.status_code == 200
    adm_tok = res.json()["data"]["access_token"]
    adm_h = {"Authorization": f"Bearer {adm_tok}"}

    users = [
        ("op", "RECON_OPERATOR"),
        ("l1", "FINANCE_APPROVER"),
        ("l2", "SENIOR_APPROVER"),
    ]
    headers_map = {"admin": adm_h}
    for prefix, role in users:
        email = f"{prefix}@{suffix}.com"
        cr = await client.post(
            "/api/v1/auth/users",
            headers=adm_h,
            json={"email": email, "full_name": prefix.upper(), "password": "Password123!", "role_codes": [role]},
        )
        assert cr.status_code == 200
        tok = (
            await client.post(
                "/api/v1/auth/login",
                json={"tenant_code": t_code, "email": email, "password": "Password123!"},
            )
        ).json()["data"]["access_token"]
        headers_map[prefix] = {"Authorization": f"Bearer {tok}"}

    return t_code, headers_map


async def _create_ds_and_tmpl(
    client: AsyncClient, adm_h: dict[str, str], code: str, sys_type: str
) -> tuple[str, str]:
    ds_id = (
        await client.post(
            "/api/v1/data-sources",
            headers=adm_h,
            json={"code": code, "name": code, "system_type": sys_type},
        )
    ).json()["data"]["id"]
    col_map = {
        "business_key": "biz_id",
        "parent_business_key": "order_id",
        "gross_amount": "amount",
        "fee_amount": "fee",
        "net_amount": "net",
        "raw_status": "status",
        "biz_time": "biz_time",
    }
    tmpl_id = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=adm_h,
            json={
                "data_source_id": ds_id,
                "name": f"{code} TMPL",
                "file_format": "CSV",
                "column_mappings": col_map,
                "status_mappings": {"PAID": "PAID", "SETTLED": "SETTLED", "SHIPPED": "SHIPPED"},
            },
        )
    ).json()["data"]["id"]
    return ds_id, tmpl_id


async def _import_csv(
    client: AsyncClient,
    h: dict[str, str],
    ds_id: str,
    tmpl_id: str,
    biz_date: str,
    filename: str,
    csv_body: str,
    idem: str,
) -> str:
    res = await client.post(
        "/api/v1/imports/upload",
        headers={**h, "Idempotency-Key": idem},
        data={
            "data_source_id": ds_id,
            "mapping_template_id": tmpl_id,
            "business_date_start": biz_date,
            "business_date_end": biz_date,
        },
        files={"file": (filename, csv_body.encode("utf-8"), "text/csv")},
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["status"] == "COMPLETED"
    return data["id"]


async def test_two_way_cross_period_carryover_settlement_retry_and_reopen(client: AsyncClient):
    _, h = await _bootstrap_and_login_roles(client, "twoway")
    adm_h, op_h, l1_h = h["admin"], h["op"], h["l1"]

    ord_ds, ord_tmpl = await _create_ds_and_tmpl(client, adm_h, "ORD_CO", "ORDER")
    pay_ds, pay_tmpl = await _create_ds_and_tmpl(client, adm_h, "PAY_CO", "PAYMENT")

    rule_res = await client.post(
        "/api/v1/reconciliation/rules",
        headers=adm_h,
        json={
            "name": "Cross Month Order vs Pay",
            "recon_scope": "ORDER_PAYMENT",
            "left_source_id": ord_ds,
            "right_source_id": pay_ds,
            "cross_period_days": 1,
            "carryover_window_days": 10,
        },
    )
    assert rule_res.status_code == 200
    rule_id = rule_res.json()["data"]["id"]
    assert rule_res.json()["data"]["carryover_window_days"] == 10

    # Job 1 on 2026-12-30: ORD-CO-1 (500.00) missing payment, ORD-CO-2 (200.00) matched
    b_l1 = await _import_csv(
        client,
        op_h,
        ord_ds,
        ord_tmpl,
        "2026-12-30",
        "ord1.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "ORD-CO-1,ORD-CO-1,500.00,0.00,500.00,PAID,2026-12-30 23:50:00\n"
        "ORD-CO-2,ORD-CO-2,200.00,0.00,200.00,PAID,2026-12-30 12:00:00\n",
        "co-ord1",
    )
    b_r1 = await _import_csv(
        client,
        op_h,
        pay_ds,
        pay_tmpl,
        "2026-12-30",
        "pay1.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "PAY-CO-2,ORD-CO-2,200.00,0.00,200.00,SETTLED,2026-12-30 12:05:00\n",
        "co-pay1",
    )
    j1 = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_h, "Idempotency-Key": "co-job1"},
            json={
                "rule_id": rule_id,
                "biz_date_start": "2026-12-30",
                "biz_date_end": "2026-12-30",
                "input_batch_ids": {"left": [b_l1], "right": [b_r1]},
            },
        )
    ).json()["data"]
    assert j1["exception_count"] == 1

    excs_j1 = (await client.get(f"/api/v1/exceptions?job_id={j1['id']}", headers=op_h)).json()["data"]["items"]
    assert excs_j1[0]["exception_type"] == "MISSING_RIGHT"
    exc_id = excs_j1[0]["id"]

    # Operator marks as CROSS_PERIOD -> L1 approves -> reverify opens carryover pool
    res_co = (
        await client.post(
            f"/api/v1/exceptions/{exc_id}/resolutions",
            headers=op_h,
            json={
                "action_type": "MARK_CROSS_PERIOD",
                "adjustment_amount": "0.0000",
                "reason": "Bank cutoff near month-end, awaiting T+3 settlement",
            },
        )
    ).json()["data"]
    assert (
        await client.post(
            f"/api/v1/approvals/{res_co['id']}/decision",
            headers=l1_h,
            json={"decision": "APPROVED", "comment": "Approved cross-month carryover"},
        )
    ).status_code == 200

    rv = (await client.post(f"/api/v1/exceptions/{exc_id}/reverify", headers=op_h)).json()["data"]
    assert rv["verify_result"] == "PASSED"

    co_list = (await client.get("/api/v1/carryovers?status=OPEN_CARRYOVER", headers=op_h)).json()["data"]["items"]
    assert len(co_list) == 1
    co_id = co_list[0]["id"]
    tenant_id_str = co_list[0]["tenant_id"]
    assert co_list[0]["match_business_key"] == "ORD-CO-1"
    assert co_list[0]["expected_amount"] == "500.0000"
    assert co_list[0]["waiting_side"] == "RIGHT"
    assert co_list[0]["target_settle_date"] == "2027-01-09"

    # Job 2 on 2027-01-02 (T+3, outside adjacent cross_period_days=1): PAY-CO-1 arrives!
    b_l2 = await _import_csv(
        client,
        op_h,
        ord_ds,
        ord_tmpl,
        "2027-01-02",
        "ord2.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "ORD-CO-3,ORD-CO-3,120.00,0.00,120.00,PAID,2027-01-02 10:00:00\n",
        "co-ord2",
    )
    b_r2 = await _import_csv(
        client,
        op_h,
        pay_ds,
        pay_tmpl,
        "2027-01-02",
        "pay2.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "PAY-CO-1,ORD-CO-1,500.00,0.00,500.00,SETTLED,2027-01-02 09:00:00\n"
        "PAY-CO-3,ORD-CO-3,120.00,0.00,120.00,SETTLED,2027-01-02 10:05:00\n",
        "co-pay2",
    )
    j2 = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_h, "Idempotency-Key": "co-job2"},
            json={
                "rule_id": rule_id,
                "biz_date_start": "2027-01-02",
                "biz_date_end": "2027-01-02",
                "input_batch_ids": {"left": [b_l2], "right": [b_r2]},
            },
        )
    ).json()["data"]
    assert j2["exception_count"] == 0, "Late T+3 payment must auto-settle carryover without false MISSING_LEFT!"
    assert j2["carryover_settled_count"] == 1
    assert j2["carryover_settled_amount"] == "500.0000"
    assert j2["matched_count"] == 1

    # Verify carryover transitioned to SETTLED & Job matches include S5_CARRYOVER
    settled_items = (await client.get("/api/v1/carryovers?status=SETTLED", headers=op_h)).json()["data"]["items"]
    assert len(settled_items) == 1
    assert settled_items[0]["settled_job_id"] == j2["id"]
    assert settled_items[0]["settled_amount"] == "500.0000"

    matches_j2 = (
        await client.get(f"/api/v1/reconciliation/jobs/{j2['id']}/matches", headers=op_h)
    ).json()["data"]["items"]
    co_matches = [m for m in matches_j2 if m["match_stage"] == "S5_CARRYOVER"]
    assert len(co_matches) == 1
    assert co_matches[0]["match_status"] == "CARRYOVER_SETTLED"

    # Simulate Job 2 crash & retry -> must atomically revert settled carryover then re-settle cleanly!
    with SyncSessionLocal() as s:
        tid = UUID(tenant_id_str)
        j2_id = UUID(j2["id"])
        apply_sync_rls_context(s, tid)
        s.execute(
            update(ReconciliationJob)
            .where(ReconciliationJob.id == j2_id, ReconciliationJob.tenant_id == tid)
            .values(status="FAILED")
        )
        s.commit()
        res_retry = run_reconciliation_job_sync(s, tenant_id=tid, job_id=j2_id, task_id="retry-j2")
        assert res_retry["exception_count"] == 0
        co_row = s.scalar(select(CrossPeriodCarryover).where(CrossPeriodCarryover.id == UUID(co_id)))
        assert co_row is not None and co_row.status == "SETTLED" and co_row.settled_job_id == j2_id

    # Summary check
    summary = (await client.get("/api/v1/carryovers/summary", headers=op_h)).json()["data"]
    assert summary["settled_count"] == 1
    assert summary["settled_amount"] == "500.0000"

    # Cross-tenant isolation: Tenant B cannot read Tenant A's carryovers
    _, hb = await _bootstrap_and_login_roles(client, "twoway_b")
    b_items = (await client.get("/api/v1/carryovers", headers=hb["op"])).json()["data"]["items"]
    assert b_items == []


async def test_three_way_erp_carryover_watchdog_expiration_and_reopen(client: AsyncClient):
    _, h = await _bootstrap_and_login_roles(client, "threeway")
    adm_h, op_h, l1_h, l2_h = h["admin"], h["op"], h["l1"], h["l2"]

    ord_ds, ord_tmpl = await _create_ds_and_tmpl(client, adm_h, "ORD_3C", "ORDER")
    pay_ds, pay_tmpl = await _create_ds_and_tmpl(client, adm_h, "PAY_3C", "PAYMENT")
    erp_ds, erp_tmpl = await _create_ds_and_tmpl(client, adm_h, "ERP_3C", "ERP")

    rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=adm_h,
            json={
                "name": "3-Way Carryover Rule",
                "recon_scope": "THREE_WAY",
                "left_source_id": ord_ds,
                "right_source_id": pay_ds,
                "third_source_id": erp_ds,
                "cross_period_days": 1,
                "carryover_window_days": 5,
            },
        )
    ).json()["data"]["id"]

    # Job 1: ORD-3W-OK (full 3-way match), ORD-3W-A (paid, missing ERP), ORD-3W-B (paid, missing ERP - will expire)
    b_l1 = await _import_csv(
        client,
        op_h,
        ord_ds,
        ord_tmpl,
        "2026-12-20",
        "o3w1.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "ORD-3W-OK,ORD-3W-OK,100.00,0.00,100.00,PAID,2026-12-20 10:00:00\n"
        "ORD-3W-A,ORD-3W-A,300.00,0.00,300.00,PAID,2026-12-20 11:00:00\n"
        "ORD-3W-B,ORD-3W-B,400.00,0.00,400.00,PAID,2026-12-20 12:00:00\n",
        "3w-o1",
    )
    b_r1 = await _import_csv(
        client,
        op_h,
        pay_ds,
        pay_tmpl,
        "2026-12-20",
        "p3w1.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "PAY-3W-OK,ORD-3W-OK,100.00,0.00,100.00,PAID,2026-12-20 10:02:00\n"
        "PAY-3W-A,ORD-3W-A,300.00,0.00,300.00,PAID,2026-12-20 11:02:00\n"
        "PAY-3W-B,ORD-3W-B,400.00,0.00,400.00,PAID,2026-12-20 12:02:00\n",
        "3w-p1",
    )
    b_t1 = await _import_csv(
        client,
        op_h,
        erp_ds,
        erp_tmpl,
        "2026-12-20",
        "e3w1.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "ERP-3W-OK,ORD-3W-OK,100.00,0.00,100.00,SHIPPED,2026-12-20 10:05:00\n",
        "3w-e1",
    )
    j1 = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_h, "Idempotency-Key": "3w-job1"},
            json={
                "rule_id": rule_id,
                "biz_date_start": "2026-12-20",
                "biz_date_end": "2026-12-20",
                "input_batch_ids": {"left": [b_l1], "right": [b_r1], "third": [b_t1]},
            },
        )
    ).json()["data"]
    assert j1["exception_count"] == 2

    excs = (await client.get(f"/api/v1/exceptions?job_id={j1['id']}", headers=op_h)).json()["data"]["items"]
    for ex in excs:
        r_prop = (
            await client.post(
                f"/api/v1/exceptions/{ex['id']}/resolutions",
                headers=op_h,
                json={"action_type": "MARK_CROSS_PERIOD", "adjustment_amount": "0.0000", "reason": "ERP pending"},
            )
        ).json()["data"]
        await client.post(f"/api/v1/approvals/{r_prop['id']}/decision", headers=l1_h, json={"decision": "APPROVED"})
        await client.post(f"/api/v1/exceptions/{ex['id']}/reverify", headers=op_h)

    open_cos = (await client.get("/api/v1/carryovers?status=OPEN_CARRYOVER", headers=op_h)).json()["data"]["items"]
    assert len(open_cos) == 2
    assert {c["pair_scope"] for c in open_cos} == {"LEFT_THIRD"}
    tenant_id = UUID(open_cos[0]["tenant_id"])

    # Job 2 on 2026-12-23: ORD-3W-D2 + late ERP-3W-A arrives (no Order/Payment for A in J2!) -> auto-settles without false Stage 6 alarm
    b_l2 = await _import_csv(
        client,
        op_h,
        ord_ds,
        ord_tmpl,
        "2026-12-23",
        "o3w2.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "ORD-3W-D2,ORD-3W-D2,150.00,0.00,150.00,PAID,2026-12-23 09:00:00\n",
        "3w-o2",
    )
    b_r2 = await _import_csv(
        client,
        op_h,
        pay_ds,
        pay_tmpl,
        "2026-12-23",
        "p3w2.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "PAY-3W-D2,ORD-3W-D2,150.00,0.00,150.00,PAID,2026-12-23 09:02:00\n",
        "3w-p2",
    )
    b_t2 = await _import_csv(
        client,
        op_h,
        erp_ds,
        erp_tmpl,
        "2026-12-23",
        "e3w2.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "ERP-3W-D2,ORD-3W-D2,150.00,0.00,150.00,SHIPPED,2026-12-23 09:05:00\n"
        "ERP-3W-A,ORD-3W-A,300.00,0.00,300.00,SHIPPED,2026-12-23 09:10:00\n",
        "3w-e2",
    )
    j2 = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_h, "Idempotency-Key": "3w-job2"},
            json={
                "rule_id": rule_id,
                "biz_date_start": "2026-12-23",
                "biz_date_end": "2026-12-23",
                "input_batch_ids": {"left": [b_l2], "right": [b_r2], "third": [b_t2]},
            },
        )
    ).json()["data"]
    assert j2["carryover_settled_count"] == 1
    assert j2["carryover_settled_amount"] == "300.0000"
    assert j2["exception_count"] == 0

    # Watchdog expires ORD-3W-B past target_settle_date (2026-12-25)
    with SyncSessionLocal() as s:
        expired_cnt = expire_overdue_carryovers_sync(
            s, tenant_id=tenant_id, as_of_date=date(2026, 12, 26), trace_id="test-wd"
        )
        assert expired_cnt == 1

    exp_cos = (await client.get("/api/v1/carryovers?overdue_only=true", headers=op_h)).json()["data"]["items"]
    assert len(exp_cos) == 1
    assert exp_cos[0]["status"] == "EXPIRED_UNSETTLED"
    exp_co_id = exp_cos[0]["id"]
    reopen_exc_id = exp_cos[0]["origin_exception_id"]

    # Reopen expired carryover -> returns to Exception Workbench & allows new ERP_SYNC resolution
    reopen_res = await client.post(
        f"/api/v1/carryovers/{exp_co_id}/reopen",
        headers=op_h,
        json={"reason": "ERP fulfillment never arrived within 5-day window, escalate ERP sync"},
    )
    assert reopen_res.status_code == 200
    assert reopen_res.json()["data"]["status"] == "CANCELLED"

    j1_refreshed = (await client.get(f"/api/v1/reconciliation/jobs/{j1['id']}", headers=op_h)).json()["data"]
    assert j1_refreshed["status"] == "COMPLETED"
    assert j1_refreshed["unresolved_exception_count"] == 1

    # Can propose a fresh resolution on the reopened exception
    new_res = await client.post(
        f"/api/v1/exceptions/{reopen_exc_id}/resolutions",
        headers=op_h,
        json={
            "action_type": "TRIGGER_ERP_SYNC",
            "adjustment_amount": "0.0000",
            "reason": "Reopened from expired carryover, trigger manual ERP sync",
            "attachments": ["voucher://erp_escalation_001.pdf"],
        },
    )
    assert new_res.status_code == 200
    res_id_2 = new_res.json()["data"]["id"]
    assert (await client.post(f"/api/v1/approvals/{res_id_2}/decision", headers=l1_h, json={"decision": "APPROVED"})).status_code == 200
    assert (await client.post(f"/api/v1/approvals/{res_id_2}/decision", headers=l2_h, json={"decision": "APPROVED"})).status_code == 200
    # RX01: TRIGGER_ERP_SYNC MUST NOT pass reverify before the synced ERP fulfillment record arrives
    rv_before_sync = (await client.post(f"/api/v1/exceptions/{reopen_exc_id}/reverify", headers=op_h)).json()["data"]
    assert rv_before_sync["verify_result"] == "FAILED"
    assert rv_before_sync["after_diff_amount"] == "400.0000"

    # Import synced ERP fulfillment for ORD-3W-B -> reverify now recalculates to 0.0000 and PASSES
    await _import_csv(
        client,
        op_h,
        erp_ds,
        erp_tmpl,
        "2026-12-26",
        "e3w_sync_b.csv",
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "ERP-3W-B,ORD-3W-B,400.00,0.00,400.00,SHIPPED,2026-12-26 10:00:00\n",
        "3w-e-sync-b",
    )
    rv_after_sync = (await client.post(f"/api/v1/exceptions/{reopen_exc_id}/reverify", headers=op_h)).json()["data"]
    assert rv_after_sync["verify_result"] == "PASSED"
    assert rv_after_sync["after_diff_amount"] == "0.0000"
