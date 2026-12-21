"""Phase 2 Golden Dataset tests for deterministic DuckDB reconciliation engine."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from app.engines.reconciler.engine import (
    ReconRuleConfig,
    ReconTxRecord,
    run_reconciliation,
)


def _tx(
    key: str,
    amount: str,
    *,
    parent_key: str | None = None,
    ext_key: str | None = None,
    trans_type: str = "SALE",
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
    )


def test_golden_1_to_1_exact_tolerance_amount_diff_and_status_diff():
    rule = ReconRuleConfig(recon_scope="ORDER_PAYMENT", amount_tolerance=Decimal("0.0100"))
    left = [
        _tx("O1", "100.0000"),
        _tx("O2", "200.0000"),
        _tx("O3", "100.0000"),
        _tx("O4", "320.0000", status="CANCELLED"),
    ]
    right = [
        _tx("P1", "100.0000", parent_key="O1", status="SETTLED", system_type="PAYMENT"),
        _tx("P2", "199.9900", parent_key="O2", status="PAID", system_type="PAYMENT"),
        _tx("P3", "94.0000", parent_key="O3", status="PAID", system_type="PAYMENT"),
        _tx("P4", "320.0000", parent_key="O4", status="PAID", system_type="PAYMENT"),
    ]
    res = run_reconciliation(left, right, rule)

    statuses = {m.match_key_value: m.match_status for m in res.matches}
    assert statuses == {
        "O1": "EXACT_MATCH",
        "O2": "TOLERANCE_MATCH",
        "O3": "AMOUNT_DIFF",
        "O4": "STATUS_DIFF",
    }
    exc_map = {e.primary_business_key: e for e in res.exceptions}
    assert set(exc_map.keys()) == {"O3", "O4"}
    assert exc_map["O3"].diff_amount == Decimal("6.0000")
    assert exc_map["O4"].exception_type == "STATUS_DIFF"
    assert res.matched_count == 2
    assert res.matched_amount == Decimal("300.0000")


def test_golden_1_to_n_split_payment_and_partial_refund():
    rule = ReconRuleConfig(recon_scope="ORDER_PAYMENT")
    left = [
        _tx("O-SPLIT", "500.0000", status="PAID"),
        _tx("O-PREF", "380.0000", status="PARTIAL_REFUND"),
    ]
    right = [
        _tx("P-A", "300.0000", parent_key="O-SPLIT", status="PAID", system_type="PAYMENT"),
        _tx("P-B", "200.0000", parent_key="O-SPLIT", status="PAID", system_type="PAYMENT"),
        _tx("P-C", "500.0000", parent_key="O-PREF", status="PAID", system_type="PAYMENT"),
        _tx("R-C", "-120.0000", parent_key="O-PREF", trans_type="REFUND", status="REFUNDED", system_type="PAYMENT"),
    ]
    res = run_reconciliation(left, right, rule)

    assert len(res.exceptions) == 0
    assert len(res.matches) == 2
    assert all(m.match_relation == "ONE_TO_MANY" and m.match_status == "EXACT_MATCH" for m in res.matches)
    assert res.matched_amount == Decimal("880.0000")


def test_golden_n_to_1_merged_payment_exact_and_diff():
    rule = ReconRuleConfig(recon_scope="ORDER_PAYMENT")
    left = [
        # Exact N:1 (100 + 150.5 + 49.5 == 300)
        _tx("O-M1", "100.0000", ext_key="PAY-M"),
        _tx("O-M2", "150.5000", ext_key="PAY-M"),
        _tx("O-M3", "49.5000", ext_key="PAY-M"),
        # Diff N:1 (100 + 200 != 290)
        _tx("O-D1", "100.0000", ext_key="PAY-D"),
        _tx("O-D2", "200.0000", ext_key="PAY-D"),
    ]
    right = [
        _tx("PAY-M", "300.0000", system_type="PAYMENT"),
        _tx("PAY-D", "290.0000", system_type="PAYMENT"),
    ]
    res = run_reconciliation(left, right, rule)
    by_key = {m.match_key_value: m for m in res.matches}
    assert by_key["PAY-M"].match_relation == "MANY_TO_ONE"
    assert by_key["PAY-M"].match_status == "EXACT_MATCH"
    assert len(by_key["PAY-M"].items) == 4  # 3 orders + 1 payment

    assert by_key["PAY-D"].match_relation == "MANY_TO_ONE"
    assert by_key["PAY-D"].match_status == "AMOUNT_DIFF"
    assert by_key["PAY-D"].diff_amount == Decimal("10.0000")
    assert len(res.exceptions) == 1
    assert res.exceptions[0].diff_amount == Decimal("10.0000")


def test_golden_s0_duplicate_conflict_and_s4_subset_sum_candidate():
    rule = ReconRuleConfig(recon_scope="ORDER_PAYMENT", enable_subset_match=True)
    left = [
        _tx("O-DUP", "100.0000", dup_flag="KEY_CONFLICT"),
        _tx("O-S1", "40.0000", counterparty="SHOP_Z", hour=10),
        _tx("O-S2", "60.0000", counterparty="SHOP_Z", hour=11),
        _tx("O-S3", "15.0000", counterparty="SHOP_Z", hour=12),
    ]
    right = [
        _tx("P-BANK", "100.0000", counterparty="SHOP_Z", hour=14, system_type="PAYMENT"),
    ]
    res = run_reconciliation(left, right, rule)
    exc_types = {e.primary_business_key: e.exception_type for e in res.exceptions}
    assert exc_types["O-DUP"] == "DUPLICATE_DATA"
    # Subset-sum finds O-S1 + O-S2 = 100.0000 but MUST mark CANDIDATE_PENDING (never auto-closed)
    assert exc_types["P-BANK"] == "AMBIGUOUS_MATCH"
    cand = [m for m in res.matches if m.match_stage == "S4_SUBSET"]
    assert len(cand) == 1
    assert cand[0].match_status == "CANDIDATE_PENDING"
    assert res.matched_count == 0


def test_golden_s5_cross_period_t_plus_1_and_unilateral_missing_severities():
    rule = ReconRuleConfig(recon_scope="ORDER_PAYMENT", cross_period_days=1)
    left = [
        _tx("O-CP", "500.0000", biz_date=date(2026, 12, 15)),
        _tx("O-BIG", "60000.0000", biz_date=date(2026, 12, 15)),
    ]
    right = [
        _tx("P-EXTRA", "15000.0000", biz_date=date(2026, 12, 15), system_type="PAYMENT"),
    ]
    adj_right = [
        _tx("P-CP", "500.0000", parent_key="O-CP", biz_date=date(2026, 12, 16), system_type="PAYMENT"),
    ]
    res = run_reconciliation(left, right, rule, adjacent_right=adj_right)
    by_key = {e.primary_business_key: e for e in res.exceptions}
    assert by_key["O-CP"].exception_type == "CROSS_PERIOD"
    assert by_key["O-CP"].severity == "LOW"
    assert by_key["O-BIG"].exception_type == "MISSING_RIGHT"
    assert by_key["O-BIG"].severity == "CRITICAL"  # > 50,000
    assert by_key["P-EXTRA"].exception_type == "MISSING_LEFT"
    assert by_key["P-EXTRA"].severity == "HIGH"  # > 10,000 and <= 50,000


def test_golden_s6_three_way_composite_risks_and_independent_payment_erp():
    # Independent PAYMENT_ERP 2-way scope (confirmed requirement #2)
    pe_rule = ReconRuleConfig(
        recon_scope="PAYMENT_ERP",
        match_key_config={"s1_left_key": "business_key", "s1_right_key": "external_ref_key"},
    )
    pe_res = run_reconciliation(
        [_tx("PAY-1", "800.0000", status="SETTLED", system_type="PAYMENT")],
        [_tx("ERP-1", "800.0000", ext_key="PAY-1", status="SHIPPED", system_type="ERP")],
        pe_rule,
    )
    assert pe_res.matched_count == 1
    assert len(pe_res.exceptions) == 0

    # THREE_WAY composite risk detection
    tw_rule = ReconRuleConfig(recon_scope="THREE_WAY")
    orders = [
        _tx("ORD-RISK-1", "300.0000", status="REFUNDED"),
        _tx("ORD-RISK-2", "200.0000", status="PAID"),
    ]
    payments = [
        _tx("PAY-R1", "300.0000", parent_key="ORD-RISK-1", status="REFUNDED", system_type="PAYMENT"),
        _tx("PAY-R2", "200.0000", parent_key="ORD-RISK-2", status="PAID", system_type="PAYMENT"),
    ]
    erps = [
        _tx("ERP-R1", "300.0000", parent_key="ORD-RISK-1", status="SHIPPED", system_type="ERP"),
        # ORD-RISK-2 missing ERP fulfillment
    ]
    tw_res = run_reconciliation(orders, payments, tw_rule, third_records=erps)
    tw_excs = [e for e in tw_res.exceptions if e.exception_type == "THREE_WAY_MISMATCH"]
    risk_by_key = {e.primary_business_key: (e.severity, e.diff_detail["risk_pattern"]) for e in tw_excs}
    assert risk_by_key["ORD-RISK-1"] == ("CRITICAL", "PAYMENT_REFUNDED_BUT_ERP_SHIPPED")
    assert risk_by_key["ORD-RISK-2"] == ("HIGH", "PAID_BUT_ERP_FULFILLMENT_MISSING")


@pytest.mark.asyncio
async def test_phase2_api_rule_job_resume_and_report_export(client):
    # Bootstrap tenant
    t_code = f"p2_{uuid4().hex[:6]}"
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": t_code,
            "tenant_name": "Phase2 Corp",
            "admin_email": "admin@p2.com",
            "admin_name": "P2 Admin",
            "admin_password": "Password123!",
        },
    )
    h = {"Authorization": f"Bearer {boot.json()['data']['access_token']}"}

    async def mk_ds(code, st):
        return (
            await client.post(
                "/api/v1/data-sources",
                headers=h,
                json={"code": code, "name": code, "system_type": st, "timezone": "Asia/Shanghai", "default_currency": "CNY"},
            )
        ).json()["data"]["id"]

    oms_id = await mk_ds("OMS", "ORDER")
    pay_id = await mk_ds("PAY", "PAYMENT")

    async def mk_tpl(ds_id, name, cols, st_map):
        return (
            await client.post(
                "/api/v1/mapping-templates",
                headers=h,
                json={
                    "data_source_id": ds_id,
                    "name": name,
                    "file_format": "CSV",
                    "header_row_index": 0,
                    "column_mappings": cols,
                    "status_mappings": st_map,
                    "sign_rules": {},
                },
            )
        ).json()["data"]["id"]

    oms_tpl = await mk_tpl(
        oms_id,
        "oms_tpl",
        {"business_key": "order_no", "gross_amount": "amount", "raw_status": "status", "biz_time": "paid_at"},
        {"PAID": "PAID"},
    )
    pay_tpl = await mk_tpl(
        pay_id,
        "pay_tpl",
        {
            "business_key": "pay_no",
            "parent_business_key": "order_no",
            "gross_amount": "amount",
            "fee_amount": "fee",
            "raw_status": "status",
            "biz_time": "settled_at",
        },
        {"SUCCESS": "SETTLED"},
    )

    oms_csv = (
        "order_no,amount,status,paid_at\n"
        "O-1,1000.0000,PAID,2026-12-15 09:00:00\n"
        "O-2,500.0000,PAID,2026-12-15 10:00:00\n"
    ).encode("utf-8")
    pay_csv = (
        "pay_no,order_no,amount,fee,status,settled_at\n"
        "P-1,O-1,1000.0000,6.0000,SUCCESS,2026-12-15 09:00:03\n"
        "P-2A,O-2,300.0000,1.8000,SUCCESS,2026-12-15 10:00:02\n"
        "P-2B,O-2,200.0000,1.2000,SUCCESS,2026-12-15 10:00:05\n"
    ).encode("utf-8")

    b_oms = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**h, "Idempotency-Key": str(uuid4())},
            data={"data_source_id": oms_id, "mapping_template_id": oms_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("oms.csv", oms_csv, "text/csv")},
        )
    ).json()["data"]["id"]
    b_pay = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**h, "Idempotency-Key": str(uuid4())},
            data={"data_source_id": pay_id, "mapping_template_id": pay_tpl, "business_date_start": "2026-12-15", "business_date_end": "2026-12-15"},
            files={"file": ("pay.csv", pay_csv, "text/csv")},
        )
    ).json()["data"]["id"]

    rule_res = await client.post(
        "/api/v1/reconciliation/rules",
        headers=h,
        json={
            "name": "OMS vs PAY",
            "recon_scope": "ORDER_PAYMENT",
            "left_source_id": oms_id,
            "right_source_id": pay_id,
            "amount_field": "gross_amount",
            "amount_tolerance": "0.0000",
        },
    )
    assert rule_res.status_code == 200
    rule_id = rule_res.json()["data"]["id"]

    job_idem = str(uuid4())
    job_res = await client.post(
        "/api/v1/reconciliation/jobs",
        headers={**h, "Idempotency-Key": job_idem},
        json={
            "rule_id": rule_id,
            "biz_date_start": "2026-12-15",
            "biz_date_end": "2026-12-15",
            "input_batch_ids": {"left": [b_oms], "right": [b_pay]},
        },
    )
    assert job_res.status_code == 200
    job = job_res.json()["data"]
    assert job["status"] == "COMPLETED"
    assert job["matched_count"] == 2
    assert job["matched_amount"] == "1500.0000"
    assert job["exception_count"] == 0
    assert job["net_diff_amount"] == "0.0000"

    # Idempotent replay returns same job
    replay = await client.post(
        "/api/v1/reconciliation/jobs",
        headers={**h, "Idempotency-Key": job_idem},
        json={
            "rule_id": rule_id,
            "biz_date_start": "2026-12-15",
            "biz_date_end": "2026-12-15",
            "input_batch_ids": {"left": [b_oms], "right": [b_pay]},
        },
    )
    assert replay.json()["data"]["id"] == job["id"]

    matches = (await client.get(f"/api/v1/reconciliation/jobs/{job['id']}/matches", headers=h)).json()["data"]
    assert matches["total"] == 2
    rels = {m["match_relation"] for m in matches["items"]}
    assert rels == {"ONE_TO_ONE", "ONE_TO_MANY"}

    report = (await client.get(f"/api/v1/reconciliation/jobs/{job['id']}/report", headers=h)).json()["data"]
    assert report["match_rate_pct"] == "100.00%"

    csv_rep = await client.get(f"/api/v1/reconciliation/jobs/{job['id']}/report?format=csv", headers=h)
    assert csv_rep.status_code == 200
    assert "exception_id" in csv_rep.text
