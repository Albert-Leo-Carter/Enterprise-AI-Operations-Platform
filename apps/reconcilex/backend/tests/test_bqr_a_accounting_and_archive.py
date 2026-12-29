"""EAOP BQR-A Regression Tests: ReconcileX accounting correctness (RX01-RX07) & cold archive (RX08-RX09)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import SyncSessionLocal
from app.engines.reconciler.engine import (
    ReconRuleConfig,
    ReconTxRecord,
    run_reconciliation,
)
from app.engines.reverify.engine import verify_exception_resolution
from app.engines.standardizer.pipeline import _compute_dedup_hash, standardize_file
from app.models.archive import ColdArchiveRecord
from app.models.ingestion import ImportBatch
from app.services.archive_service import (
    LocalColdArchiveBackend,
    archive_single_batch_sync,
    run_tenant_cold_archive_sync,
)


def _tx(
    key: str,
    amount: str,
    *,
    parent_key: str | None = None,
    ext_key: str | None = None,
    trans_type: str = "SALE",
    currency: str = "CNY",
    status: str = "PAID",
    biz_date: date = date(2026, 12, 15),
    hour: int = 10,
    counterparty: str | None = "SHOP_A",
    dup_flag: str = "NONE",
    system_type: str = "ORDER",
) -> ReconTxRecord:
    return ReconTxRecord(
        id=uuid4(),
        business_key=key,
        parent_business_key=parent_key,
        external_ref_key=ext_key,
        trans_type=trans_type,
        amount=Decimal(amount),
        standard_status=status,
        biz_time=datetime(biz_date.year, biz_date.month, biz_date.day, hour, 0, tzinfo=timezone.utc),
        biz_date=biz_date,
        counterparty_id=counterparty,
        duplicate_flag=dup_flag,
        system_type=system_type,
        currency=currency,
    )


async def _bootstrap_tenant_users(client: AsyncClient, prefix: str) -> dict[str, dict[str, str]]:
    t_code = f"{prefix}_{uuid4().hex[:6]}"
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": t_code,
            "tenant_name": f"Tenant {t_code}",
            "admin_email": "admin@bqr.local",
            "admin_name": "Admin",
            "admin_password": "Password123!",
        },
    )
    assert boot.status_code == 200, boot.text
    adm_h = {"Authorization": f"Bearer {boot.json()['data']['access_token']}"}
    tenant_id = boot.json()["data"]["profile"]["tenant_id"]

    async def mk_user(email: str, role: str) -> dict[str, str]:
        r = await client.post(
            "/api/v1/auth/users",
            headers=adm_h,
            json={"email": email, "full_name": role, "password": "Password123!", "role_codes": [role]},
        )
        assert r.status_code == 200, r.text
        tok = (
            await client.post(
                "/api/v1/auth/login",
                json={"tenant_code": t_code, "email": email, "password": "Password123!"},
            )
        ).json()["data"]["access_token"]
        return {"Authorization": f"Bearer {tok}"}

    return {
        "tenant_id": tenant_id,
        "admin": adm_h,
        "op": await mk_user("op@bqr.local", "RECON_OPERATOR"),
        "l1": await mk_user("l1@bqr.local", "FINANCE_APPROVER"),
        "l2": await mk_user("l2@bqr.local", "SENIOR_APPROVER"),
    }


async def _create_source_and_template(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    code: str,
    sys_type: str,
    default_currency: str = "CNY",
    include_currency_col: bool = False,
) -> tuple[str, str]:
    ds_r = await client.post(
        "/api/v1/data-sources",
        headers=headers,
        json={
            "code": code,
            "name": code,
            "system_type": sys_type,
            "timezone": "Asia/Shanghai",
            "default_currency": default_currency,
        },
    )
    assert ds_r.status_code == 200, ds_r.text
    ds_id = ds_r.json()["data"]["id"]

    if sys_type == "ORDER":
        cols = {
            "business_key": "order_no",
            "gross_amount": "amount",
            "raw_status": "status",
            "biz_time": "biz_time",
        }
        st_map = {"PAID": "PAID"}
    elif sys_type == "PAYMENT":
        cols = {
            "business_key": "pay_no",
            "parent_business_key": "order_no",
            "gross_amount": "amount",
            "raw_status": "status",
            "biz_time": "biz_time",
        }
        st_map = {"SUCCESS": "PAID", "PAID": "PAID"}
    else:
        cols = {
            "business_key": "erp_no",
            "parent_business_key": "order_no",
            "gross_amount": "amount",
            "raw_status": "status",
            "biz_time": "biz_time",
        }
        st_map = {"SHIPPED": "SHIPPED"}

    if include_currency_col:
        cols["currency"] = "currency"

    tpl_r = await client.post(
        "/api/v1/mapping-templates",
        headers=headers,
        json={
            "data_source_id": ds_id,
            "name": f"TPL_{code}",
            "file_format": "CSV",
            "header_row_index": 0,
            "column_mappings": cols,
            "status_mappings": st_map,
            "sign_rules": {},
        },
    )
    assert tpl_r.status_code == 200, tpl_r.text
    return ds_id, tpl_r.json()["data"]["id"]


# ---------------------------------------------------------------------------
# RX01: Never zero diff without real execution receipt / recalculated ledger
# ---------------------------------------------------------------------------


def test_rx01_reverify_engine_blocks_reimport_and_erp_sync_without_receipt():
    proposer = uuid4()
    approver1 = uuid4()
    approver2 = uuid4()

    for action in ("REQUEST_REIMPORT", "TRIGGER_ERP_SYNC"):
        out_no_receipt = verify_exception_resolution(
            exception_type="MISSING_RIGHT",
            diff_amount=Decimal("55.0000"),
            action_type=action,
            adjustment_amount=Decimal("0.0000"),
            resolution_status="APPROVED",
            required_approval_levels=1,
            proposer_id=proposer,
            approved_approver_ids=[approver1],
        )
        assert out_no_receipt.passed is False
        assert out_no_receipt.after_diff_amount == Decimal("55.0000")
        assert out_no_receipt.detail["checks"]["execution_receipt_verified"] is False

        out_partial = verify_exception_resolution(
            exception_type="MISSING_RIGHT",
            diff_amount=Decimal("55.0000"),
            action_type=action,
            adjustment_amount=Decimal("0.0000"),
            resolution_status="APPROVED",
            required_approval_levels=2,
            proposer_id=proposer,
            approved_approver_ids=[approver1, approver2],
            execution_receipt_verified=True,
            recalculated_diff_amount=Decimal("10.0000"),
        )
        assert out_partial.passed is False
        assert out_partial.after_diff_amount == Decimal("10.0000")

        out_ok = verify_exception_resolution(
            exception_type="MISSING_RIGHT",
            diff_amount=Decimal("55.0000"),
            action_type=action,
            adjustment_amount=Decimal("0.0000"),
            resolution_status="APPROVED",
            required_approval_levels=2,
            proposer_id=proposer,
            approved_approver_ids=[approver1, approver2],
            execution_receipt_verified=True,
            recalculated_diff_amount=Decimal("0.0000"),
        )
        assert out_ok.passed is True
        assert out_ok.after_diff_amount == Decimal("0.0000")


@pytest.mark.asyncio
async def test_rx01_api_single_and_batch_require_real_reimport_and_erp_sync(client: AsyncClient):
    users = await _bootstrap_tenant_users(client, "rx01")
    oms_id, oms_tpl = await _create_source_and_template(client, users["admin"], code="OMS", sys_type="ORDER")
    erp_id, erp_tpl = await _create_source_and_template(client, users["admin"], code="ERP", sys_type="ERP")

    oms_csv = (
        "order_no,amount,status,biz_time\n"
        "O-1,100.0000,PAID,2026-12-15 10:00:00\n"
        "O-2,200.0000,PAID,2026-12-15 10:05:00\n"
    ).encode("utf-8")
    # ERP missing both O-1 and O-2
    erp_csv = "erp_no,order_no,amount,status,biz_time\nE-OTHER,O-OTHER,50.0000,SHIPPED,2026-12-15 11:00:00\n".encode("utf-8")

    b_oms = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": oms_id, "mapping_template_id": oms_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("oms.csv", oms_csv, "text/csv")},
        )
    ).json()["data"]["id"]
    b_erp = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": erp_id, "mapping_template_id": erp_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("erp.csv", erp_csv, "text/csv")},
        )
    ).json()["data"]["id"]

    rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=users["admin"],
            json={"name": "OMS-ERP", "recon_scope": "ORDER_ERP", "left_source_id": oms_id, "right_source_id": erp_id},
        )
    ).json()["data"]["id"]
    job_id = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            json={"rule_id": rule_id, "biz_date_start": "2026-12-15", "biz_date_end": "2026-12-15", "input_batch_ids": {"left": [b_oms], "right": [b_erp]}},
        )
    ).json()["data"]["id"]

    excs = (await client.get(f"/api/v1/exceptions?job_id={job_id}", headers=users["op"])).json()["data"]["items"]
    by_key = {e["primary_business_key"]: e for e in excs}
    exc_o1 = by_key["O-1"]
    exc_o2 = by_key["O-2"]

    # Single REQUEST_REIMPORT on O-1: approve -> reverify without new batch MUST FAIL with after_diff == 100.0000
    res_o1 = (
        await client.post(
            f"/api/v1/exceptions/{exc_o1['id']}/resolutions",
            headers=users["op"],
            json={"action_type": "REQUEST_REIMPORT", "adjustment_amount": "0.0000", "reason": "Request ERP reimport"},
        )
    ).json()["data"]
    app_o1 = await client.post(
        f"/api/v1/approvals/{res_o1['id']}/decision",
        headers=users["l1"],
        json={"decision": "APPROVED"},
    )
    assert app_o1.status_code == 200
    assert app_o1.json()["data"]["status"] == "APPROVED"

    rv_fail = await client.post(f"/api/v1/exceptions/{exc_o1['id']}/reverify", headers=users["op"])
    assert rv_fail.status_code == 200
    assert rv_fail.json()["data"]["verify_result"] == "FAILED"
    assert rv_fail.json()["data"]["after_diff_amount"] == "100.0000"
    det_after_fail = (await client.get(f"/api/v1/exceptions/{exc_o1['id']}", headers=users["op"])).json()["data"]
    assert det_after_fail["exception"]["status"] == "PENDING_REVERIFY"

    # Batch TRIGGER_ERP_SYNC on O-2: after L1+L2 approval, MUST remain APPROVED (NOT auto-VERIFIED!)
    batch_res = (
        await client.post(
            "/api/v1/exceptions/batch-resolutions",
            headers=users["op"],
            json={
                "job_id": job_id,
                "exception_ids": [exc_o2["id"]],
                "action_type": "TRIGGER_ERP_SYNC",
                "adjustment_mode": "ZERO_NON_MONETARY",
                "reason": "Authorize ERP sync for O-2",
                "attachments": ["voucher://erp-sync-auth.pdf"],
            },
        )
    ).json()["data"]
    assert batch_res["required_approval_levels"] == 2
    assert (
        await client.post(
            f"/api/v1/approvals/batches/{batch_res['id']}/decision",
            headers=users["l1"],
            json={"decision": "APPROVED"},
        )
    ).status_code == 200
    b_l2 = await client.post(
        f"/api/v1/approvals/batches/{batch_res['id']}/decision",
        headers=users["l2"],
        json={"decision": "APPROVED"},
    )
    assert b_l2.status_code == 200
    assert b_l2.json()["data"]["status"] == "APPROVED"

    # Manual batch reverify without ERP sync receipt MUST stay APPROVED and NOT close O-2
    b_rv_fail = await client.post(
        f"/api/v1/exceptions/batch-resolutions/{batch_res['id']}/reverify",
        headers=users["op"],
    )
    assert b_rv_fail.status_code == 200
    assert b_rv_fail.json()["data"]["status"] == "APPROVED"
    det_o2_pending = (await client.get(f"/api/v1/exceptions/{exc_o2['id']}", headers=users["op"])).json()["data"]
    assert det_o2_pending["exception"]["status"] == "PENDING_REVERIFY"

    # Now upload supplemental ERP batch delivering O-1 (100) and O-2 (200) -> both reverifies MUST PASS!
    erp_supp = (
        "erp_no,order_no,amount,status,biz_time\n"
        "E-1,O-1,100.0000,SHIPPED,2026-12-15 15:00:00\n"
        "E-2,O-2,200.0000,SHIPPED,2026-12-15 15:05:00\n"
    ).encode("utf-8")
    up_supp = await client.post(
        "/api/v1/imports/upload",
        headers={**users["op"], "Idempotency-Key": str(uuid4())},
        data={"data_source_id": erp_id, "mapping_template_id": erp_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
        files={"file": ("erp_supp.csv", erp_supp, "text/csv")},
    )
    assert up_supp.status_code == 200

    rv_ok = await client.post(f"/api/v1/exceptions/{exc_o1['id']}/reverify", headers=users["op"])
    assert rv_ok.status_code == 200
    assert rv_ok.json()["data"]["verify_result"] == "PASSED"
    assert rv_ok.json()["data"]["after_diff_amount"] == "0.0000"

    b_rv_ok = await client.post(
        f"/api/v1/exceptions/batch-resolutions/{batch_res['id']}/reverify",
        headers=users["op"],
    )
    assert b_rv_ok.status_code == 200
    assert b_rv_ok.json()["data"]["status"] == "VERIFIED"
    det_o2_closed = (await client.get(f"/api/v1/exceptions/{exc_o2['id']}", headers=users["op"])).json()["data"]
    assert det_o2_closed["exception"]["status"] == "CLOSED_VERIFIED"


# ---------------------------------------------------------------------------
# RX02: Multi-solution subset match must NEVER double-deduct; identity holds
# ---------------------------------------------------------------------------


def test_rx02_subset_multi_solution_no_double_deduction_and_exact_identity():
    rule = ReconRuleConfig(
        recon_scope="ORDER_PAYMENT",
        amount_tolerance=Decimal("0.0000"),
        enable_subset_match=True,
    )
    # Two distinct subsets sum to 100.0000: {30, 70} and {40, 60}
    left = [
        _tx("O-A", "30.0000", counterparty="SHOP_M", hour=10),
        _tx("O-B", "70.0000", counterparty="SHOP_M", hour=11),
        _tx("O-C", "40.0000", counterparty="SHOP_M", hour=12),
        _tx("O-D", "60.0000", counterparty="SHOP_M", hour=13),
    ]
    right = [
        _tx("P-MULTI", "100.0000", counterparty="SHOP_M", hour=14, system_type="PAYMENT"),
    ]

    res = run_reconciliation(left, right, rule)

    # Exact zero-tolerance accounting identity: left_total - right_total == net_diff_amount
    assert res.left_total_amount == Decimal("200.0000")
    assert res.right_total_amount == Decimal("100.0000")
    assert res.left_total_amount - res.right_total_amount == res.net_diff_amount
    assert res.net_diff_amount == Decimal("100.0000")

    # Ambiguity hint exists, is decoupled from diff_amount
    ambig = [e for e in res.exceptions if e.exception_type == "AMBIGUOUS_MATCH"]
    assert len(ambig) == 1
    assert ambig[0].diff_amount == Decimal("0.0000")
    assert ambig[0].diff_detail.get("counts_toward_diff") is False

    # Every transaction ID is counted at most once across diff-bearing exceptions
    counted_ids: list[str] = []
    for e in res.exceptions:
        if e.diff_detail.get("counts_toward_diff") is False:
            continue
        for side in ("left", "right", "third"):
            counted_ids.extend(e.related_tx_ids.get(side, []))
    assert len(counted_ids) == len(set(counted_ids))


# ---------------------------------------------------------------------------
# RX03: Currency carried through dedup, batch summary, and matching
# ---------------------------------------------------------------------------


def test_rx03_currency_in_dedup_hash_mixed_batch_rejected_and_cross_currency_unmatched():
    ds_id = uuid4()
    ts = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    h_cny = _compute_dedup_hash(
        data_source_id=ds_id,
        business_key="ORD-1",
        trans_type="SALE",
        currency="CNY",
        gross_amount=Decimal("100.0000"),
        fee_amount=Decimal("0.0000"),
        biz_time=ts,
        raw_status="PAID",
    )
    h_usd = _compute_dedup_hash(
        data_source_id=ds_id,
        business_key="ORD-1",
        trans_type="SALE",
        currency="USD",
        gross_amount=Decimal("100.0000"),
        fee_amount=Decimal("0.0000"),
        biz_time=ts,
        raw_status="PAID",
    )
    assert h_cny != h_usd

    # Mixed-currency batch MUST be rejected
    mixed_csv = (
        "order_no,amount,currency,status,biz_time\n"
        "O-1,100.0000,CNY,PAID,2026-12-15 10:00:00\n"
        "O-2,100.0000,USD,PAID,2026-12-15 10:05:00\n"
    ).encode("utf-8")
    with pytest.raises(ValueError, match="Mixed currencies"):
        standardize_file(
            mixed_csv,
            data_source_id=ds_id,
            system_type="ORDER",
            source_timezone="Asia/Shanghai",
            default_currency="CNY",
            file_format="CSV",
            header_row_index=0,
            column_mappings={
                "business_key": "order_no",
                "gross_amount": "amount",
                "currency": "currency",
                "raw_status": "status",
                "biz_time": "biz_time",
            },
            status_mappings={"PAID": "PAID"},
        )

    # Engine MUST NEVER match 100 USD with 100 CNY
    rule = ReconRuleConfig(recon_scope="ORDER_PAYMENT", enable_1_to_n=True, enable_n_to_1=True, enable_subset_match=True)
    res = run_reconciliation(
        [_tx("O-FX", "100.0000", currency="USD")],
        [_tx("P-FX", "100.0000", parent_key="O-FX", currency="CNY", system_type="PAYMENT")],
        rule,
    )
    assert res.matched_count == 0
    assert len(res.matches) == 0
    assert len(res.exceptions) == 2


@pytest.mark.asyncio
async def test_rx03_api_rejects_cross_currency_recon_job(client: AsyncClient):
    users = await _bootstrap_tenant_users(client, "rx03")
    oms_id, oms_tpl = await _create_source_and_template(
        client, users["admin"], code="OMS_USD", sys_type="ORDER", default_currency="USD"
    )
    pay_id, pay_tpl = await _create_source_and_template(
        client, users["admin"], code="PAY_CNY", sys_type="PAYMENT", default_currency="CNY"
    )

    b_oms = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": oms_id, "mapping_template_id": oms_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("oms.csv", b"order_no,amount,status,biz_time\nO-1,100.00,PAID,2026-12-15 10:00:00\n", "text/csv")},
        )
    ).json()["data"]["id"]
    b_pay = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": pay_id, "mapping_template_id": pay_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("pay.csv", b"pay_no,order_no,amount,status,biz_time\nP-1,O-1,100.00,SUCCESS,2026-12-15 10:00:05\n", "text/csv")},
        )
    ).json()["data"]["id"]

    rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=users["admin"],
            json={"name": "FX Rule", "recon_scope": "ORDER_PAYMENT", "left_source_id": oms_id, "right_source_id": pay_id},
        )
    ).json()["data"]["id"]

    job_resp = await client.post(
        "/api/v1/reconciliation/jobs",
        headers={**users["op"], "Idempotency-Key": str(uuid4())},
        json={
            "rule_id": rule_id,
            "biz_date_start": "2026-12-15",
            "biz_date_end": "2026-12-15",
            "input_batch_ids": {"left": [b_oms], "right": [b_pay]},
        },
    )
    assert job_resp.status_code == 422


# ---------------------------------------------------------------------------
# RX04: Main pool strictly filtered by job biz_date_start / biz_date_end
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rx04_main_pool_date_filter_single_day_cross_month_and_boundaries(client: AsyncClient):
    users = await _bootstrap_tenant_users(client, "rx04")
    oms_id, oms_tpl = await _create_source_and_template(client, users["admin"], code="OMS", sys_type="ORDER")
    pay_id, pay_tpl = await _create_source_and_template(client, users["admin"], code="PAY", sys_type="PAYMENT")

    # Multi-day batch spanning Nov 29 -> Dec 2 with exact boundary timestamps (Asia/Shanghai)
    oms_csv = (
        "order_no,amount,status,biz_time\n"
        "O-NOV29,10.0000,PAID,2026-11-29 23:59:59\n"
        "O-NOV30-START,100.0000,PAID,2026-11-30 00:00:00\n"
        "O-NOV30-END,200.0000,PAID,2026-11-30 23:59:59\n"
        "O-DEC01-START,300.0000,PAID,2026-12-01 00:00:00\n"
        "O-DEC02,40.0000,PAID,2026-12-02 00:00:00\n"
    ).encode("utf-8")
    pay_csv = (
        "pay_no,order_no,amount,status,biz_time\n"
        "P-NOV29,O-NOV29,10.0000,SUCCESS,2026-11-29 23:59:59\n"
        "P-NOV30-START,O-NOV30-START,100.0000,SUCCESS,2026-11-30 00:00:01\n"
        "P-NOV30-END,O-NOV30-END,200.0000,SUCCESS,2026-11-30 23:59:59\n"
        "P-DEC01-START,O-DEC01-START,300.0000,SUCCESS,2026-12-01 00:00:01\n"
        "P-DEC02,O-DEC02,40.0000,SUCCESS,2026-12-02 00:00:01\n"
    ).encode("utf-8")

    b_oms = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": oms_id, "mapping_template_id": oms_tpl, "business_date_start": "2026-11-29", "business_date_end": "2026-12-02"},
            files={"file": ("oms_span.csv", oms_csv, "text/csv")},
        )
    ).json()["data"]["id"]
    b_pay = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": pay_id, "mapping_template_id": pay_tpl, "business_date_start": "2026-11-29", "business_date_end": "2026-12-02"},
            files={"file": ("pay_span.csv", pay_csv, "text/csv")},
        )
    ).json()["data"]["id"]

    rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=users["admin"],
            json={"name": "Date Filter Rule", "recon_scope": "ORDER_PAYMENT", "left_source_id": oms_id, "right_source_id": pay_id},
        )
    ).json()["data"]["id"]

    # 1) Single-day job on 2026-11-30: only O-NOV30-START (00:00:00) & O-NOV30-END (23:59:59) -> total 300.0000
    j_single = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            json={
                "rule_id": rule_id,
                "biz_date_start": "2026-11-30",
                "biz_date_end": "2026-11-30",
                "input_batch_ids": {"left": [b_oms], "right": [b_pay]},
            },
        )
    ).json()["data"]
    assert j_single["left_total_count"] == 2
    assert j_single["left_total_amount"] == "300.0000"
    assert j_single["matched_count"] == 2

    # 2) Cross-month job 2026-11-30 .. 2026-12-01: 3 rows -> total 600.0000 (Nov 29 & Dec 2 excluded)
    j_cross = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            json={
                "rule_id": rule_id,
                "biz_date_start": "2026-11-30",
                "biz_date_end": "2026-12-01",
                "input_batch_ids": {"left": [b_oms], "right": [b_pay]},
            },
        )
    ).json()["data"]
    assert j_cross["left_total_count"] == 3
    assert j_cross["left_total_amount"] == "600.0000"
    assert j_cross["matched_count"] == 3


# ---------------------------------------------------------------------------
# RX05 & RX06: Partial adjustment recovery (no 409 lock), void, PENDING_REVERIFY filter
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rx05_and_rx06_partial_adjustment_recovery_void_and_pending_reverify_filter(client: AsyncClient):
    users = await _bootstrap_tenant_users(client, "rx05")
    oms_id, oms_tpl = await _create_source_and_template(client, users["admin"], code="OMS", sys_type="ORDER")
    pay_id, pay_tpl = await _create_source_and_template(client, users["admin"], code="PAY", sys_type="PAYMENT")

    b_oms = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": oms_id, "mapping_template_id": oms_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("oms.csv", b"order_no,amount,status,biz_time\nO-PART,100.0000,PAID,2026-12-15 10:00:00\nO-VOID,80.0000,PAID,2026-12-15 10:05:00\n", "text/csv")},
        )
    ).json()["data"]["id"]
    b_pay = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": pay_id, "mapping_template_id": pay_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("pay.csv", b"pay_no,order_no,amount,status,biz_time\nP-NONE,O-NONE,1.0000,SUCCESS,2026-12-15 10:00:00\n", "text/csv")},
        )
    ).json()["data"]["id"]

    rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=users["admin"],
            json={"name": "Part Rule", "recon_scope": "ORDER_PAYMENT", "left_source_id": oms_id, "right_source_id": pay_id},
        )
    ).json()["data"]["id"]
    job_id = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            json={"rule_id": rule_id, "biz_date_start": "2026-12-15", "biz_date_end": "2026-12-15", "input_batch_ids": {"left": [b_oms], "right": [b_pay]}},
        )
    ).json()["data"]["id"]

    excs = (await client.get(f"/api/v1/exceptions?job_id={job_id}", headers=users["op"])).json()["data"]["items"]
    by_key = {e["primary_business_key"]: e for e in excs}
    exc_part = by_key["O-PART"]
    exc_void = by_key["O-VOID"]

    # Propose partial adjustment 40.0000 against 100.0000
    r1 = (
        await client.post(
            f"/api/v1/exceptions/{exc_part['id']}/resolutions",
            headers=users["op"],
            json={"action_type": "MANUAL_ADJUSTMENT", "adjustment_amount": "40.0000", "reason": "First tranche"},
        )
    ).json()["data"]
    assert (
        await client.post(
            f"/api/v1/approvals/{r1['id']}/decision",
            headers=users["l1"],
            json={"decision": "APPROVED"},
        )
    ).status_code == 200

    # RX06: filter by PENDING_REVERIFY (and legacy APPROVED alias) returns exc_part
    filt_pr = (await client.get(f"/api/v1/exceptions?job_id={job_id}&status=PENDING_REVERIFY", headers=users["op"])).json()["data"]["items"]
    assert [e["id"] for e in filt_pr] == [exc_part["id"]]
    filt_alias = (await client.get(f"/api/v1/exceptions?job_id={job_id}&status=APPROVED", headers=users["op"])).json()["data"]["items"]
    assert [e["id"] for e in filt_alias] == [exc_part["id"]]

    # Reverify partial adjustment -> FAILED with after_diff=60.0000, persists remaining 60.0000 and re-opens exception
    rv1 = (await client.post(f"/api/v1/exceptions/{exc_part['id']}/reverify", headers=users["op"])).json()["data"]
    assert rv1["verify_result"] == "FAILED"
    assert rv1["after_diff_amount"] == "60.0000"

    det_mid = (await client.get(f"/api/v1/exceptions/{exc_part['id']}", headers=users["op"])).json()["data"]
    assert det_mid["exception"]["status"] == "OPEN"
    assert det_mid["exception"]["diff_amount"] == "60.0000"

    # Follow-up proposal for remaining 60.0000 MUST succeed (NO 409 lock!)
    r2_resp = await client.post(
        f"/api/v1/exceptions/{exc_part['id']}/resolutions",
        headers=users["op"],
        json={"action_type": "MANUAL_ADJUSTMENT", "adjustment_amount": "60.0000", "reason": "Second tranche"},
    )
    assert r2_resp.status_code == 200, r2_resp.text
    r2 = r2_resp.json()["data"]
    assert (
        await client.post(
            f"/api/v1/approvals/{r2['id']}/decision",
            headers=users["l1"],
            json={"decision": "APPROVED"},
        )
    ).status_code == 200
    rv2 = (await client.post(f"/api/v1/exceptions/{exc_part['id']}/reverify", headers=users["op"])).json()["data"]
    assert rv2["verify_result"] == "PASSED"
    assert rv2["after_diff_amount"] == "0.0000"

    # Also test voiding an APPROVED REQUEST_REIMPORT resolution to recover without 409
    r_v1 = (
        await client.post(
            f"/api/v1/exceptions/{exc_void['id']}/resolutions",
            headers=users["op"],
            json={"action_type": "REQUEST_REIMPORT", "adjustment_amount": "0.0000", "reason": "Try reimport"},
        )
    ).json()["data"]
    assert (
        await client.post(
            f"/api/v1/approvals/{r_v1['id']}/decision",
            headers=users["l1"],
            json={"decision": "APPROVED"},
        )
    ).status_code == 200

    void_resp = await client.post(
        f"/api/v1/exceptions/{exc_void['id']}/resolutions/{r_v1['id']}/void",
        headers=users["op"],
        json={"reason": "Vendor cannot re-export; switching to manual adjustment"},
    )
    assert void_resp.status_code == 200, void_resp.text
    assert void_resp.json()["data"]["status"] == "VOIDED"

    # Now submitting a replacement resolution MUST succeed (200)
    r_v2 = await client.post(
        f"/api/v1/exceptions/{exc_void['id']}/resolutions",
        headers=users["op"],
        json={"action_type": "MANUAL_ADJUSTMENT", "adjustment_amount": "80.0000", "reason": "Manual adjustment"},
    )
    assert r_v2.status_code == 200, r_v2.text


# ---------------------------------------------------------------------------
# RX07: Confirm JSON float precision preservation
# ---------------------------------------------------------------------------


def test_rx07_json_exact_decimal_no_float64_drift():
    payload = json.dumps(
        {
            "records": [
                {"order_no": "J-1", "amount": 0.1, "status": "PAID", "biz_time": "2026-12-15 10:00:00"},
                {"order_no": "J-2", "amount": 0.2, "status": "PAID", "biz_time": "2026-12-15 10:01:00"},
                {"order_no": "J-3", "amount": 999999999999.1234, "status": "PAID", "biz_time": "2026-12-15 10:02:00"},
            ]
        }
    ).encode("utf-8")
    res = standardize_file(
        payload,
        data_source_id=uuid4(),
        system_type="ORDER",
        source_timezone="Asia/Shanghai",
        default_currency="CNY",
        file_format="JSON",
        header_row_index=0,
        column_mappings={"business_key": "order_no", "gross_amount": "amount", "raw_status": "status", "biz_time": "biz_time"},
        status_mappings={"PAID": "PAID"},
    )
    assert res.error_rows == 0
    assert res.total_amount == Decimal("999999999999.4234")


# ---------------------------------------------------------------------------
# RX08: Commit ColdArchiveRecord BEFORE pruning hot files
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rx08_commit_before_prune_preserves_hot_files_on_db_commit_failure(
    client: AsyncClient, tmp_path: Path, monkeypatch
):
    archive_dir = tmp_path / "cold_rx08"
    monkeypatch.setenv("COLD_ARCHIVE_ROOT", str(archive_dir))
    get_settings.cache_clear()

    try:
        users = await _bootstrap_tenant_users(client, "rx08")
        oms_id, oms_tpl = await _create_source_and_template(client, users["admin"], code="OMS", sys_type="ORDER")
        old_date = (date.today() - timedelta(days=120)).isoformat()

        up = await client.post(
            "/api/v1/imports/upload",
            headers={**users["op"], "Idempotency-Key": str(uuid4())},
            data={"data_source_id": oms_id, "mapping_template_id": oms_tpl, "business_date_start": old_date, "business_date_end": old_date},
            files={"file": ("oms_old.csv", f"order_no,amount,status,biz_time\nO-1,100.0000,PAID,{old_date} 10:00:00\n".encode("utf-8"), "text/csv")},
        )
        assert up.status_code == 200, up.text
        batch_id = UUID(up.json()["data"]["id"])
        tenant_id = UUID(users["tenant_id"])

        with SyncSessionLocal() as s:
            batch = s.scalar(select(ImportBatch).where(ImportBatch.id == batch_id))
            assert batch is not None
            hot_parquet = Path(batch.parquet_path)
            hot_raw = Path(batch.file_storage_path)
            assert hot_parquet.is_file() and hot_raw.is_file()

            real_commit = s.commit
            call_count = {"n": 0}

            def failing_first_commit():
                call_count["n"] += 1
                if call_count["n"] == 1:
                    raise RuntimeError("Simulated DB commit failure")
                return real_commit()

            backend = LocalColdArchiveBackend(archive_dir)
            with patch.object(s, "commit", side_effect=failing_first_commit):
                res = archive_single_batch_sync(
                    s,
                    tenant_id=tenant_id,
                    batch=batch,
                    backend=backend,
                    prune_hot_files=True,
                )
            assert res["outcome"] == "FAILED"
            # CRITICAL INVARIANT: hot files MUST NOT have been deleted before DB commit succeeded!
            assert hot_parquet.is_file(), "Hot parquet was deleted before DB commit succeeded!"
            assert hot_raw.is_file(), "Hot raw file was deleted before DB commit succeeded!"
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# RX09: Scheduled archive excludes already-verified batches and advances past 50
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rx09_scheduled_archive_excludes_verified_batches_and_reaches_51_plus(
    client: AsyncClient, tmp_path: Path, monkeypatch
):
    archive_dir = tmp_path / "cold_rx09"
    monkeypatch.setenv("COLD_ARCHIVE_ROOT", str(archive_dir))
    get_settings.cache_clear()

    try:
        users = await _bootstrap_tenant_users(client, "rx09")
        oms_id, oms_tpl = await _create_source_and_template(client, users["admin"], code="OMS", sys_type="ORDER")
        tenant_id = UUID(users["tenant_id"])

        # Upload 3 old batches (and test with limit=2 so batch #3 is beyond the first page!)
        batch_ids: list[UUID] = []
        for idx in range(3):
            b_date = (date.today() - timedelta(days=120 - idx)).isoformat()
            up = await client.post(
                "/api/v1/imports/upload",
                headers={**users["op"], "Idempotency-Key": str(uuid4())},
                data={"data_source_id": oms_id, "mapping_template_id": oms_tpl, "business_date_start": b_date, "business_date_end": b_date},
                files={"file": (f"oms_{idx}.csv", f"order_no,amount,status,biz_time\nO-{idx},10.0000,PAID,{b_date} 10:00:00\n".encode("utf-8"), "text/csv")},
            )
            assert up.status_code == 200, up.text
            batch_ids.append(UUID(up.json()["data"]["id"]))

        # Run 1 with limit=2 -> archives batch 0 and batch 1
        with SyncSessionLocal() as s:
            r1 = run_tenant_cold_archive_sync(s, tenant_id=tenant_id, retention_days=90, limit=2)
            assert r1["archived"] == 2

        # Run 2 with limit=2 -> MUST exclude already VERIFIED batch 0 & 1 and archive batch 2!
        with SyncSessionLocal() as s:
            r2 = run_tenant_cold_archive_sync(s, tenant_id=tenant_id, retention_days=90, limit=2)
            assert r2["archived"] == 1
            assert r2["details"][0]["batch_id"] == str(batch_ids[2])

            verified_cnt = len(
                s.scalars(
                    select(ColdArchiveRecord.id).where(
                        ColdArchiveRecord.tenant_id == tenant_id,
                        ColdArchiveRecord.status == "VERIFIED",
                    )
                ).all()
            )
            assert verified_cnt == 3
    finally:
        get_settings.cache_clear()
