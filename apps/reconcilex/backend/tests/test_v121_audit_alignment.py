"""Tests for V1.2.1 full-stack audit alignment fixes (zero schema migration)."""

from __future__ import annotations

from httpx import AsyncClient

from tests.test_v11_carryover_rollover import _bootstrap_and_login_roles, _create_ds_and_tmpl


async def test_v121_audit_alignment_backend_enhancements(client: AsyncClient):
    _, h = await _bootstrap_and_login_roles(client, "align_v121")
    adm_h, op_h, l1_h, l2_h = h["admin"], h["op"], h["l1"], h["l2"]

    # 1. DataSource ingest_mode can be set on create AND updated via PATCH
    ord_ds, ord_tpl = await _create_ds_and_tmpl(client, adm_h, "ORD_AL", "ORDER")
    pay_ds, pay_tpl = await _create_ds_and_tmpl(client, adm_h, "PAY_AL", "PAYMENT")

    patch_ds = await client.patch(
        f"/api/v1/data-sources/{pay_ds}",
        headers=adm_h,
        json={"ingest_mode": "API"},
    )
    assert patch_ds.status_code == 200
    assert patch_ds.json()["data"]["ingest_mode"] == "API"

    # 2. Import batches + limit param + detail_key alias backward compat
    csv_ord_d1 = (
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "AL-CO-1,,1200.00,0,1200.00,PAID,2026-12-18 10:00:00\n"
        "AL-DIFF-1,,500.00,0,500.00,PAID,2026-12-18 10:05:00\n"
    ).encode()
    csv_pay_d1 = (
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "AL-DIFF-1,,480.00,0,480.00,PAID,2026-12-18 10:06:00\n"
    ).encode()

    b_ord1 = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**op_h, "Idempotency-Key": "al-ord-d1"},
            data={
                "data_source_id": ord_ds,
                "mapping_template_id": ord_tpl,
                "business_date_start": "2026-12-18",
                "business_date_end": "2026-12-18",
            },
            files={"file": ("al_ord_d1.csv", csv_ord_d1, "text/csv")},
        )
    ).json()["data"]
    b_pay1 = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**op_h, "Idempotency-Key": "al-pay-d1"},
            data={
                "data_source_id": pay_ds,
                "mapping_template_id": pay_tpl,
                "business_date_start": "2026-12-18",
                "business_date_end": "2026-12-18",
            },
            files={"file": ("al_pay_d1.csv", csv_pay_d1, "text/csv")},
        )
    ).json()["data"]

    limited_batches = (await client.get("/api/v1/imports?limit=1", headers=op_h)).json()["data"]
    assert len(limited_batches) == 1

    # 3. Create recon rule and run day-1 job
    rule = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=adm_h,
            json={
                "name": "Align Rule",
                "recon_scope": "ORDER_PAYMENT",
                "left_source_id": ord_ds,
                "right_source_id": pay_ds,
                "amount_field": "gross_amount",
                "amount_tolerance": "0.0000",
                "enable_1_to_n": True,
                "enable_n_to_1": True,
                "cross_period_days": 1,
                "carryover_window_days": 14,
            },
        )
    ).json()["data"]

    job1 = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_h, "Idempotency-Key": "al-job-1"},
            json={
                "rule_id": rule["id"],
                "biz_date_start": "2026-12-18",
                "biz_date_end": "2026-12-18",
                "input_batch_ids": {"left": [b_ord1["id"]], "right": [b_pay1["id"]]},
            },
        )
    ).json()["data"]

    excs = (await client.get(f"/api/v1/exceptions?job_id={job1['id']}", headers=op_h)).json()["data"]["items"]
    exc_co = next(e for e in excs if e["primary_business_key"] == "AL-CO-1")
    exc_diff = next(e for e in excs if e["primary_business_key"] == "AL-DIFF-1")

    # 4. Propose single resolution (carryover) + batch resolution (amount diff)
    res_co = (
        await client.post(
            f"/api/v1/exceptions/{exc_co['id']}/resolutions",
            headers=op_h,
            json={
                "action_type": "MARK_CROSS_PERIOD",
                "adjustment_amount": "0.0000",
                "reason": "T+1 settlement pending",
                "attachments": [],
            },
        )
    ).json()["data"]

    batch_res = (
        await client.post(
            "/api/v1/exceptions/batch-resolutions",
            headers=op_h,
            json={
                "job_id": job1["id"],
                "exception_ids": [exc_diff["id"]],
                "action_type": "WRITE_OFF_FEE",
                "adjustment_mode": "MATCH_EXCEPTION_DIFF",
                "reason": "Channel fee write-off",
                "attachments": [],
            },
        )
    ).json()["data"]

    # 5. Persisted GET /exceptions/batch-resolutions list works and does not collide with /{exception_id}
    listed_batches = (
        await client.get(f"/api/v1/exceptions/batch-resolutions?job_id={job1['id']}", headers=op_h)
    ).json()["data"]
    assert len(listed_batches) == 1
    assert listed_batches[0]["id"] == batch_res["id"]

    # 6. Read-only approval oversight for TENANT_ADMIN (audit_log:read) while SoD blocks decision!
    adm_pending = await client.get("/api/v1/approvals/pending", headers=adm_h)
    assert adm_pending.status_code == 200
    assert any(r["id"] == res_co["id"] for r in adm_pending.json()["data"])

    adm_batch_pending = await client.get("/api/v1/approvals/batches/pending", headers=adm_h)
    assert adm_batch_pending.status_code == 200
    assert any(r["id"] == batch_res["id"] for r in adm_batch_pending.json()["data"])

    # TENANT_ADMIN MUST still get 403 on approving/rejecting (strict SoD!)
    adm_decide_single = await client.post(
        f"/api/v1/approvals/{res_co['id']}/decision",
        headers=adm_h,
        json={"decision": "APPROVED", "comment": "admin attempt"},
    )
    assert adm_decide_single.status_code == 403

    adm_decide_batch = await client.post(
        f"/api/v1/approvals/batches/{batch_res['id']}/decision",
        headers=adm_h,
        json={"decision": "APPROVED", "comment": "admin attempt"},
    )
    assert adm_decide_batch.status_code == 403

    # RECON_OPERATOR (no approver perm & no audit_log:read) STILL gets 403 on GET /approvals/pending
    op_pending = await client.get("/api/v1/approvals/pending", headers=op_h)
    assert op_pending.status_code == 403

    # 7. L1 approves carryover -> reverify -> Day 2 (2026-12-19) settles carryover -> settled_biz_date == 2026-12-19!
    assert (
        await client.post(
            f"/api/v1/approvals/{res_co['id']}/decision",
            headers=l1_h,
            json={"decision": "APPROVED", "comment": "L1 ok"},
        )
    ).status_code == 200
    assert (
        await client.post(f"/api/v1/exceptions/{exc_co['id']}/reverify", headers=op_h)
    ).status_code == 200

    csv_ord_d2 = (
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "AL-D2-OK,,100.00,0,100.00,PAID,2026-12-19 10:00:00\n"
    ).encode()
    csv_pay_d2 = (
        "biz_id,order_id,amount,fee,net,status,biz_time\n"
        "AL-D2-OK,,100.00,0,100.00,PAID,2026-12-19 10:01:00\n"
        "AL-CO-1,,1200.00,0,1200.00,PAID,2026-12-19 11:00:00\n"
    ).encode()

    b_ord2 = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**op_h, "Idempotency-Key": "al-ord-d2"},
            data={
                "data_source_id": ord_ds,
                "mapping_template_id": ord_tpl,
                "business_date_start": "2026-12-19",
                "business_date_end": "2026-12-19",
            },
            files={"file": ("al_ord_d2.csv", csv_ord_d2, "text/csv")},
        )
    ).json()["data"]
    b_pay2 = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**op_h, "Idempotency-Key": "al-pay-d2"},
            data={
                "data_source_id": pay_ds,
                "mapping_template_id": pay_tpl,
                "business_date_start": "2026-12-19",
                "business_date_end": "2026-12-19",
            },
            files={"file": ("al_pay_d2.csv", csv_pay_d2, "text/csv")},
        )
    ).json()["data"]

    job2 = (
        await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**op_h, "Idempotency-Key": "al-job-2"},
            json={
                "rule_id": rule["id"],
                "biz_date_start": "2026-12-19",
                "biz_date_end": "2026-12-19",
                "input_batch_ids": {"left": [b_ord2["id"]], "right": [b_pay2["id"]]},
            },
        )
    ).json()["data"]
    assert job2["carryover_settled_count"] == 1

    # Limit param on jobs list works
    limited_jobs = (await client.get("/api/v1/reconciliation/jobs?limit=1", headers=op_h)).json()["data"]
    assert len(limited_jobs) == 1

    # Carryover settled_biz_date reflects 2026-12-19 (T+1), NOT wall-clock date
    cos = (await client.get("/api/v1/carryovers?status=SETTLED", headers=adm_h)).json()["data"]["items"]
    assert len(cos) == 1
    assert cos[0]["origin_biz_date"] == "2026-12-18"
    assert cos[0]["settled_biz_date"] == "2026-12-19"

    # 8. Audit logs resolve human-readable actor_display_name for USER and SYSTEM actors
    logs = (await client.get("/api/v1/audit-logs?page_size=50", headers=adm_h)).json()["data"]["items"]
    user_logs = [lg for lg in logs if lg["actor_type"] == "USER"]
    assert len(user_logs) > 0
    assert any(
        lg.get("actor_display_name") and "@align_v121.com" in lg["actor_display_name"]
        for lg in user_logs
    )
    sys_logs = [lg for lg in logs if lg["actor_type"] == "SYSTEM" and lg["actor_id"] == "duckdb-reconciler"]
    assert len(sys_logs) > 0
    assert sys_logs[0]["actor_display_name"] == "DuckDB 对账引擎"


async def test_seed_demo_blocked_outside_development(monkeypatch):
    """P1 security guard: seed_demo must refuse to run in staging/production."""
    import pytest
    from app.cli import seed_demo as seed_mod
    from app.core.config import Settings

    monkeypatch.setattr(seed_mod, "get_settings", lambda: Settings(APP_ENV="production"))
    with pytest.raises(RuntimeError, match="strictly forbidden outside development/testing"):
        await seed_mod.seed_demo()
