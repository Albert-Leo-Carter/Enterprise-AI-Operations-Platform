"""Comprehensive security regression tests for QSR-W2 (IAM-01..IAM-04, Redis Fail-Closed, IAM-UI-01 backend)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import get_settings
from app.core.redis_store import reset_redis_client_for_tests
from tests.conftest import auth_headers, login_and_get_tokens, setup_group_hierarchy


async def test_iam01_cross_tenant_refresh_revoked_after_logout_all_and_password_change(client):
    """IAM-01: Global logout / password change in Tenant A immediately revokes Refresh Tokens in Tenant B."""
    await setup_group_hierarchy(client)

    hq_tok = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    # Switch from group_hq -> sub_a so user holds active refresh sessions in BOTH group_hq AND sub_a
    sw = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=auth_headers(hq_tok["access_token"]),
        json={"target_tenant_code": "sub_a"},
    )
    assert sw.status_code == 200, sw.text
    sub_a_sup = sw.json()["data"]
    sub_a_refresh = sub_a_sup["refresh_token"]

    # 1. Logout-all from group_hq increments user.token_version globally
    r_out = await client.post("/api/v1/auth/logout-all", headers=auth_headers(hq_tok["access_token"]))
    assert r_out.status_code == 200, r_out.text

    # Replaying sub_a's cross-tenant Refresh Token MUST return 401 TOKEN_REVOKED_401 (never mint new tokens!)
    r_cross_refresh = await client.post("/api/v1/auth/refresh", json={"refresh_token": sub_a_refresh})
    assert r_cross_refresh.status_code == 401, r_cross_refresh.text
    assert r_cross_refresh.json()["code"] == "TOKEN_REVOKED_401"

    # 2. Repeat check for password change across tenants
    hq_tok2 = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    sw2 = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=auth_headers(hq_tok2["access_token"]),
        json={"target_tenant_code": "sub_b"},
    )
    assert sw2.status_code == 200
    sub_b_refresh = sw2.json()["data"]["refresh_token"]

    r_pwd = await client.put(
        "/api/v1/auth/me/password",
        headers=auth_headers(hq_tok2["access_token"]),
        json={"old_password": "HqPassword123!", "new_password": "HqNewStrongPass789!"},
    )
    assert r_pwd.status_code == 200, r_pwd.text

    r_sub_b_refresh = await client.post("/api/v1/auth/refresh", json={"refresh_token": sub_b_refresh})
    assert r_sub_b_refresh.status_code == 401
    assert r_sub_b_refresh.json()["code"] == "TOKEN_REVOKED_401"


async def test_iam02_operator_privilege_ceiling_anti_self_escalation_and_pcr_admin_block(client):
    """IAM-02: Delegated iam:user:manage cannot escalate to admin roles, self-escalate, or smuggle admin roles via PCR."""
    await setup_group_hierarchy(client)
    hq_admin = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    sub_a_admin = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    sub_a_hdrs = auth_headers(sub_a_admin["access_token"])

    tree = (await client.get("/api/v1/orgs/tree", headers=sub_a_hdrs)).json()["data"]
    root_id = tree[0]["id"]
    fin_dept = (
        await client.post(
            "/api/v1/orgs",
            headers=sub_a_hdrs,
            json={"parent_id": root_id, "org_code": "FIN_ESC", "name": "财务一部", "org_type": "DEPARTMENT"},
        )
    ).json()["data"]

    # Create a custom delegated user manager role (has iam:user:manage, but NOT TENANT_ADMIN and NOT approve_l1)
    r_role = await client.post(
        "/api/v1/roles",
        headers=sub_a_hdrs,
        json={
            "code": "DELEGATED_USER_MGR",
            "name": "部门成员管理员",
            "permission_codes": [
                "iam:org:read",
                "iam:user:read",
                "iam:user:manage",
                "iam:role:read",
                "reconcilex:exception:read",
            ],
        },
    )
    assert r_role.status_code == 200, r_role.text

    # Create delegated manager bound to ORG_ONLY + temporary expiry (2 hours)
    mgr_exp = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    r_mgr = await client.post(
        "/api/v1/users",
        headers=sub_a_hdrs,
        json={
            "email": "dept_mgr@sub-a.test",
            "display_name": "部门管理员",
            "password": "DeptMgrPass123!",
            "role_bindings": [
                {
                    "role_code": "DELEGATED_USER_MGR",
                    "org_unit_id": fin_dept["id"],
                    "data_scope": "ORG_ONLY",
                    "expires_at": mgr_exp,
                }
            ],
        },
    )
    assert r_mgr.status_code == 200, r_mgr.text
    mgr_id = r_mgr.json()["data"]["id"]

    # Create normal employee in sub_a
    r_emp = await client.post(
        "/api/v1/users",
        headers=sub_a_hdrs,
        json={
            "email": "emp1@sub-a.test",
            "display_name": "普通员工",
            "password": "EmpPass123!",
            "role_bindings": [{"role_code": "OPS_VIEWER", "org_unit_id": fin_dept["id"], "data_scope": "ORG_ONLY"}],
        },
    )
    assert r_emp.status_code == 200
    emp_id = r_emp.json()["data"]["id"]

    mgr_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="dept_mgr@sub-a.test", password="DeptMgrPass123!"
    )
    mgr_hdrs = auth_headers(mgr_tok["access_token"])

    # Attack 1: Delegated manager tries to assign TENANT_ADMIN -> 403
    r_esc1 = await client.put(
        f"/api/v1/users/{emp_id}/roles",
        headers=mgr_hdrs,
        json={"role_bindings": [{"role_code": "TENANT_ADMIN", "data_scope": "ALL_TENANT"}]},
    )
    assert r_esc1.status_code == 403

    # Attack 2: Delegated manager tries to assign FINANCE_APPROVER (permissions outside manager's authority) -> 403
    r_esc2 = await client.put(
        f"/api/v1/users/{emp_id}/roles",
        headers=mgr_hdrs,
        json={
            "role_bindings": [
                {
                    "role_code": "FINANCE_APPROVER",
                    "org_unit_id": fin_dept["id"],
                    "data_scope": "ORG_ONLY",
                    "expires_at": mgr_exp,
                }
            ]
        },
    )
    assert r_esc2.status_code == 403

    # Attack 3: Delegated manager tries to self-escalate by widening own ORG_ONLY -> ALL_TENANT or dropping expires_at -> 403
    r_self_widen = await client.put(
        f"/api/v1/users/{mgr_id}/roles",
        headers=mgr_hdrs,
        json={"role_bindings": [{"role_code": "DELEGATED_USER_MGR", "data_scope": "ALL_TENANT", "expires_at": None}]},
    )
    assert r_self_widen.status_code == 403

    # Attack 4: Temporary ORG_ONLY delegated manager tries to grant ALL_TENANT or permanent binding to another user -> 403
    r_scope_widen = await client.put(
        f"/api/v1/users/{emp_id}/roles",
        headers=mgr_hdrs,
        json={"role_bindings": [{"role_code": "DELEGATED_USER_MGR", "data_scope": "ALL_TENANT", "expires_at": mgr_exp}]},
    )
    assert r_scope_widen.status_code == 403
    r_perm_widen = await client.put(
        f"/api/v1/users/{emp_id}/roles",
        headers=mgr_hdrs,
        json={
            "role_bindings": [
                {
                    "role_code": "DELEGATED_USER_MGR",
                    "org_unit_id": fin_dept["id"],
                    "data_scope": "ORG_ONLY",
                    "expires_at": None,
                }
            ]
        },
    )
    assert r_perm_widen.status_code == 403

    # Attack 5: Personnel change request MUST forbid granting TENANT_ADMIN / GROUP_ADMIN / custom admin roles
    await client.post(
        "/api/v1/users",
        headers=auth_headers(hq_admin["access_token"]),
        json={
            "email": "hr_app@eaop.test",
            "display_name": "HR审批官",
            "password": "HrApprover123!",
            "role_bindings": [{"role_code": "GROUP_HR_APPROVER"}],
        },
    )
    await client.post(
        "/api/v1/users",
        headers=sub_a_hdrs,
        json={
            "email": "liaison@sub-a.test",
            "display_name": "子公司人事专员",
            "password": "LiaisonPass123!",
            "role_bindings": [{"role_code": "SUBSIDIARY_HR_LIAISON"}],
        },
    )
    liaison_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="liaison@sub-a.test", password="LiaisonPass123!"
    )
    hq_hr_tok = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hr_app@eaop.test", password="HrApprover123!"
    )

    # 5a. Submit requesting GROUP_ADMIN directly -> 403
    r_pcr_adm = await client.post(
        "/api/v1/personnel-changes",
        headers=auth_headers(liaison_tok["access_token"]),
        json={
            "target_user_id": emp_id,
            "change_type": "PROMOTE_TO_HQ",
            "target_role_codes": ["GROUP_ADMIN"],
            "reason": "非法尝试通过人事单授予集团管理员",
        },
    )
    assert r_pcr_adm.status_code == 403

    # 5b. Submit valid GROUP_AUDITOR request, then HR approver tries override_target_role_codes=["GROUP_ADMIN"] -> 403!
    r_pcr_ok = await client.post(
        "/api/v1/personnel-changes",
        headers=auth_headers(liaison_tok["access_token"]),
        json={
            "target_user_id": emp_id,
            "change_type": "PROMOTE_TO_HQ",
            "target_role_codes": ["GROUP_AUDITOR"],
            "reason": "正常升职申请至集团审计",
        },
    )
    assert r_pcr_ok.status_code == 200
    pcr_id = r_pcr_ok.json()["data"]["id"]

    r_override_adm = await client.post(
        f"/api/v1/personnel-changes/{pcr_id}/review",
        headers=auth_headers(hq_hr_tok["access_token"]),
        json={"decision": "APPROVE", "override_target_role_codes": ["GROUP_ADMIN"]},
    )
    assert r_override_adm.status_code == 403

    # 5c. Submit requesting TENANT_ADMIN in sub_b -> 403
    r_pcr_ta = await client.post(
        "/api/v1/personnel-changes",
        headers=auth_headers(liaison_tok["access_token"]),
        json={
            "target_user_id": emp_id,
            "change_type": "TRANSFER_BETWEEN_SUBSIDIARIES",
            "target_tenant_code": "sub_b",
            "target_role_codes": ["TENANT_ADMIN"],
            "reason": "非法尝试授予子公司管理员",
        },
    )
    assert r_pcr_ta.status_code == 403


async def test_iam03_internal_authz_isolates_role_scopes_per_permission(client):
    """IAM-03: ALL_TENANT read-only role (OPS_VIEWER) MUST NOT broaden ORG_ONLY FINANCE_APPROVER approval scope."""
    await setup_group_hierarchy(client)
    sub_a = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    hdrs = auth_headers(sub_a["access_token"])
    tree = (await client.get("/api/v1/orgs/tree", headers=hdrs)).json()["data"]
    root_id = tree[0]["id"]

    dept_a = (
        await client.post(
            "/api/v1/orgs",
            headers=hdrs,
            json={"parent_id": root_id, "org_code": "DEPT_A", "name": "华东财务部", "org_type": "DEPARTMENT"},
        )
    ).json()["data"]
    dept_b = (
        await client.post(
            "/api/v1/orgs",
            headers=hdrs,
            json={"parent_id": root_id, "org_code": "DEPT_B", "name": "华北财务部", "org_type": "DEPARTMENT"},
        )
    ).json()["data"]

    # User holds BOTH:
    # - OPS_VIEWER (ALL_TENANT -> grants reconcilex:exception:read)
    # - FINANCE_APPROVER (ORG_ONLY on DEPT_A -> grants reconcilex:approval:approve_l1)
    r_user = await client.post(
        "/api/v1/users",
        headers=hdrs,
        json={
            "email": "dual_scope@sub-a.test",
            "display_name": "双角色测试员",
            "password": "DualScopePass123!",
            "orgs": [{"org_unit_id": dept_a["id"], "is_primary": True}],
            "role_bindings": [
                {"role_code": "OPS_VIEWER", "data_scope": "ALL_TENANT"},
                {"role_code": "FINANCE_APPROVER", "org_unit_id": dept_a["id"], "data_scope": "ORG_ONLY"},
            ],
        },
    )
    assert r_user.status_code == 200, r_user.text
    uid = r_user.json()["data"]["id"]
    tid = sub_a["profile"]["tenant_id"]

    svc_hdrs = {
        "X-IAM-App-Code": "reconcilex",
        "X-IAM-Service-Key": "test-reconcilex-internal-secret-key-0123456789",
    }

    # 1. Read exception in DEPT_B -> ALLOWED via OPS_VIEWER (ALL_TENANT)
    chk_read_b = await client.post(
        "/api/v1/internal/authz/check",
        headers=svc_hdrs,
        json={
            "tenant_id": tid,
            "user_id": uid,
            "app_code": "reconcilex",
            "permission": "reconcilex:exception:read",
            "target_org_path": dept_b["org_path"],
        },
    )
    assert chk_read_b.status_code == 200
    assert chk_read_b.json()["data"]["allowed"] is True

    # 2. L1 approve in DEPT_A -> ALLOWED via FINANCE_APPROVER (ORG_ONLY on DEPT_A)
    chk_app_a = await client.post(
        "/api/v1/internal/authz/check",
        headers=svc_hdrs,
        json={
            "tenant_id": tid,
            "user_id": uid,
            "app_code": "reconcilex",
            "permission": "reconcilex:approval:approve_l1",
            "target_org_path": dept_a["org_path"],
        },
    )
    assert chk_app_a.status_code == 200
    assert chk_app_a.json()["data"]["allowed"] is True

    # 3. L1 approve in DEPT_B -> MUST BE DENIED (OPS_VIEWER's ALL_TENANT must NOT leak into approve_l1!)
    chk_app_b = await client.post(
        "/api/v1/internal/authz/check",
        headers=svc_hdrs,
        json={
            "tenant_id": tid,
            "user_id": uid,
            "app_code": "reconcilex",
            "permission": "reconcilex:approval:approve_l1",
            "target_org_path": dept_b["org_path"],
        },
    )
    assert chk_app_b.status_code == 200
    assert chk_app_b.json()["data"]["allowed"] is False
    assert chk_app_b.json()["data"]["data_scopes"] == ["ORG_ONLY"]


async def test_iam04_concurrent_refresh_replay_and_concurrent_pcr_approval(client):
    """IAM-04: Concurrent refresh replay allows AT MOST ONE winner; concurrent PCR review allows AT MOST ONE approval."""
    await setup_group_hierarchy(client)
    tok = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    rt = tok["refresh_token"]

    # Fire 4 concurrent refresh requests with the exact same one-time refresh token
    responses = await asyncio.gather(
        *[client.post("/api/v1/auth/refresh", json={"refresh_token": rt}) for _ in range(4)]
    )
    codes = sorted(r.status_code for r in responses)
    assert codes.count(200) == 1, f"Expected exactly 1 concurrent refresh winner, got {codes}"
    assert codes.count(401) == 3, f"Expected 3 rejected concurrent replays, got {codes}"

    # Concurrent personnel change approval test
    hq_admin = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    sub_a_admin = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    for idx in (1, 2):
        await client.post(
            "/api/v1/users",
            headers=auth_headers(hq_admin["access_token"]),
            json={
                "email": f"hr_race_{idx}@eaop.test",
                "display_name": f"审批官{idx}",
                "password": "HrRacePass123!",
                "role_bindings": [{"role_code": "GROUP_HR_APPROVER"}],
            },
        )
    await client.post(
        "/api/v1/users",
        headers=auth_headers(sub_a_admin["access_token"]),
        json={
            "email": "liaison_race@sub-a.test",
            "display_name": "人事专员",
            "password": "LiaisonRace123!",
            "role_bindings": [{"role_code": "SUBSIDIARY_HR_LIAISON"}],
        },
    )
    r_emp = await client.post(
        "/api/v1/users",
        headers=auth_headers(sub_a_admin["access_token"]),
        json={
            "email": "emp_race@sub-a.test",
            "display_name": "调动员工",
            "password": "EmpRacePass123!",
            "role_bindings": [{"role_code": "RECON_OPERATOR"}],
        },
    )
    emp_id = r_emp.json()["data"]["id"]
    liaison_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="liaison_race@sub-a.test", password="LiaisonRace123!"
    )
    pcr_id = (
        await client.post(
            "/api/v1/personnel-changes",
            headers=auth_headers(liaison_tok["access_token"]),
            json={
                "target_user_id": emp_id,
                "change_type": "PROMOTE_TO_HQ",
                "target_role_codes": ["GROUP_AUDITOR"],
                "reason": "并发审批原子性验证",
            },
        )
    ).json()["data"]["id"]

    hr1 = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hr_race_1@eaop.test", password="HrRacePass123!"
    )
    hr2 = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hr_race_2@eaop.test", password="HrRacePass123!"
    )
    rev_resps = await asyncio.gather(
        client.post(
            f"/api/v1/personnel-changes/{pcr_id}/review",
            headers=auth_headers(hr1["access_token"]),
            json={"decision": "APPROVE", "comment": "HR1 approve"},
        ),
        client.post(
            f"/api/v1/personnel-changes/{pcr_id}/review",
            headers=auth_headers(hr2["access_token"]),
            json={"decision": "APPROVE", "comment": "HR2 approve"},
        ),
    )
    rev_codes = sorted(r.status_code for r in rev_resps)
    assert rev_codes == [200, 409], f"Expected [200, 409] for concurrent PCR approval, got {rev_codes}"


async def test_redis_unavailable_fail_closed_503(client, monkeypatch):
    """Fail-Closed: When REDIS_FAIL_CLOSED=True and Redis is unreachable, token check returns HTTP 503."""
    tok = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(settings, "REDIS_FAIL_CLOSED", True)
    reset_redis_client_for_tests()
    try:
        resp = await client.get("/api/v1/auth/me", headers=auth_headers(tok["access_token"]))
        assert resp.status_code == 503, resp.text
        assert resp.json()["code"] == "REVOCATION_STORE_UNAVAILABLE_503"
    finally:
        reset_redis_client_for_tests()


async def test_iam_ui_01_backend_preserves_metadata_rejects_duplicates_and_audits_bindings(client):
    """IAM-UI-01 backend: Full metadata round-trip, duplicate binding guard, and structured before/after audit."""
    await setup_group_hierarchy(client)
    sub_a = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    hdrs = auth_headers(sub_a["access_token"])
    tree = (await client.get("/api/v1/orgs/tree", headers=hdrs)).json()["data"]
    root_id = tree[0]["id"]
    dept = (
        await client.post(
            "/api/v1/orgs",
            headers=hdrs,
            json={"parent_id": root_id, "org_code": "FIN_UI", "name": "财务审核部", "org_type": "DEPARTMENT"},
        )
    ).json()["data"]

    exp_iso = (datetime.now(timezone.utc) + timedelta(days=7)).replace(microsecond=0).isoformat()
    created = (
        await client.post(
            "/api/v1/users",
            headers=hdrs,
            json={
                "email": "scoped_user@sub-a.test",
                "display_name": "限定范围用户",
                "password": "ScopedPass123!",
                "role_bindings": [
                    {
                        "role_code": "FINANCE_APPROVER",
                        "org_unit_id": dept["id"],
                        "data_scope": "ORG_ONLY",
                        "expires_at": exp_iso,
                    },
                    {"role_code": "OPS_VIEWER", "org_unit_id": None, "data_scope": "ALL_TENANT", "expires_at": None},
                ],
            },
        )
    ).json()["data"]
    uid = created["id"]

    # Reject duplicate (role_code, org_unit_id) in payload
    r_dup = await client.put(
        f"/api/v1/users/{uid}/roles",
        headers=hdrs,
        json={
            "role_bindings": [
                {"role_code": "OPS_VIEWER", "org_unit_id": None, "data_scope": "ALL_TENANT"},
                {"role_code": "OPS_VIEWER", "org_unit_id": None, "data_scope": "SELF_ONLY"},
            ]
        },
    )
    assert r_dup.status_code == 422

    # Update keeping FINANCE_APPROVER untouched (preserving org_unit_id/data_scope/expires_at) while adding RECON_OPERATOR
    r_upd = await client.put(
        f"/api/v1/users/{uid}/roles",
        headers=hdrs,
        json={
            "role_bindings": [
                {
                    "role_code": "FINANCE_APPROVER",
                    "org_unit_id": dept["id"],
                    "data_scope": "ORG_ONLY",
                    "expires_at": exp_iso,
                },
                {"role_code": "OPS_VIEWER", "org_unit_id": None, "data_scope": "ALL_TENANT", "expires_at": None},
                {
                    "role_code": "RECON_OPERATOR",
                    "org_unit_id": dept["id"],
                    "data_scope": "ORG_AND_CHILDREN",
                    "expires_at": None,
                },
            ]
        },
    )
    assert r_upd.status_code == 200, r_upd.text
    bindings = {b["role_code"]: b for b in r_upd.json()["data"]["role_bindings"]}
    assert bindings["FINANCE_APPROVER"]["org_unit_id"] == dept["id"]
    assert bindings["FINANCE_APPROVER"]["data_scope"] == "ORG_ONLY"
    assert bindings["FINANCE_APPROVER"]["expires_at"] is not None
    assert bindings["OPS_VIEWER"]["org_unit_id"] is None
    assert bindings["OPS_VIEWER"]["data_scope"] == "ALL_TENANT"

    # Verify structured before_state & after_state role_bindings recorded in immutable audit log
    audits = (
        await client.get("/api/v1/audit/logs?action=USER_ROLES_UPDATED", headers=hdrs)
    ).json()["data"]["items"]
    assert len(audits) >= 1
    latest = audits[0]
    assert "role_bindings" in (latest["before_state"] or {})
    assert "role_bindings" in (latest["after_state"] or {})
    after_fin = next(b for b in latest["after_state"]["role_bindings"] if b["role_code"] == "FINANCE_APPROVER")
    assert after_fin["org_unit_id"] == dept["id"]
    assert after_fin["data_scope"] == "ORG_ONLY"
    assert after_fin["expires_at"] is not None
