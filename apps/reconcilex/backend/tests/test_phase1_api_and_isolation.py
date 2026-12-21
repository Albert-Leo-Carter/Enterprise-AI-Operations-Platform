from __future__ import annotations

from uuid import uuid4

import pytest


@pytest.mark.asyncio
async def test_phase1_end_to_end_import_idempotency_rbac_and_tenant_isolation(client):
    # 1. Bootstrap Tenant A & Tenant B
    res_a = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": f"tenant_a_{uuid4().hex[:6]}",
            "tenant_name": "电商租户 A",
            "admin_email": "admin@tenanta.com",
            "admin_name": "Admin A",
            "admin_password": "Password123!",
        },
    )
    assert res_a.status_code == 200
    token_a = res_a.json()["data"]["access_token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    res_b = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": f"tenant_b_{uuid4().hex[:6]}",
            "tenant_name": "电商租户 B",
            "admin_email": "admin@tenantb.com",
            "admin_name": "Admin B",
            "admin_password": "Password123!",
        },
    )
    assert res_b.status_code == 200
    token_b = res_b.json()["data"]["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # 2. Tenant A creates OMS DataSource & Mapping Template
    ds_res = await client.post(
        "/api/v1/data-sources",
        headers=headers_a,
        json={
            "code": "OMS_MAIN",
            "name": "主商城订单系统",
            "system_type": "ORDER",
            "timezone": "Asia/Shanghai",
            "default_currency": "CNY",
        },
    )
    assert ds_res.status_code == 200
    ds_id = ds_res.json()["data"]["id"]

    tpl_res = await client.post(
        "/api/v1/mapping-templates",
        headers=headers_a,
        json={
            "data_source_id": ds_id,
            "name": "主商城订单标准CSV",
            "file_format": "CSV",
            "header_row_index": 0,
            "column_mappings": {
                "business_key": "order_no",
                "external_ref_key": "pay_trade_no",
                "gross_amount": "amount",
                "fee_amount": "fee",
                "raw_status": "status",
                "biz_time": "paid_at",
            },
            "status_mappings": {"PAID": "PAID", "CANCELLED": "CANCELLED"},
            "sign_rules": {},
        },
    )
    assert tpl_res.status_code == 200
    tpl_id = tpl_res.json()["data"]["id"]

    csv_bytes = (
        "order_no,pay_trade_no,amount,fee,status,paid_at\n"
        "ORD-1001,PAY-9001,100.00015,0.6000,PAID,2026-12-15 10:00:00\n"
        "ORD-1002,PAY-9002,250.5000,1.5000,PAID,2026-12-15 11:00:00\n"
    ).encode("utf-8")

    # 3. Mapping Preview (does not persist)
    prev_res = await client.post(
        f"/api/v1/mapping-templates/{tpl_id}/preview",
        headers=headers_a,
        files={"file": ("orders.csv", csv_bytes, "text/csv")},
    )
    assert prev_res.status_code == 200
    prev_data = prev_res.json()["data"]
    assert prev_data["valid_rows"] == 2
    assert prev_data["total_amount"] == "348.4002"

    # 4. Upload with Idempotency-Key
    idem_key = str(uuid4())
    up_res = await client.post(
        "/api/v1/imports/upload",
        headers={**headers_a, "Idempotency-Key": idem_key},
        data={
            "data_source_id": ds_id,
            "mapping_template_id": tpl_id,
            "business_date_start": "2026-12-15",
            "business_date_end": "2026-12-15",
            "import_mode": "NORMAL",
        },
        files={"file": ("orders_20261215.csv", csv_bytes, "text/csv")},
    )
    assert up_res.status_code == 200
    batch = up_res.json()["data"]
    assert batch["status"] == "COMPLETED"
    assert batch["valid_rows"] == 2
    assert batch["total_amount"] == "348.4002"
    batch_id = batch["id"]

    # 5. Replaying same Idempotency-Key returns exact same batch idempotently
    replay_res = await client.post(
        "/api/v1/imports/upload",
        headers={**headers_a, "Idempotency-Key": idem_key},
        data={
            "data_source_id": ds_id,
            "mapping_template_id": tpl_id,
            "business_date_start": "2026-12-15",
            "business_date_end": "2026-12-15",
            "import_mode": "NORMAL",
        },
        files={"file": ("orders_20261215.csv", csv_bytes, "text/csv")},
    )
    assert replay_res.status_code == 200
    assert replay_res.json()["data"]["id"] == batch_id

    # 6. Uploading exact same file with a NEW Idempotency-Key is blocked with 409 DUPLICATE_IMPORT_409
    dup_res = await client.post(
        "/api/v1/imports/upload",
        headers={**headers_a, "Idempotency-Key": str(uuid4())},
        data={
            "data_source_id": ds_id,
            "mapping_template_id": tpl_id,
            "business_date_start": "2026-12-15",
            "business_date_end": "2026-12-15",
            "import_mode": "NORMAL",
        },
        files={"file": ("orders_20261215_copy.csv", csv_bytes, "text/csv")},
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["code"] == "DUPLICATE_IMPORT_409"

    # 7. FORCE_REIMPORT supersedes old batch and succeeds
    force_res = await client.post(
        "/api/v1/imports/upload",
        headers={**headers_a, "Idempotency-Key": str(uuid4())},
        data={
            "data_source_id": ds_id,
            "mapping_template_id": tpl_id,
            "business_date_start": "2026-12-15",
            "business_date_end": "2026-12-15",
            "import_mode": "FORCE_REIMPORT",
        },
        files={"file": ("orders_20261215.csv", csv_bytes, "text/csv")},
    )
    assert force_res.status_code == 200
    new_batch_id = force_res.json()["data"]["id"]
    assert new_batch_id != batch_id

    old_batch_check = await client.get(f"/api/v1/imports/{batch_id}", headers=headers_a)
    assert old_batch_check.json()["data"]["status"] == "SUPERSEDED"

    # 8. Multi-tenant isolation check: Tenant B cannot see Tenant A's data
    b_ds = await client.get("/api/v1/data-sources", headers=headers_b)
    assert b_ds.status_code == 200
    assert b_ds.json()["data"] == []

    b_batch = await client.get(f"/api/v1/imports/{new_batch_id}", headers=headers_b)
    assert b_batch.status_code == 404

    # 9. RBAC check: AUDITOR user can read audit logs but gets 403 on write operations
    aud_create = await client.post(
        "/api/v1/auth/users",
        headers=headers_a,
        json={
            "email": "auditor@tenanta.com",
            "full_name": "Auditor A",
            "password": "Password123!",
            "role_codes": ["AUDITOR"],
        },
    )
    assert aud_create.status_code == 200

    aud_login = await client.post(
        "/api/v1/auth/login",
        json={
            "tenant_code": res_a.json()["data"]["profile"]["tenant_code"],
            "email": "auditor@tenanta.com",
            "password": "Password123!",
        },
    )
    assert aud_login.status_code == 200
    aud_headers = {"Authorization": f"Bearer {aud_login.json()['data']['access_token']}"}

    aud_logs = await client.get("/api/v1/audit-logs", headers=aud_headers)
    assert aud_logs.status_code == 200
    assert aud_logs.json()["data"]["total"] >= 3

    aud_forbidden = await client.post(
        "/api/v1/data-sources",
        headers=aud_headers,
        json={
            "code": "ILLEGAL_DS",
            "name": "Unauthorized",
            "system_type": "ERP",
            "timezone": "Asia/Shanghai",
            "default_currency": "CNY",
        },
    )
    assert aud_forbidden.status_code == 403
    assert aud_forbidden.json()["code"] == "FORBIDDEN_403"
