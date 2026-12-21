"""Tests for additive enterprise console APIs (runtime-mode, user edit, approval policy, source toggle, import errors, audit filter)."""

from __future__ import annotations

from httpx import AsyncClient

from tests.test_v11_carryover_rollover import _bootstrap_and_login_roles, _create_ds_and_tmpl


async def test_enterprise_console_supporting_apis(client: AsyncClient):
    # 1. Public runtime mode endpoint
    rm = await client.get("/api/v1/auth/runtime-mode")
    assert rm.status_code == 200
    assert rm.json()["data"]["allow_dev_bootstrap"] is True

    _, h = await _bootstrap_and_login_roles(client, "ent_ui")
    adm_h, op_h = h["admin"], h["op"]

    # 2. User management: self-deactivation blocked, updating operator role/status works
    me = (await client.get("/api/v1/auth/me", headers=adm_h)).json()["data"]
    users = (await client.get("/api/v1/auth/users", headers=adm_h)).json()["data"]
    op_user = next(u for u in users if u["email"] == "op@ent_ui.com")

    self_disable = await client.patch(
        f"/api/v1/auth/users/{me['user_id']}", headers=adm_h, json={"is_active": False}
    )
    assert self_disable.status_code == 409

    self_demote = await client.patch(
        f"/api/v1/auth/users/{me['user_id']}", headers=adm_h, json={"role_codes": ["AUDITOR"]}
    )
    assert self_demote.status_code == 409

    upd = await client.patch(
        f"/api/v1/auth/users/{op_user['id']}",
        headers=adm_h,
        json={"full_name": "Updated Op", "is_active": False, "role_codes": ["RECON_OPERATOR", "OPS_VIEWER"]},
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["is_active"] is False
    assert upd.json()["data"]["roles"] == ["OPS_VIEWER", "RECON_OPERATOR"]

    # Re-enable operator
    assert (
        await client.patch(f"/api/v1/auth/users/{op_user['id']}", headers=adm_h, json={"is_active": True})
    ).status_code == 200

    # 3. Tenant approval policy update (strict validation + Decimal normalization)
    bad_pol = await client.put(
        "/api/v1/tenants/me/approval-policy",
        headers=adm_h,
        json={"low_risk_threshold": "50000", "high_risk_threshold": "10000"},
    )
    assert bad_pol.status_code == 422

    ok_pol = await client.put(
        "/api/v1/tenants/me/approval-policy",
        headers=adm_h,
        json={"low_risk_threshold": "15000", "high_risk_threshold": "80000"},
    )
    assert ok_pol.status_code == 200
    assert ok_pol.json()["data"]["low_risk_threshold"] == "15000.0000"
    assert ok_pol.json()["data"]["high_risk_threshold"] == "80000.0000"

    # 4. DataSource update & include_inactive toggle
    ds_id, tmpl_id = await _create_ds_and_tmpl(client, adm_h, "ORD_UI", "ORDER")
    ds_upd = await client.patch(
        f"/api/v1/data-sources/{ds_id}",
        headers=adm_h,
        json={"name": "OMS Renamed", "is_active": False},
    )
    assert ds_upd.status_code == 200 and ds_upd.json()["data"]["is_active"] is False
    assert (await client.get("/api/v1/data-sources", headers=adm_h)).json()["data"] == []
    assert len((await client.get("/api/v1/data-sources?include_inactive=true", headers=adm_h)).json()["data"]) == 1

    # Re-enable for import error test
    await client.patch(f"/api/v1/data-sources/{ds_id}", headers=adm_h, json={"is_active": True})

    # 5. Import row errors endpoint (H1 net inconsistency triggers rejected row!)
    imp = await client.post(
        "/api/v1/imports/upload",
        headers={**op_h, "Idempotency-Key": "ui-err-batch"},
        data={
            "data_source_id": ds_id,
            "mapping_template_id": tmpl_id,
            "business_date_start": "2026-12-20",
            "business_date_end": "2026-12-20",
        },
        files={
            "file": (
                "bad.csv",
                b"biz_id,order_id,amount,fee,net,status,biz_time\n"
                b"OK-1,OK-1,100.00,0.00,100.00,PAID,2026-12-20 10:00:00\n"
                b"BAD-1,BAD-1,100.00,10.00,99.00,PAID,2026-12-20 10:01:00\n",
                "text/csv",
            )
        },
    )
    assert imp.status_code == 200
    batch_id = imp.json()["data"]["id"]
    errs = (await client.get(f"/api/v1/imports/{batch_id}/errors", headers=op_h)).json()["data"]
    assert errs["total"] == 1
    assert errs["items"][0]["row_number"] == 3

    # 6. Audit logs enhanced search & actor_type filter
    logs = (await client.get("/api/v1/audit-logs?search=TENANT_APPROVAL_POLICY_UPDATED", headers=adm_h)).json()["data"]
    assert logs["total"] == 1
    assert logs["items"][0]["action"] == "TENANT_APPROVAL_POLICY_UPDATED"
