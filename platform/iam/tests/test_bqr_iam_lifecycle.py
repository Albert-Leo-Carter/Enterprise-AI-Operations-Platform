"""Regression tests for EAOP BQR-B IAM lifecycle, sync isolation, refresh switchability, and user stats."""

from __future__ import annotations

from pathlib import Path
import tempfile
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, select, text

from app.cli.sync_reconcilex import sync_from_reconcilex
from app.core.crypto import hash_password
from app.db.session import AsyncSessionLocal
from app.models.org import IAMTenantMembership, IAMUserOrgUnit
from app.models.personnel_change import IAMPersonnelChangeRequest
from app.models.platform import IAMUser
from app.models.rbac import IAMRole, IAMUserRole
from tests.conftest import auth_headers, login_and_get_tokens, setup_group_hierarchy


def _init_rx_sqlite(rx_url: str):
    eng = create_engine(rx_url, future=True)
    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE tenants (id TEXT PRIMARY KEY, tenant_code TEXT, name TEXT, status TEXT, iam_tenant_id TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE users (id TEXT PRIMARY KEY, tenant_id TEXT, email TEXT, full_name TEXT, "
                "password_hash TEXT, is_active BOOLEAN, iam_user_id TEXT, created_at TEXT)"
            )
        )
        conn.execute(text("CREATE TABLE roles (id TEXT PRIMARY KEY, code TEXT)"))
        conn.execute(text("CREATE TABLE user_roles (tenant_id TEXT, user_id TEXT, role_id TEXT)"))
    return eng


async def _create_sub_a_employee(client, sub_a_hdrs: dict, *, email: str, name: str, role_code: str = "RECON_OPERATOR"):
    resp = await client.post(
        "/api/v1/users",
        headers=sub_a_hdrs,
        json={
            "email": email,
            "display_name": name,
            "password": "EmpPassword123!",
            "role_bindings": [{"role_code": role_code, "data_scope": "ALL_TENANT"}],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


# ---------------------------------------------------------------------------
# IAM01: Stale PCR approval must NOT resurrect SUSPENDED/REMOVED member;
#        Suspending a member must auto-cancel their pending PCRs.
# ---------------------------------------------------------------------------
async def test_iam01_suspend_member_auto_cancels_pending_pcr_and_stale_approval_returns_409(client):
    env = await setup_group_hierarchy(client)
    sub_a_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    sub_a_hdrs = auth_headers(sub_a_tok["access_token"])
    hq_tok = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    hq_hdrs = auth_headers(hq_tok["access_token"])

    # Create a SUBSIDIARY_HR_LIAISON user in sub_a who holds iam:personnel_change:submit
    await _create_sub_a_employee(
        client, sub_a_hdrs, email="hr_iam01@sub-a.test", name="子公司HR", role_code="SUBSIDIARY_HR_LIAISON"
    )
    hr_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="hr_iam01@sub-a.test", password="EmpPassword123!"
    )
    hr_hdrs = auth_headers(hr_tok["access_token"])

    # Case A: Suspending a member automatically cancels their PENDING PCR
    emp1 = await _create_sub_a_employee(client, sub_a_hdrs, email="emp1_iam01@sub-a.test", name="员工一")
    pcr1_resp = await client.post(
        "/api/v1/personnel-changes",
        headers=hr_hdrs,
        json={
            "target_user_id": emp1["id"],
            "change_type": "ROLE_CHANGE_REQUEST",
            "target_role_codes": ["OPS_VIEWER"],
            "revoke_source_membership": False,
            "reason": "IAM01 自动作废回归测试",
        },
    )
    assert pcr1_resp.status_code == 200, pcr1_resp.text
    pcr1_id = pcr1_resp.json()["data"]["id"]

    # Suspend emp1
    susp_resp = await client.patch(
        f"/api/v1/users/{emp1['id']}",
        headers=sub_a_hdrs,
        json={"membership_status": "SUSPENDED"},
    )
    assert susp_resp.status_code == 200, susp_resp.text

    # Pending PCR should now be CANCELLED
    async with AsyncSessionLocal() as sess:
        pcr1_row = await sess.scalar(
            select(IAMPersonnelChangeRequest).where(IAMPersonnelChangeRequest.id == UUID(pcr1_id))
        )
        assert pcr1_row is not None
        assert pcr1_row.status == "CANCELLED"

    # Case B: Even if a stale PENDING PCR somehow survives while source membership is SUSPENDED/REMOVED,
    #         approving it MUST return 409 Conflict and MUST NOT resurrect membership to ACTIVE.
    for stale_status in ("SUSPENDED", "REMOVED"):
        emp = await _create_sub_a_employee(
            client, sub_a_hdrs, email=f"emp_{stale_status.lower()}_iam01@sub-a.test", name=f"员工_{stale_status}"
        )
        pcr_resp = await client.post(
            "/api/v1/personnel-changes",
            headers=hr_hdrs,
            json={
                "target_user_id": emp["id"],
                "change_type": "ROLE_CHANGE_REQUEST",
                "target_role_codes": ["OPS_VIEWER"],
                "revoke_source_membership": False,
                "reason": f"IAM01 stale {stale_status} 审批防复活测试",
            },
        )
        assert pcr_resp.status_code == 200, pcr_resp.text
        pcr_id = pcr_resp.json()["data"]["id"]

        # Simulate out-of-band / concurrent membership suspension or removal while PCR stays PENDING
        async with AsyncSessionLocal() as sess:
            mem = await sess.scalar(
                select(IAMTenantMembership).where(
                    IAMTenantMembership.tenant_id == UUID(env["sub_a"]["id"]),
                    IAMTenantMembership.user_id == UUID(emp["id"]),
                )
            )
            assert mem is not None
            mem.status = stale_status
            await sess.commit()

        approve_resp = await client.post(
            f"/api/v1/personnel-changes/{pcr_id}/review",
            headers=hq_hdrs,
            json={"decision": "APPROVE", "comment": "尝试审批旧单"},
        )
        assert approve_resp.status_code == 409, approve_resp.text

        # Membership MUST remain SUSPENDED / REMOVED (never resurrected to ACTIVE!)
        async with AsyncSessionLocal() as sess:
            mem_after = await sess.scalar(
                select(IAMTenantMembership).where(
                    IAMTenantMembership.tenant_id == UUID(env["sub_a"]["id"]),
                    IAMTenantMembership.user_id == UUID(emp["id"]),
                )
            )
            assert mem_after is not None
            assert mem_after.status == stale_status

    # Case C: Cross-tenant PROMOTE_TO_HQ where target HQ membership already exists in SUSPENDED state -> 409
    emp_cross = await _create_sub_a_employee(client, sub_a_hdrs, email="emp_cross_iam01@sub-a.test", name="跨租户停用测试")
    async with AsyncSessionLocal() as sess:
        sess.add(
            IAMTenantMembership(
                tenant_id=UUID(env["hq"]["id"]),
                user_id=UUID(emp_cross["id"]),
                status="SUSPENDED",
            )
        )
        await sess.commit()

    pcr_cross = await client.post(
        "/api/v1/personnel-changes",
        headers=hr_hdrs,
        json={
            "target_user_id": emp_cross["id"],
            "change_type": "PROMOTE_TO_HQ",
            "target_role_codes": ["GROUP_AUDITOR"],
            "revoke_source_membership": True,
            "reason": "IAM01 目标租户停用成员防复活测试",
        },
    )
    assert pcr_cross.status_code == 200, pcr_cross.text
    pcr_cross_id = pcr_cross.json()["data"]["id"]

    approve_cross = await client.post(
        f"/api/v1/personnel-changes/{pcr_cross_id}/review",
        headers=hq_hdrs,
        json={"decision": "APPROVE", "comment": "尝试通过"},
    )
    assert approve_cross.status_code == 409, approve_cross.text
    async with AsyncSessionLocal() as sess:
        hq_mem_after = await sess.scalar(
            select(IAMTenantMembership).where(
                IAMTenantMembership.tenant_id == UUID(env["hq"]["id"]),
                IAMTenantMembership.user_id == UUID(emp_cross["id"]),
            )
        )
        assert hq_mem_after is not None
        assert hq_mem_after.status == "SUSPENDED"


# ---------------------------------------------------------------------------
# IAM02: Same-tenant ROLE_CHANGE_REQUEST without target_org_unit_id MUST
#        preserve primary org, secondary/concurrent orgs, and position titles.
# ---------------------------------------------------------------------------
async def test_iam02_same_tenant_role_change_preserves_orgs_and_positions(client):
    await setup_group_hierarchy(client)
    sub_a_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    sub_a_hdrs = auth_headers(sub_a_tok["access_token"])
    hq_tok = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    hq_hdrs = auth_headers(hq_tok["access_token"])

    # Create two departments under sub_a root
    tree_resp = await client.get("/api/v1/orgs/tree", headers=sub_a_hdrs)
    assert tree_resp.status_code == 200
    root_org_id = tree_resp.json()["data"][0]["id"]

    dept1_resp = await client.post(
        "/api/v1/orgs",
        headers=sub_a_hdrs,
        json={"parent_id": root_org_id, "org_code": "FIN_DEPT", "name": "财务部", "org_type": "DEPARTMENT"},
    )
    assert dept1_resp.status_code == 200, dept1_resp.text
    dept1_id = dept1_resp.json()["data"]["id"]

    dept2_resp = await client.post(
        "/api/v1/orgs",
        headers=sub_a_hdrs,
        json={"parent_id": root_org_id, "org_code": "RISK_DEPT", "name": "风控部", "org_type": "DEPARTMENT"},
    )
    assert dept2_resp.status_code == 200, dept2_resp.text
    dept2_id = dept2_resp.json()["data"]["id"]

    # Create user with primary org + concurrent org + position titles
    u_resp = await client.post(
        "/api/v1/users",
        headers=sub_a_hdrs,
        json={
            "email": "org_keep@sub-a.test",
            "display_name": "财务兼风控经理",
            "password": "OrgKeepPass123!",
            "orgs": [
                {"org_unit_id": dept1_id, "is_primary": True, "position_title": "高级财务经理"},
                {"org_unit_id": dept2_id, "is_primary": False, "position_title": "兼职风控委员"},
            ],
            "role_bindings": [{"role_code": "RECON_OPERATOR", "data_scope": "ALL_TENANT"}],
        },
    )
    assert u_resp.status_code == 200, u_resp.text
    user_id = u_resp.json()["data"]["id"]

    # Create a SUBSIDIARY_HR_LIAISON user in sub_a to submit ROLE_CHANGE_REQUEST
    await _create_sub_a_employee(
        client, sub_a_hdrs, email="hr_iam02@sub-a.test", name="子公司HR2", role_code="SUBSIDIARY_HR_LIAISON"
    )
    hr_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="hr_iam02@sub-a.test", password="EmpPassword123!"
    )
    hr_hdrs = auth_headers(hr_tok["access_token"])

    # Submit ROLE_CHANGE_REQUEST without specifying target_org_unit_id
    pcr_resp = await client.post(
        "/api/v1/personnel-changes",
        headers=hr_hdrs,
        json={
            "target_user_id": user_id,
            "change_type": "ROLE_CHANGE_REQUEST",
            "target_role_codes": ["OPS_VIEWER"],
            "revoke_source_membership": False,
            "reason": "同租户仅调整业务角色，保持原部门与职位",
        },
    )
    assert pcr_resp.status_code == 200, pcr_resp.text
    pcr_id = pcr_resp.json()["data"]["id"]

    approve_resp = await client.post(
        f"/api/v1/personnel-changes/{pcr_id}/review",
        headers=hq_hdrs,
        json={"decision": "APPROVE", "comment": "同意仅调整角色"},
    )
    assert approve_resp.status_code == 200, approve_resp.text

    # Verify roles updated AND both org bindings + position titles preserved untouched
    u_after = await client.get(f"/api/v1/users/{user_id}", headers=sub_a_hdrs)
    assert u_after.status_code == 200, u_after.text
    data = u_after.json()["data"]
    assert [rb["role_code"] for rb in data["role_bindings"]] == ["OPS_VIEWER"]
    orgs_by_id = {o["org_unit_id"]: o for o in data["orgs"]}
    assert set(orgs_by_id.keys()) == {dept1_id, dept2_id}
    assert orgs_by_id[dept1_id]["is_primary"] is True
    assert orgs_by_id[dept1_id]["position_title"] == "高级财务经理"
    assert orgs_by_id[dept2_id]["is_primary"] is False
    assert orgs_by_id[dept2_id]["position_title"] == "兼职风控委员"


# ---------------------------------------------------------------------------
# IAM03 & IAM04:
#   IAM03: Re-running sync_reconcilex MUST NOT delete manually granted IAM roles
#          (tracked via IAMUserRole.grant_source).
#   IAM04: Revoking a role via sync_reconcilex MUST bump token_version and
#          revoke active refresh sessions so old Access & Refresh tokens fail (401).
# ---------------------------------------------------------------------------
async def test_iam03_and_iam04_sync_preserves_manual_roles_and_invalidates_tokens_on_role_revoke(client):
    await setup_group_hierarchy(client)

    with tempfile.TemporaryDirectory(prefix="rx_sync_bqr_") as tmpdir:
        rx_db = (Path(tmpdir) / "rx_bqr.db").as_posix()
        rx_url = f"sqlite:///{rx_db}"
        eng = _init_rx_sqlite(rx_url)
        try:
            t1_id = uuid4()
            u1_id = uuid4()
            r_op_id = uuid4()
            r_view_id = uuid4()
            pwd_hash = hash_password("SyncBqrPass123!")

            with eng.begin() as conn:
                conn.execute(
                    text("INSERT INTO tenants VALUES (:id, 'bqr_rx_sub', 'BQR同步子公司', 'ACTIVE', NULL)"),
                    {"id": str(t1_id)},
                )
                conn.execute(
                    text("INSERT INTO roles VALUES (:id, :code)"),
                    [{"id": str(r_op_id), "code": "RECON_OPERATOR"}, {"id": str(r_view_id), "code": "OPS_VIEWER"}],
                )
                conn.execute(
                    text(
                        "INSERT INTO users VALUES (:id, :tid, 'u1@bqr-rx.test', '同步员工', :ph, 1, NULL, '2026-12-21T00:00:00Z')"
                    ),
                    {"id": str(u1_id), "tid": str(t1_id), "ph": pwd_hash},
                )
                conn.execute(
                    text("INSERT INTO user_roles VALUES (:tid, :uid, :rid)"),
                    [
                        {"tid": str(t1_id), "uid": str(u1_id), "rid": str(r_op_id)},
                        {"tid": str(t1_id), "uid": str(u1_id), "rid": str(r_view_id)},
                    ],
                )

            # 1. Initial sync grants RECON_OPERATOR and OPS_VIEWER from RECONCILEX_SYNC
            r1 = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["bqr_rx_sub"],
                hq_tenant_code="group_hq",
            )
            assert r1["synced_role_bindings"] == 2

            # 2. Independently grant an IAM-only role (SUBSIDIARY_HR_LIAISON) with MANUAL grant_source
            async with AsyncSessionLocal() as sess:
                hr_role = await sess.scalar(
                    select(IAMRole).where(
                        IAMRole.tenant_id == t1_id,
                        IAMRole.code == "SUBSIDIARY_HR_LIAISON",
                    )
                )
                assert hr_role is not None
                sess.add(
                    IAMUserRole(
                        tenant_id=t1_id,
                        user_id=u1_id,
                        role_id=hr_role.id,
                        org_unit_id=None,
                        org_scope_key="*",
                        data_scope="ALL_TENANT",
                        grant_source="MANUAL",
                    )
                )
                await sess.commit()

            # 3. Re-run sync with unchanged ReconcileX roles -> MANUAL role MUST be preserved!
            r2 = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["bqr_rx_sub"],
                hq_tenant_code="group_hq",
            )
            assert r2["revoked_role_bindings"] == 0

            tok = await login_and_get_tokens(
                client, tenant_code="bqr_rx_sub", identifier="u1@bqr-rx.test", password="SyncBqrPass123!"
            )
            assert set(tok["profile"]["roles"]) == {"RECON_OPERATOR", "OPS_VIEWER", "SUBSIDIARY_HR_LIAISON"}

            # Record token_version before role revocation
            async with AsyncSessionLocal() as sess:
                u_before = await sess.scalar(select(IAMUser).where(IAMUser.id == u1_id))
                ver_before = u_before.token_version

            # 4. Revoke ONLY OPS_VIEWER in ReconcileX (user remains active!) and re-sync
            with eng.begin() as conn:
                conn.execute(
                    text("DELETE FROM user_roles WHERE user_id = :uid AND role_id = :rid"),
                    {"uid": str(u1_id), "rid": str(r_view_id)},
                )
            r3 = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["bqr_rx_sub"],
                hq_tenant_code="group_hq",
            )
            assert r3["revoked_role_bindings"] == 1

            # IAM04: token_version MUST increment and old Access + Refresh tokens MUST be rejected (401)
            async with AsyncSessionLocal() as sess:
                u_after = await sess.scalar(select(IAMUser).where(IAMUser.id == u1_id))
                assert u_after.token_version == ver_before + 1

            assert (await client.get("/api/v1/auth/me", headers=auth_headers(tok["access_token"]))).status_code == 401
            assert (
                await client.post("/api/v1/auth/refresh", json={"refresh_token": tok["refresh_token"]})
            ).status_code == 401

            # Fresh login shows OPS_VIEWER removed, RECON_OPERATOR kept, and MANUAL role SUBSIDIARY_HR_LIAISON preserved!
            tok2 = await login_and_get_tokens(
                client, tenant_code="bqr_rx_sub", identifier="u1@bqr-rx.test", password="SyncBqrPass123!"
            )
            assert set(tok2["profile"]["roles"]) == {"RECON_OPERATOR", "SUBSIDIARY_HR_LIAISON"}
        finally:
            eng.dispose()


# ---------------------------------------------------------------------------
# IAM06: Dual HQ + Subsidiary member retains switch-back entry after refresh,
#        and converges (loses switchability) when HQ authority is revoked.
# ---------------------------------------------------------------------------
async def test_iam06_dual_hq_subsidiary_member_retains_switch_after_refresh_and_converges_on_revoke(client):
    env = await setup_group_hierarchy(client)
    hq_tok = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    hq_hdrs = auth_headers(hq_tok["access_token"])
    hq_user_id = UUID(hq_tok["profile"]["user_id"])
    sub_a_id = UUID(env["sub_a"]["id"])
    hq_id = UUID(env["hq"]["id"])

    # Give hq_admin an active membership + role in sub_a (making them a dual HQ + Subsidiary member)
    async with AsyncSessionLocal() as sess:
        sess.add(IAMTenantMembership(tenant_id=sub_a_id, user_id=hq_user_id, status="ACTIVE"))
        sub_role = await sess.scalar(
            select(IAMRole).where(IAMRole.tenant_id == sub_a_id, IAMRole.code == "OPS_VIEWER")
        )
        assert sub_role is not None
        sess.add(
            IAMUserRole(
                tenant_id=sub_a_id,
                user_id=hq_user_id,
                role_id=sub_role.id,
                org_unit_id=None,
                org_scope_key="*",
                data_scope="ALL_TENANT",
            )
        )
        await sess.commit()

    # Switch from group_hq -> sub_a
    sw_resp = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=hq_hdrs,
        json={"target_tenant_code": "sub_a"},
    )
    assert sw_resp.status_code == 200, sw_resp.text
    sw_data = sw_resp.json()["data"]
    assert sw_data["profile"]["tenant_code"] == "sub_a"
    assert sw_data["profile"]["is_hq_supervisory_session"] is False
    assert sw_data["profile"]["hq_tenant_id"] == str(hq_id)
    assert any(t["tenant_code"] == "group_hq" and t["can_switch"] for t in sw_data["profile"]["available_tenants"])

    # Refresh token while in sub_a -> MUST preserve hq_tenant_id & switchable group_hq entry!
    ref1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": sw_data["refresh_token"]})
    assert ref1.status_code == 200, ref1.text
    ref1_data = ref1.json()["data"]
    assert ref1_data["profile"]["tenant_code"] == "sub_a"
    assert ref1_data["profile"]["is_hq_supervisory_session"] is False
    assert ref1_data["profile"]["hq_tenant_id"] == str(hq_id)
    switchable_codes = [t["tenant_code"] for t in ref1_data["profile"]["available_tenants"] if t["can_switch"]]
    assert "group_hq" in switchable_codes

    # Now revoke user's HQ membership (SUSPENDED) -> next refresh MUST converge and drop switchable_tenants!
    async with AsyncSessionLocal() as sess:
        hq_mem = await sess.scalar(
            select(IAMTenantMembership).where(
                IAMTenantMembership.tenant_id == hq_id,
                IAMTenantMembership.user_id == hq_user_id,
            )
        )
        assert hq_mem is not None
        hq_mem.status = "SUSPENDED"
        await sess.commit()

    ref2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": ref1_data["refresh_token"]})
    assert ref2.status_code == 200, ref2.text
    ref2_profile = ref2.json()["data"]["profile"]
    assert ref2_profile["hq_tenant_id"] is None
    assert [t for t in ref2_profile["available_tenants"] if t["can_switch"]] == []
    assert [t["tenant_code"] for t in ref2_profile["available_tenants"]] == ["sub_a"]


# ---------------------------------------------------------------------------
# UI01: GET /api/v1/users returns full-tenant active_total regardless of page_size
# ---------------------------------------------------------------------------
async def test_ui01_users_list_returns_full_tenant_active_total(client):
    await setup_group_hierarchy(client)
    sub_a_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    sub_a_hdrs = auth_headers(sub_a_tok["access_token"])

    u1 = await _create_sub_a_employee(client, sub_a_hdrs, email="ui01_1@sub-a.test", name="活跃一")
    await _create_sub_a_employee(client, sub_a_hdrs, email="ui01_2@sub-a.test", name="活跃二")
    await _create_sub_a_employee(client, sub_a_hdrs, email="ui01_3@sub-a.test", name="活跃三")

    # Suspend u1 -> total non-removed in sub_a is 4 (admin_a + 3), active_total is 3
    susp = await client.patch(
        f"/api/v1/users/{u1['id']}",
        headers=sub_a_hdrs,
        json={"membership_status": "SUSPENDED"},
    )
    assert susp.status_code == 200, susp.text

    # Request only page_size=1 so items has length 1, yet total=4 and active_total=3!
    resp = await client.get("/api/v1/users?page=1&page_size=1", headers=sub_a_hdrs)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert len(data["items"]) == 1
    assert data["total"] == 4
    assert data["active_total"] == 3
