"""Organization hierarchy, RBAC, SoD constraints, expiring role bindings, and internal AuthZ tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from tests.conftest import auth_headers, login_and_get_tokens, setup_group_hierarchy


async def test_org_tree_reparenting_cycle_guard_and_subtree_members(client):
    await setup_group_hierarchy(client)
    sub_a = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    hdrs = auth_headers(sub_a["access_token"])

    tree = (await client.get("/api/v1/orgs/tree", headers=hdrs)).json()["data"]
    root_id = tree[0]["id"]

    # Create Finance Dept -> Recon Team, and Ops Dept
    fin = (
        await client.post(
            "/api/v1/orgs",
            headers=hdrs,
            json={"parent_id": root_id, "org_code": "FIN", "name": "财务部", "org_type": "DEPARTMENT"},
        )
    ).json()["data"]
    recon = (
        await client.post(
            "/api/v1/orgs",
            headers=hdrs,
            json={"parent_id": fin["id"], "org_code": "RECON", "name": "业财对账组", "org_type": "COST_CENTER"},
        )
    ).json()["data"]
    ops = (
        await client.post(
            "/api/v1/orgs",
            headers=hdrs,
            json={"parent_id": root_id, "org_code": "OPS", "name": "运营中心", "org_type": "DEPARTMENT"},
        )
    ).json()["data"]
    assert recon["depth"] == 2
    assert recon["org_path"] == f"/{root_id}/{fin['id']}/{recon['id']}/"

    # Cycle guard: cannot move FIN under its own descendant RECON
    r_cycle = await client.patch(f"/api/v1/orgs/{fin['id']}", headers=hdrs, json={"parent_id": recon["id"]})
    assert r_cycle.status_code == 422

    # Reparent FIN under OPS -> cascades org_path & depth to RECON automatically
    r_move = await client.patch(f"/api/v1/orgs/{fin['id']}", headers=hdrs, json={"parent_id": ops["id"]})
    assert r_move.status_code == 200
    assert r_move.json()["data"]["depth"] == 2

    tree2 = (await client.get("/api/v1/orgs/tree", headers=hdrs)).json()["data"]
    ops_node = next(c for c in tree2[0]["children"] if c["id"] == ops["id"])
    fin_node = ops_node["children"][0]
    recon_node = fin_node["children"][0]
    assert recon_node["depth"] == 3
    assert recon_node["org_path"] == f"/{root_id}/{ops['id']}/{fin['id']}/{recon['id']}/"

    # Cannot archive non-empty OPS node
    assert (await client.delete(f"/api/v1/orgs/{ops['id']}", headers=hdrs)).status_code == 409

    # Assign a user to RECON and verify OPS subtree member query finds them
    r_user = await client.post(
        "/api/v1/users",
        headers=hdrs,
        json={
            "email": "recon1@sub-a.test",
            "display_name": "对账专员1",
            "password": "Password123!",
            "orgs": [{"org_unit_id": recon["id"], "is_primary": True, "position_title": "专员"}],
            "role_bindings": [
                {
                    "role_code": "RECON_OPERATOR",
                    "org_unit_id": fin["id"],
                    "data_scope": "ORG_AND_CHILDREN",
                }
            ],
        },
    )
    assert r_user.status_code == 200, r_user.text
    recon1_id = r_user.json()["data"]["id"]

    members = (await client.get(f"/api/v1/orgs/{ops['id']}/members?include_children=true", headers=hdrs)).json()["data"]
    assert any(m["user_id"] == recon1_id for m in members)

    # Internal AuthZ check verifies ORG_AND_CHILDREN data scope accurately
    svc_hdrs = {
        "X-IAM-App-Code": "reconcilex",
        "X-IAM-Service-Key": "test-reconcilex-internal-secret-key-0123456789",
    }
    chk_inside = await client.post(
        "/api/v1/internal/authz/check",
        headers=svc_hdrs,
        json={
            "tenant_id": sub_a["profile"]["tenant_id"],
            "user_id": recon1_id,
            "app_code": "reconcilex",
            "permission": "reconcilex:recon_job:run",
            "target_org_path": recon_node["org_path"],
        },
    )
    assert chk_inside.status_code == 200
    assert chk_inside.json()["data"]["allowed"] is True

    chk_outside = await client.post(
        "/api/v1/internal/authz/check",
        headers=svc_hdrs,
        json={
            "tenant_id": sub_a["profile"]["tenant_id"],
            "user_id": recon1_id,
            "app_code": "reconcilex",
            "permission": "reconcilex:recon_job:run",
            "target_org_path": f"/{root_id}/other-branch/",
        },
    )
    assert chk_outside.status_code == 200
    assert chk_outside.json()["data"]["allowed"] is False


async def test_rbac_sod_human_ai_guard_and_expiring_roles(client):
    await setup_group_hierarchy(client)
    sub_a = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    hdrs = auth_headers(sub_a["access_token"])

    # 1. Default SoD blocks combining AUDITOR + FINANCE_APPROVER
    r_sod = await client.post(
        "/api/v1/users",
        headers=hdrs,
        json={
            "email": "conflict@sub-a.test",
            "display_name": "SoD冲突测试",
            "password": "Password123!",
            "role_bindings": [{"role_code": "AUDITOR"}, {"role_code": "FINANCE_APPROVER"}],
        },
    )
    assert r_sod.status_code == 409
    assert r_sod.json()["code"] == "SOD_VIOLATION_409"

    # 2. Default SoD blocks combining TENANT_ADMIN + SENIOR_APPROVER (iam:user:manage vs reconcilex:approval:approve_l2)
    r_sod2 = await client.post(
        "/api/v1/users",
        headers=hdrs,
        json={
            "email": "conflict2@sub-a.test",
            "display_name": "SoD冲突测试2",
            "password": "Password123!",
            "role_bindings": [{"role_code": "TENANT_ADMIN"}, {"role_code": "SENIOR_APPROVER"}],
        },
    )
    assert r_sod2.status_code == 409

    # 3. SYSTEM_AI_AGENT cannot be assigned to human users
    r_ai = await client.post(
        "/api/v1/users",
        headers=hdrs,
        json={
            "email": "human_ai@sub-a.test",
            "display_name": "非法人机混用",
            "password": "Password123!",
            "role_bindings": [{"role_code": "SYSTEM_AI_AGENT"}],
        },
    )
    assert r_ai.status_code == 403

    # 4. Expired temporary role binding immediately yields zero permissions
    expired_at = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    r_temp = await client.post(
        "/api/v1/users",
        headers=hdrs,
        json={
            "email": "temp@sub-a.test",
            "display_name": "临时授权用户",
            "password": "Password123!",
            "role_bindings": [{"role_code": "OPS_VIEWER", "expires_at": expired_at}],
        },
    )
    assert r_temp.status_code == 200
    temp_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="temp@sub-a.test", password="Password123!"
    )
    assert temp_tok["profile"]["roles"] == []
    assert temp_tok["profile"]["permissions"] == []

    # 5. Unauthorized request records PERMISSION_DENIED in immutable iam_audit_logs
    r_deny = await client.get("/api/v1/users", headers=auth_headers(temp_tok["access_token"]))
    assert r_deny.status_code == 403

    audit_items = (
        await client.get("/api/v1/audit/logs?action=PERMISSION_DENIED", headers=hdrs)
    ).json()["data"]["items"]
    assert len(audit_items) >= 1
