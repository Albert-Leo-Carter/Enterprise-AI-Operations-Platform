"""ReconcileX V1.2.1 Live Full-Stack End-to-End Integration Verification Script.

Exercises the REAL production stack over HTTP (Nginx :8088 -> FastAPI -> PG16 + Redis 7 +
4 Celery Workers: q_ingest, q_reconcile, q_ai_analysis, q_reverify):
  Phase 1: Health probes, external /metrics 403 boundary, unauth 401 gates
  Phase 2: Multi-role Auth, RBAC 403 enforcement & PERMISSION_DENIED audit
  Phase 3: V1.0 DataSources, Mapping Preview, Async Upload (1:1, 1:N, N:1, Dupes, Anomalies),
           SHA-256 Duplicate Block, THREE_WAY DuckDB Reconciliation & Analytics Overview
  Phase 4: V1.1 Async AI Analysis, Clustering, High-Risk (>50k) L1+L2 Dual Approval & SoD,
           Reverification, and T+1 Cross-Period Carryover Auto-Settlement
  Phase 5: V1.2 MultiFernet Webhook Connector, Invalid Signature 401, Signed Push & Replay Idempotency
  Phase 6: V1.2.1 Ops-Health Snapshot, Closed-Loop Archive Guard, ZSTD Archive & DuckDB 0.0000 Verify
  Phase 7: Unbroken Append-Only Audit Trail Verification
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import time
from datetime import date, timedelta
from uuid import uuid4

import httpx

BASE_URL = os.getenv("E2E_BASE_URL", "http://127.0.0.1:8088").rstrip("/")
TENANT_CODE = os.getenv("E2E_TENANT_CODE", "demo_tenant")
PASSWORD = os.getenv("E2E_PASSWORD", "")
ADMIN_EMAIL = os.getenv("E2E_ADMIN_EMAIL", "admin@example.com")
OP_EMAIL = os.getenv("E2E_OP_EMAIL", "op@example.com")
L1_EMAIL = os.getenv("E2E_L1_EMAIL", "l1@example.com")
L2_EMAIL = os.getenv("E2E_L2_EMAIL", "l2@example.com")

if not PASSWORD and __name__ == "__main__":
    raise SystemExit("E2E_PASSWORD environment variable must be set before running live E2E verification.")


def _hdr(token: str, idem: bool = False) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"}
    if idem:
        h["Idempotency-Key"] = f"e2e-{uuid4().hex[:20]}"
    return h


def _login(client: httpx.Client, email: str, password: str = PASSWORD) -> str:
    r = client.post(
        f"{BASE_URL}/api/v1/auth/login",
        json={"tenant_code": TENANT_CODE, "email": email, "password": password},
    )
    assert r.status_code == 200, f"Login failed for {email}: {r.status_code} {r.text}"
    return r.json()["data"]["access_token"]


def _poll_batch_completed(client: httpx.Client, token: str, batch_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"{BASE_URL}/api/v1/imports/{batch_id}", headers=_hdr(token))
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        if data["status"] == "COMPLETED":
            return data
        if data["status"] == "FAILED":
            raise AssertionError(f"Batch {batch_id} FAILED: {data.get('error_summary')}")
        time.sleep(0.4)
    raise AssertionError(f"Batch {batch_id} timed out waiting for COMPLETED")


def _poll_job_completed(client: httpx.Client, token: str, job_id: str, timeout: float = 45.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"{BASE_URL}/api/v1/reconciliation/jobs/{job_id}", headers=_hdr(token))
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        if data["status"] == "COMPLETED":
            return data
        if data["status"] == "FAILED":
            raise AssertionError(f"Recon job {job_id} FAILED: {data}")
        time.sleep(0.5)
    raise AssertionError(f"Recon job {job_id} timed out waiting for COMPLETED")


def _poll_ai_completed(
    client: httpx.Client, token: str, exc_id: str, run_id: str | None = None, timeout: float = 30.0
) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"{BASE_URL}/api/v1/exceptions/{exc_id}/ai-analyses", headers=_hdr(token))
        assert r.status_code == 200, r.text
        items = r.json()["data"]
        for item in items:
            if (run_id is None or item["id"] == run_id) and item["status"] in ("COMPLETED", "FAILED"):
                return item
        time.sleep(0.4)
    raise AssertionError(f"AI analysis for {exc_id} timed out")


def main() -> None:
    tag = uuid4().hex[:6].upper()
    summary: dict[str, object] = {"tag": tag, "base_url": BASE_URL, "phases": {}}
    t_total = time.perf_counter()

    with httpx.Client(timeout=30.0) as client:
        # =====================================================================
        # PHASE 1: Infrastructure Health & Metrics Security Boundary
        # =====================================================================
        r_live = client.get(f"{BASE_URL}/health/live")
        assert r_live.status_code == 200 and r_live.json()["status"] == "alive"
        r_ready = client.get(f"{BASE_URL}/health/ready")
        assert r_ready.status_code == 200 and r_ready.json()["status"] == "ready"
        assert r_ready.json()["database"] == "ok" and r_ready.json()["redis"] == "ok"

        r_ext_metrics = client.get(f"{BASE_URL}/metrics")
        assert r_ext_metrics.status_code == 403, f"Expected 403 on external /metrics, got {r_ext_metrics.status_code}"

        assert client.get(f"{BASE_URL}/api/v1/archives/ops-health").status_code == 401
        assert client.get(f"{BASE_URL}/api/v1/connectors").status_code == 401
        summary["phases"]["phase1_health_and_boundary"] = "PASS"

        # =====================================================================
        # PHASE 2: Multi-Role Auth & RBAC 403 Enforcement
        # =====================================================================
        tok_admin = _login(client, ADMIN_EMAIL)
        tok_op = _login(client, OP_EMAIL)
        tok_l1 = _login(client, L1_EMAIL)
        tok_l2 = _login(client, L2_EMAIL)

        me = client.get(f"{BASE_URL}/api/v1/auth/me", headers=_hdr(tok_admin))
        assert me.status_code == 200 and me.json()["data"]["tenant_code"] == TENANT_CODE

        # Operator lacks rule:manage and datasource:manage -> MUST get 403
        assert client.post(
            f"{BASE_URL}/api/v1/archives/run", headers=_hdr(tok_op), json={"dry_run": True}
        ).status_code == 403
        assert client.get(f"{BASE_URL}/api/v1/approvals/pending", headers=_hdr(tok_op)).status_code == 403
        summary["phases"]["phase2_auth_and_rbac"] = "PASS"

        # =====================================================================
        # PHASE 3: V1.0 DataSources, Preview, Async Upload, THREE_WAY DuckDB Recon
        # =====================================================================
        def _create_ds(code: str, name: str, sys_type: str) -> str:
            r = client.post(
                f"{BASE_URL}/api/v1/data-sources",
                headers=_hdr(tok_admin),
                json={"code": code, "name": name, "system_type": sys_type},
            )
            assert r.status_code == 200, r.text
            return r.json()["data"]["id"]

        ds_ord = _create_ds(f"E2E_ORD_{tag}", f"E2E OMS {tag}", "ORDER")
        ds_pay = _create_ds(f"E2E_PAY_{tag}", f"E2E Pay {tag}", "PAYMENT")
        ds_erp = _create_ds(f"E2E_ERP_{tag}", f"E2E ERP {tag}", "ERP")

        def _create_tpl(ds_id: str, name: str, fmt: str, cols: dict, st_map: dict) -> str:
            r = client.post(
                f"{BASE_URL}/api/v1/mapping-templates",
                headers=_hdr(tok_admin),
                json={
                    "data_source_id": ds_id,
                    "name": name,
                    "file_format": fmt,
                    "header_row_index": 0,
                    "column_mappings": cols,
                    "status_mappings": st_map,
                },
            )
            assert r.status_code == 200, r.text
            return r.json()["data"]["id"]

        tpl_ord = _create_tpl(
            ds_ord,
            f"ORD_TPL_{tag}",
            "CSV",
            {
                "business_key": "order_no",
                "external_ref_key": "merge_key",
                "gross_amount": "amount",
                "raw_status": "status",
                "biz_time": "created_at",
            },
            {"PAID": "PAID"},
        )
        tpl_pay = _create_tpl(
            ds_pay,
            f"PAY_TPL_{tag}",
            "CSV",
            {
                "business_key": "pay_no",
                "parent_business_key": "order_no",
                "gross_amount": "amount",
                "fee_amount": "fee",
                "raw_status": "status",
                "biz_time": "paid_at",
            },
            {"SUCCESS": "PAID", "REFUNDED": "REFUNDED"},
        )
        tpl_pay_json = _create_tpl(
            ds_pay,
            f"PAY_WH_JSON_{tag}",
            "JSON",
            {
                "business_key": "pay_no",
                "parent_business_key": "order_no",
                "gross_amount": "amount",
                "raw_status": "status",
                "biz_time": "paid_at",
            },
            {"SUCCESS": "PAID"},
        )
        tpl_erp = _create_tpl(
            ds_erp,
            f"ERP_TPL_{tag}",
            "CSV",
            {
                "business_key": "erp_no",
                "parent_business_key": "order_no",
                "gross_amount": "amount",
                "raw_status": "status",
                "biz_time": "shipped_at",
            },
            {"SHIPPED": "SHIPPED"},
        )

        day1 = (date.today() - timedelta(days=3)).isoformat()
        day2 = (date.today() - timedelta(days=2)).isoformat()

        # Mixed Day 1 bills:
        # - E1: 1:1 exact (100.1250)
        # - E2: 1:N split payment (200.0000 -> 120.0000 + 80.0000)
        # - E3A + E3B: N:1 merged payment (60 + 40 = 100 via MERGE-{tag})
        # - E4: AMOUNT_DIFF high-risk > 50k (order 65000.0000, pay 5000.0000 -> diff 60000.0000 -> L1+L2 dual!)
        # - E5: MISSING_RIGHT carryover candidate (order 2500.0000, no Day1 pay -> arrives on Day2!)
        # - E6: THREE_WAY_MISMATCH (order PAID 300.0000, pay REFUNDED 300.0000, ERP SHIPPED 300.0000)
        # - E1 exact duplicate row + E7 KEY_CONFLICT rows
        ord_d1_csv = (
            "order_no,merge_key,amount,status,created_at\n"
            f"E1-{tag},,100.1250,PAID,{day1} 10:00:00\n"
            f"E1-{tag},,100.1250,PAID,{day1} 10:00:00\n"
            f"E2-{tag},,200.0000,PAID,{day1} 10:05:00\n"
            f"E3A-{tag},MERGE-{tag},60.0000,PAID,{day1} 10:10:00\n"
            f"E3B-{tag},MERGE-{tag},40.0000,PAID,{day1} 10:11:00\n"
            f"E4-{tag},,65000.0000,PAID,{day1} 10:15:00\n"
            f"E5-{tag},,2500.0000,PAID,{day1} 10:20:00\n"
            f"E6-{tag},,300.0000,PAID,{day1} 10:25:00\n"
            f"E7-{tag},,10.0000,PAID,{day1} 10:30:00\n"
            f"E7-{tag},,12.0000,PAID,{day1} 10:31:00\n"
        ).encode("utf-8")

        pay_d1_csv = (
            "pay_no,order_no,amount,fee,status,paid_at\n"
            f"P1-{tag},E1-{tag},100.1250,0.0000,SUCCESS,{day1} 10:00:30\n"
            f"P2A-{tag},E2-{tag},120.0000,0.0000,SUCCESS,{day1} 10:05:30\n"
            f"P2B-{tag},E2-{tag},80.0000,0.0000,SUCCESS,{day1} 10:06:00\n"
            f"MERGE-{tag},,100.0000,0.0000,SUCCESS,{day1} 10:12:00\n"
            f"P4-{tag},E4-{tag},5000.0000,0.0000,SUCCESS,{day1} 10:15:30\n"
            f"P6-{tag},E6-{tag},300.0000,0.0000,REFUNDED,{day1} 10:26:00\n"
        ).encode("utf-8")

        erp_d1_csv = (
            "erp_no,order_no,amount,status,shipped_at\n"
            f"S1-{tag},E1-{tag},100.1250,SHIPPED,{day1} 12:00:00\n"
            f"S2-{tag},E2-{tag},200.0000,SHIPPED,{day1} 12:00:00\n"
            f"S3A-{tag},E3A-{tag},60.0000,SHIPPED,{day1} 12:00:00\n"
            f"S3B-{tag},E3B-{tag},40.0000,SHIPPED,{day1} 12:00:00\n"
            f"S4-{tag},E4-{tag},65000.0000,SHIPPED,{day1} 12:00:00\n"
            f"S5-{tag},E5-{tag},2500.0000,SHIPPED,{day1} 12:00:00\n"
            f"S6-{tag},E6-{tag},300.0000,SHIPPED,{day1} 12:00:00\n"
        ).encode("utf-8")

        # Preview dry-run test
        prev = client.post(
            f"{BASE_URL}/api/v1/mapping-templates/{tpl_ord}/preview",
            headers=_hdr(tok_op),
            files={"file": (f"ord_{tag}.csv", ord_d1_csv, "text/csv")},
        )
        assert prev.status_code == 200, prev.text
        assert prev.json()["data"]["valid_rows"] == 7  # 10 rows - 1 EXACT_DUP - 2 KEY_CONFLICT

        def _upload_and_wait(ds_id: str, tpl_id: str, d_str: str, fname: str, content: bytes) -> dict:
            r = client.post(
                f"{BASE_URL}/api/v1/imports/upload",
                headers=_hdr(tok_op, idem=True),
                data={
                    "data_source_id": ds_id,
                    "mapping_template_id": tpl_id,
                    "business_date_start": d_str,
                    "business_date_end": d_str,
                },
                files={"file": (fname, content, "text/csv")},
            )
            assert r.status_code == 200, r.text
            return _poll_batch_completed(client, tok_op, r.json()["data"]["id"])

        b_ord1 = _upload_and_wait(ds_ord, tpl_ord, day1, f"ord_d1_{tag}.csv", ord_d1_csv)
        b_pay1 = _upload_and_wait(ds_pay, tpl_pay, day1, f"pay_d1_{tag}.csv", pay_d1_csv)
        b_erp1 = _upload_and_wait(ds_erp, tpl_erp, day1, f"erp_d1_{tag}.csv", erp_d1_csv)

        # Duplicate SHA-256 upload MUST be rejected (409)
        dup_up = client.post(
            f"{BASE_URL}/api/v1/imports/upload",
            headers=_hdr(tok_op, idem=True),
            data={
                "data_source_id": ds_ord,
                "mapping_template_id": tpl_ord,
                "business_date_start": day1,
                "business_date_end": day1,
            },
            files={"file": (f"ord_d1_dup_{tag}.csv", ord_d1_csv, "text/csv")},
        )
        assert dup_up.status_code == 409, f"Expected 409 duplicate SHA-256, got {dup_up.status_code}"

        # Create THREE_WAY rule and execute async Celery reconciliation
        r_rule = client.post(
            f"{BASE_URL}/api/v1/reconciliation/rules",
            headers=_hdr(tok_admin),
            json={
                "name": f"E2E Three-Way {tag}",
                "recon_scope": "THREE_WAY",
                "left_source_id": ds_ord,
                "right_source_id": ds_pay,
                "third_source_id": ds_erp,
                "amount_field": "gross_amount",
                "amount_tolerance": "0.0000",
                "enable_1_to_n": True,
                "enable_n_to_1": True,
                "cross_period_days": 1,
                "carryover_window_days": 14,
            },
        )
        assert r_rule.status_code == 200, r_rule.text
        rule_3w_id = r_rule.json()["data"]["id"]

        r_job1 = client.post(
            f"{BASE_URL}/api/v1/reconciliation/jobs",
            headers=_hdr(tok_op, idem=True),
            json={
                "rule_id": rule_3w_id,
                "input_batch_ids": {
                    "left": [b_ord1["id"]],
                    "right": [b_pay1["id"]],
                    "third": [b_erp1["id"]],
                },
                "biz_date_start": day1,
                "biz_date_end": day1,
            },
        )
        assert r_job1.status_code == 200, r_job1.text
        job1 = _poll_job_completed(client, tok_op, r_job1.json()["data"]["id"])
        assert job1["matched_count"] == 3, f"Expected 3 matched (1:1 + 1:N + N:1), got {job1}"

        # Verify server-side PG16 analytics overview responds cleanly
        r_ana = client.get(f"{BASE_URL}/api/v1/analytics/overview?days=30", headers=_hdr(tok_admin))
        assert r_ana.status_code == 200, r_ana.text
        assert r_ana.json()["data"]["engine"] == "postgresql"
        assert r_ana.json()["data"]["total_jobs"] >= 1

        # Fetch exceptions from Job 1
        r_excs = client.get(
            f"{BASE_URL}/api/v1/exceptions",
            headers=_hdr(tok_op),
            params={"job_id": job1["id"], "page_size": 50},
        )
        assert r_excs.status_code == 200, r_excs.text
        excs = r_excs.json()["data"]["items"]
        exc_types = {e["exception_type"] for e in excs}
        assert {"AMOUNT_DIFF", "STATUS_DIFF", "MISSING_RIGHT", "DUPLICATE_DATA", "THREE_WAY_MISMATCH"} <= exc_types, exc_types

        exc_high_risk = next(e for e in excs if e["primary_business_key"] == f"E4-{tag}" and e["exception_type"] == "AMOUNT_DIFF")
        exc_carryover = next(e for e in excs if e["primary_business_key"] == f"E5-{tag}" and e["exception_type"] == "MISSING_RIGHT")

        summary["phases"]["phase3_three_way_async_recon"] = {
            "status": "PASS",
            "matched_count": job1["matched_count"],
            "exception_count": job1["exception_count"],
            "exception_types": sorted(exc_types),
        }

        # =====================================================================
        # PHASE 4: V1.1 Async AI, Clustering, High-Risk L1/L2 SoD & Carryover Settle
        # =====================================================================
        # 4a. Single exception AI analysis (worker-ai queue, 202 Accepted in async prod mode)
        r_ai = client.post(f"{BASE_URL}/api/v1/exceptions/{exc_high_risk['id']}/ai-analyze", headers=_hdr(tok_op))
        assert r_ai.status_code in (200, 202), r_ai.text
        ai_data = r_ai.json().get("data")
        ai_run_id = ai_data["id"] if isinstance(ai_data, dict) else None
        ai_run = _poll_ai_completed(client, tok_op, exc_high_risk["id"], ai_run_id)
        assert ai_run["status"] == "COMPLETED", ai_run
        assert ai_run["guardrail_report"].get("passed") is True

        # 4b. Compute exception clusters
        r_cl = client.post(f"{BASE_URL}/api/v1/reconciliation/jobs/{job1['id']}/clusters/compute", headers=_hdr(tok_op))
        assert r_cl.status_code == 200 and len(r_cl.json()["data"]) >= 1

        # 4c. High-risk (>50k) L1+L2 Dual Approval + SoD enforcement
        r_prop_hr = client.post(
            f"{BASE_URL}/api/v1/exceptions/{exc_high_risk['id']}/resolutions",
            headers=_hdr(tok_op),
            json={
                "action_type": "MANUAL_ADJUSTMENT",
                "adjustment_amount": "60000.0000",
                "reason": "E2E high-risk settlement voucher verified",
                "attachments": ["voucher_e2e_60k.pdf"],
                "ai_analysis_id": ai_run["id"],
            },
        )
        assert r_prop_hr.status_code == 200, r_prop_hr.text
        res_hr = r_prop_hr.json()["data"]
        assert res_hr["required_approval_levels"] == 2
        assert res_hr["risk_level"] == "HIGH"

        # L1 approves level 1
        r_l1 = client.post(
            f"{BASE_URL}/api/v1/approvals/{res_hr['id']}/decision",
            headers=_hdr(tok_l1),
            json={"decision": "APPROVED", "comment": "L1 verified voucher"},
        )
        assert r_l1.status_code == 200, r_l1.text
        assert r_l1.json()["data"]["current_approval_level"] == 1
        assert r_l1.json()["data"]["status"] == "PENDING_APPROVAL"

        # SoD: same L1 approver CANNOT also approve L2 -> MUST be 403/409
        r_sod = client.post(
            f"{BASE_URL}/api/v1/approvals/{res_hr['id']}/decision",
            headers=_hdr(tok_l1),
            json={"decision": "APPROVED", "comment": "Attempt duplicate L2"},
        )
        assert r_sod.status_code in (403, 409), f"Expected SoD block, got {r_sod.status_code}"

        # L2 approves level 2 -> APPROVED
        r_l2 = client.post(
            f"{BASE_URL}/api/v1/approvals/{res_hr['id']}/decision",
            headers=_hdr(tok_l2),
            json={"decision": "APPROVED", "comment": "L2 final approval"},
        )
        assert r_l2.status_code == 200 and r_l2.json()["data"]["status"] == "APPROVED"

        # Reverify closes high-risk exception
        r_rev_hr = client.post(f"{BASE_URL}/api/v1/exceptions/{exc_high_risk['id']}/reverify", headers=_hdr(tok_op))
        assert r_rev_hr.status_code == 200 and r_rev_hr.json()["data"]["verify_result"] == "PASSED"

        # 4d. Cross-Period Carryover open -> Day 2 auto-settlement
        r_prop_co = client.post(
            f"{BASE_URL}/api/v1/exceptions/{exc_carryover['id']}/resolutions",
            headers=_hdr(tok_op),
            json={
                "action_type": "MARK_CROSS_PERIOD",
                "adjustment_amount": "0.0000",
                "reason": "Payment arrives T+1",
                "attachments": [],
            },
        )
        assert r_prop_co.status_code == 200, r_prop_co.text
        res_co = r_prop_co.json()["data"]
        assert client.post(
            f"{BASE_URL}/api/v1/approvals/{res_co['id']}/decision",
            headers=_hdr(tok_l1),
            json={"decision": "APPROVED", "comment": "Approve T+1 carryover"},
        ).status_code == 200
        r_rev_co = client.post(f"{BASE_URL}/api/v1/exceptions/{exc_carryover['id']}/reverify", headers=_hdr(tok_op))
        assert r_rev_co.status_code == 200 and r_rev_co.json()["data"]["verify_result"] == "PASSED"

        # Verify carryover is OPEN_CARRYOVER
        r_co_list = client.get(
            f"{BASE_URL}/api/v1/carryovers",
            headers=_hdr(tok_op),
            params={"business_key": f"E5-{tag}"},
        )
        assert r_co_list.status_code == 200
        co_items = r_co_list.json()["data"]["items"]
        assert len(co_items) == 1 and co_items[0]["status"] == "OPEN_CARRYOVER"

        # Day 2 bills: 1 fresh matched pair + delayed E5 payment arrives!
        ord_d2_csv = (
            "order_no,merge_key,amount,status,created_at\n"
            f"D2-ORD-{tag},,88.0000,PAID,{day2} 09:00:00\n"
        ).encode("utf-8")
        pay_d2_csv = (
            "pay_no,order_no,amount,fee,status,paid_at\n"
            f"D2-PAY-{tag},D2-ORD-{tag},88.0000,0.0000,SUCCESS,{day2} 09:01:00\n"
            f"P5-ARRIVE-{tag},E5-{tag},2500.0000,0.0000,SUCCESS,{day2} 09:05:00\n"
        ).encode("utf-8")
        b_ord2 = _upload_and_wait(ds_ord, tpl_ord, day2, f"ord_d2_{tag}.csv", ord_d2_csv)
        b_pay2 = _upload_and_wait(ds_pay, tpl_pay, day2, f"pay_d2_{tag}.csv", pay_d2_csv)

        r_rule_op = client.post(
            f"{BASE_URL}/api/v1/reconciliation/rules",
            headers=_hdr(tok_admin),
            json={
                "name": f"E2E OP {tag}",
                "recon_scope": "ORDER_PAYMENT",
                "left_source_id": ds_ord,
                "right_source_id": ds_pay,
                "amount_field": "gross_amount",
                "amount_tolerance": "0.0000",
                "cross_period_days": 1,
                "carryover_window_days": 14,
            },
        )
        assert r_rule_op.status_code == 200, r_rule_op.text
        rule_op_id = r_rule_op.json()["data"]["id"]

        r_job2 = client.post(
            f"{BASE_URL}/api/v1/reconciliation/jobs",
            headers=_hdr(tok_op, idem=True),
            json={
                "rule_id": rule_op_id,
                "input_batch_ids": {"left": [b_ord2["id"]], "right": [b_pay2["id"]]},
                "biz_date_start": day2,
                "biz_date_end": day2,
            },
        )
        assert r_job2.status_code == 200, r_job2.text
        job2 = _poll_job_completed(client, tok_op, r_job2.json()["data"]["id"])
        assert job2["carryover_settled_count"] == 1
        assert job2["carryover_settled_amount"] == "2500.0000"
        assert job2["exception_count"] == 0

        r_co_after = client.get(
            f"{BASE_URL}/api/v1/carryovers",
            headers=_hdr(tok_op),
            params={"business_key": f"E5-{tag}"},
        )
        assert r_co_after.json()["data"]["items"][0]["status"] == "SETTLED"

        summary["phases"]["phase4_ai_dual_approval_and_carryover"] = {
            "status": "PASS",
            "ai_guardrail_passed": True,
            "sod_blocked_status": r_sod.status_code,
            "carryover_settled_amount": job2["carryover_settled_amount"],
        }

        # =====================================================================
        # PHASE 5: V1.2 Automated Webhook Connector (Fernet + HMAC-SHA256)
        # =====================================================================
        r_wh_conn = client.post(
            f"{BASE_URL}/api/v1/connectors",
            headers=_hdr(tok_admin),
            json={
                "data_source_id": ds_pay,
                "mapping_template_id": tpl_pay_json,
                "name": f"E2E Signed Webhook {tag}",
                "connector_type": "WEBHOOK",
                "config_json": {"payload_format": "JSON"},
                "credentials": {},
                "schedule_enabled": False,
            },
        )
        assert r_wh_conn.status_code == 200, r_wh_conn.text
        wh_data = r_wh_conn.json()["data"]
        wh_secret = wh_data["webhook_secret_once"]
        wh_path = wh_data["webhook_ingest_path"]
        assert wh_secret and wh_secret.startswith("whsec_") and wh_path

        # Reload connectors -> plaintext secret MUST NOT be exposed
        r_conn_list = client.get(f"{BASE_URL}/api/v1/connectors", headers=_hdr(tok_admin))
        assert wh_secret not in r_conn_list.text

        wh_body = json.dumps(
            {
                "business_date_start": day2,
                "business_date_end": day2,
                "records": [
                    {
                        "pay_no": f"WH-PAY-1-{tag}",
                        "order_no": f"WH-ORD-1-{tag}",
                        "amount": "199.9950",
                        "status": "SUCCESS",
                        "paid_at": f"{day2} 14:00:00",
                    },
                    {
                        "pay_no": f"WH-PAY-2-{tag}",
                        "order_no": f"WH-ORD-2-{tag}",
                        "amount": "300.0050",
                        "status": "SUCCESS",
                        "paid_at": f"{day2} 14:05:00",
                    },
                ],
            }
        ).encode("utf-8")
        ts_str = str(int(time.time()))
        body_sha = hashlib.sha256(wh_body).hexdigest()
        good_sig = "v1=" + hmac.new(
            wh_secret.encode("utf-8"),
            f"{ts_str}.{body_sha}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        evt_id = f"evt-e2e-{tag}"

        # Bad signature -> 401
        r_bad_wh = client.post(
            f"{BASE_URL}{wh_path}",
            content=wh_body,
            headers={
                "Content-Type": "application/json",
                "X-ReconcileX-Timestamp": ts_str,
                "X-ReconcileX-Event-Id": evt_id,
                "X-ReconcileX-Signature": "v1=" + "0" * 64,
            },
        )
        assert r_bad_wh.status_code == 401, f"Expected 401 bad webhook sig, got {r_bad_wh.status_code}"

        # Valid signed webhook -> 200 + async batch completes
        r_good_wh = client.post(
            f"{BASE_URL}{wh_path}",
            content=wh_body,
            headers={
                "Content-Type": "application/json",
                "X-ReconcileX-Timestamp": ts_str,
                "X-ReconcileX-Event-Id": evt_id,
                "X-ReconcileX-Signature": good_sig,
            },
        )
        assert r_good_wh.status_code == 200, r_good_wh.text
        wh_receipt = r_good_wh.json()["data"]
        assert wh_receipt["deduplicated"] is False
        wh_batch = _poll_batch_completed(client, tok_admin, wh_receipt["batch_id"])
        assert wh_batch["total_amount"] == "500.0000"

        # Replay exact same Event-Id -> idempotent deduplicated=True
        r_replay_wh = client.post(
            f"{BASE_URL}{wh_path}",
            content=wh_body,
            headers={
                "Content-Type": "application/json",
                "X-ReconcileX-Timestamp": ts_str,
                "X-ReconcileX-Event-Id": evt_id,
                "X-ReconcileX-Signature": good_sig,
            },
        )
        assert r_replay_wh.status_code == 200 and r_replay_wh.json()["data"]["deduplicated"] is True

        summary["phases"]["phase5_webhook_fernet_hmac"] = {
            "status": "PASS",
            "bad_sig_status": r_bad_wh.status_code,
            "wh_batch_total_amount": wh_batch["total_amount"],
            "replay_deduplicated": True,
        }

        # =====================================================================
        # PHASE 6: V1.2.1 Ops Health + Closed-Loop Archive Guard + ZSTD + DuckDB 0.0000 Verify
        # =====================================================================
        r_ops = client.get(f"{BASE_URL}/api/v1/archives/ops-health", headers=_hdr(tok_admin))
        assert r_ops.status_code == 200, r_ops.text
        ops_data = r_ops.json()["data"]
        assert ops_data["overall_status"] == "healthy"
        assert ops_data["database"] == "ok" and ops_data["redis"] == "ok"
        assert ops_data["metrics_external_isolated"] is True

        # Batch with unclosed exceptions (b_ord1) MUST be blocked by closed-loop guard
        r_arch_blk = client.post(
            f"{BASE_URL}/api/v1/archives/run",
            headers=_hdr(tok_admin),
            json={"batch_id": b_ord1["id"], "dry_run": False},
        )
        assert r_arch_blk.status_code == 200
        assert r_arch_blk.json()["data"]["skipped"] == 1
        assert r_arch_blk.json()["data"]["details"][0]["reason"] == "unclosed_reconciliation_exceptions"

        # Closed webhook batch (wh_batch) archives cleanly to ZSTD Parquet (keep hot files safe)
        r_arch_ok = client.post(
            f"{BASE_URL}/api/v1/archives/run",
            headers=_hdr(tok_admin),
            json={"batch_id": wh_batch["id"], "dry_run": False, "prune_hot_files": False},
        )
        assert r_arch_ok.status_code == 200, r_arch_ok.text
        arch_d = r_arch_ok.json()["data"]
        assert arch_d["archived"] == 1
        archive_id = arch_d["details"][0]["archive_id"]

        # DuckDB on-demand triple verification
        r_ver = client.post(f"{BASE_URL}/api/v1/archives/{archive_id}/verify", headers=_hdr(tok_admin))
        assert r_ver.status_code == 200, r_ver.text
        vdata = r_ver.json()["data"]
        assert vdata["verified"] is True
        assert vdata["sha256_match"] is True
        assert vdata["row_count_match"] is True
        assert vdata["amount_exact_zero"] is True
        assert vdata["diff_amount"] == "0.0000"

        summary["phases"]["phase6_ops_health_and_cold_archive"] = {
            "status": "PASS",
            "closed_loop_guard_blocked": True,
            "archive_id": archive_id,
            "duckdb_diff_amount": vdata["diff_amount"],
        }

        # =====================================================================
        # PHASE 7: Unbroken Append-Only Audit Trail Verification
        # =====================================================================
        r_aud = client.get(
            f"{BASE_URL}/api/v1/audit-logs",
            headers=_hdr(tok_admin),
            params={"page": 1, "page_size": 100},
        )
        assert r_aud.status_code == 200, r_aud.text
        actions = {item["action"] for item in r_aud.json()["data"]["items"]}
        required_actions = {
            "PERMISSION_DENIED",
            "IMPORT_BATCH_COMPLETED",
            "RECON_JOB_COMPLETED",
            "CARRYOVER_AUTO_SETTLED",
            "WEBHOOK_INGESTED",
            "BATCH_COLD_ARCHIVED",
            "COLD_ARCHIVE_VERIFIED",
        }
        missing = required_actions - actions
        assert not missing, f"Missing audit actions: {missing}"
        summary["phases"]["phase7_audit_trail"] = {
            "status": "PASS",
            "verified_actions": sorted(required_actions),
        }

    summary["total_elapsed_sec"] = round(time.perf_counter() - t_total, 2)
    summary["overall"] = "ALL_7_PHASES_PASS"
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
