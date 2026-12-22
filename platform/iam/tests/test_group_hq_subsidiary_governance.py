"""Group HQ seamless switching, Subsidiary strict zero-cross-tenant isolation, and HQ <-> Subsidiary personnel changes."""

from __future__ import annotations

from tests.conftest import auth_headers, login_and_get_tokens, setup_group_hierarchy


async def test_group_hq_seamless_switch_vs_subsidiary_strict_isolation(client):
    env = await setup_group_hierarchy(client)

    # 1. GROUP_HQ Admin logs in -> sees group_hq + sub_a + sub_b as switchable
    hq_tok = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    hq_avail = {t["tenant_code"]: t["can_switch"] for t in hq_tok["profile"]["available_tenants"]}
    assert hq_avail == {"group_hq": True, "sub_a": True, "sub_b": True}

    # Seamless switch from GROUP_HQ -> sub_a
    sw_a = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=auth_headers(hq_tok["access_token"]),
        json={"target_tenant_code": "sub_a"},
    )
    assert sw_a.status_code == 200, sw_a.text
    sub_a_sup = sw_a.json()["data"]
    assert sub_a_sup["profile"]["tenant_code"] == "sub_a"
    assert sub_a_sup["profile"]["is_hq_supervisory_session"] is True
    assert sub_a_sup["profile"]["roles"] == ["GROUP_HQ_SUPERVISORY_VIEW"]

    # Supervisory session can READ sub_a users, but CANNOT mutate sub_a users (strict read-only oversight)
    r_read_a = await client.get("/api/v1/users", headers=auth_headers(sub_a_sup["access_token"]))
    assert r_read_a.status_code == 200
    assert any(u["email"] == "admin_a@sub-a.test" for u in r_read_a.json()["data"]["items"])

    r_mut_a = await client.post(
        "/api/v1/users",
        headers=auth_headers(sub_a_sup["access_token"]),
        json={
            "email": "intruder@sub-a.test",
            "display_name": "Should Fail",
            "password": "Password123!",
            "role_bindings": [{"role_code": "RECON_OPERATOR"}],
        },
    )
    assert r_mut_a.status_code == 403

    # Seamless switch from sub_a -> sub_b -> back to group_hq
    sw_b = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=auth_headers(sub_a_sup["access_token"]),
        json={"target_tenant_code": "sub_b"},
    )
    assert sw_b.status_code == 200
    assert sw_b.json()["data"]["profile"]["tenant_code"] == "sub_b"

    sw_back = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=auth_headers(sw_b.json()["data"]["access_token"]),
        json={"target_tenant_code": "group_hq"},
    )
    assert sw_back.status_code == 200
    assert sw_back.json()["data"]["profile"]["tenant_code"] == "group_hq"
    assert sw_back.json()["data"]["profile"]["is_hq_supervisory_session"] is False

    # 2. SUBSIDIARY A Admin logs in -> ZERO visibility of sub_b or group_hq, switching HARD BLOCKED (403)
    sub_a_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    sub_a_avail = sub_a_tok["profile"]["available_tenants"]
    assert len(sub_a_avail) == 1
    assert sub_a_avail[0]["tenant_code"] == "sub_a"
    assert sub_a_avail[0]["can_switch"] is False

    # Attempt cross-subsidiary switch sub_a -> sub_b => 403
    r_cross = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=auth_headers(sub_a_tok["access_token"]),
        json={"target_tenant_code": "sub_b"},
    )
    assert r_cross.status_code == 403
    assert r_cross.json()["code"] == "CROSS_TENANT_SWITCH_FORBIDDEN_403"

    # Attempt upward switch sub_a -> group_hq => 403
    r_up = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=auth_headers(sub_a_tok["access_token"]),
        json={"target_tenant_code": "group_hq"},
    )
    assert r_up.status_code == 403

    # Subsidiary A cannot inspect Subsidiary B's users by ID
    sub_b_tok = await login_and_get_tokens(
        client, tenant_code="sub_b", identifier="admin_b@sub-b.test", password="SubBPassword123!"
    )
    sub_b_admin_id = sub_b_tok["profile"]["user_id"]
    r_peek = await client.get(
        f"/api/v1/users/{sub_b_admin_id}", headers=auth_headers(sub_a_tok["access_token"])
    )
    assert r_peek.status_code == 404

    # Subsidiary A cannot mint a custom role with HQ switching or approval permissions
    r_escalate = await client.post(
        "/api/v1/roles",
        headers=auth_headers(sub_a_tok["access_token"]),
        json={
            "code": "ROGUE_HQ_ROLE",
            "name": "越权角色",
            "permission_codes": ["iam:group:switch_subsidiary"],
        },
    )
    assert r_escalate.status_code == 403

    # GROUP_HQ can list its child subsidiaries with real counts; SUBSIDIARY gets 403!
    r_subs_hq = await client.get("/api/v1/tenants/subsidiaries", headers=auth_headers(hq_tok["access_token"]))
    assert r_subs_hq.status_code == 200, r_subs_hq.text
    sub_codes = {s["tenant_code"]: s for s in r_subs_hq.json()["data"]}
    assert {"sub_a", "sub_b"} <= set(sub_codes.keys())
    assert sub_codes["sub_a"]["user_count"] >= 1
    assert sub_codes["sub_a"]["org_count"] >= 1

    r_subs_sub = await client.get("/api/v1/tenants/subsidiaries", headers=auth_headers(sub_a_tok["access_token"]))
    assert r_subs_sub.status_code == 403


async def test_personnel_change_promotion_to_hq_and_demotion_to_subsidiary(client):
    """End-to-end Group HQ <-> Subsidiary personnel lifecycle:
    1. Subsidiary A HR Liaison requests PROMOTE_TO_HQ for employee Alice.
    2. Subsidiary B cannot see the ticket; Liaison cannot self-approve.
    3. Group HQ HR Approver approves -> Alice's sub_a access & token are revoked, Alice gains GROUP_AUDITOR + HQ switch right.
    4. Group HQ Admin requests DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY for Alice to sub_b (even passing revoke_source=False).
    5. Proposer cannot self-approve (SoD 409); Group HR Approver approves -> ALL HQ permissions & tokens are FORCIBLY stripped;
       Alice can no longer log into group_hq or switch across subsidiaries, and operates strictly inside sub_b.
    """
    await setup_group_hierarchy(client)

    hq_admin = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    sub_a_admin = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    sub_b_admin = await login_and_get_tokens(
        client, tenant_code="sub_b", identifier="admin_b@sub-b.test", password="SubBPassword123!"
    )

    # Create GROUP_HR_APPROVER in group_hq
    r_hr_hq = await client.post(
        "/api/v1/users",
        headers=auth_headers(hq_admin["access_token"]),
        json={
            "email": "hr_approver@eaop.test",
            "display_name": "集团人事审批官",
            "password": "HrApprove123!",
            "role_bindings": [{"role_code": "GROUP_HR_APPROVER"}],
        },
    )
    assert r_hr_hq.status_code == 200, r_hr_hq.text

    # Create SUBSIDIARY_HR_LIAISON and employee Alice in sub_a
    r_liaison_a = await client.post(
        "/api/v1/users",
        headers=auth_headers(sub_a_admin["access_token"]),
        json={
            "email": "hr_liaison@sub-a.test",
            "display_name": "子公司A人事对接专员",
            "password": "LiaisonA123!",
            "role_bindings": [{"role_code": "SUBSIDIARY_HR_LIAISON"}],
        },
    )
    assert r_liaison_a.status_code == 200, r_liaison_a.text

    r_alice = await client.post(
        "/api/v1/users",
        headers=auth_headers(sub_a_admin["access_token"]),
        json={
            "email": "alice@sub-a.test",
            "display_name": "爱丽丝",
            "password": "AlicePass123!",
            "role_bindings": [{"role_code": "RECON_OPERATOR"}],
        },
    )
    assert r_alice.status_code == 200, r_alice.text
    alice_id = r_alice.json()["data"]["id"]

    # Alice logs into sub_a (old session to test immediate invalidation)
    alice_sub_a_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="alice@sub-a.test", password="AlicePass123!"
    )

    # --- STEP 1: Sub A Liaison submits PROMOTE_TO_HQ for Alice ---
    liaison_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="hr_liaison@sub-a.test", password="LiaisonA123!"
    )
    r_promote = await client.post(
        "/api/v1/personnel-changes",
        headers=auth_headers(liaison_tok["access_token"]),
        json={
            "target_user_id": alice_id,
            "change_type": "PROMOTE_TO_HQ",
            "target_role_codes": ["GROUP_AUDITOR"],
            "revoke_source_membership": True,
            "reason": "业绩突出，经集团决定升职调入集团内控审计部",
        },
    )
    assert r_promote.status_code == 200, r_promote.text
    pcr_promote = r_promote.json()["data"]
    assert pcr_promote["status"] == "PENDING"
    assert pcr_promote["target_tenant_code"] == "group_hq"

    # Sub B Admin CANNOT see Sub A's personnel change request!
    sub_b_list = (
        await client.get("/api/v1/personnel-changes", headers=auth_headers(sub_b_admin["access_token"]))
    ).json()["data"]
    assert len(sub_b_list) == 0

    # Sub A Liaison CANNOT approve their own request (403)
    r_self = await client.post(
        f"/api/v1/personnel-changes/{pcr_promote['id']}/review",
        headers=auth_headers(liaison_tok["access_token"]),
        json={"decision": "APPROVE"},
    )
    assert r_self.status_code == 403

    # --- STEP 2: Group HQ HR Approver approves PROMOTE_TO_HQ ---
    hq_approver = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hr_approver@eaop.test", password="HrApprove123!"
    )
    r_app1 = await client.post(
        f"/api/v1/personnel-changes/{pcr_promote['id']}/review",
        headers=auth_headers(hq_approver["access_token"]),
        json={"decision": "APPROVE", "comment": "同意升职调入集团总部"},
    )
    assert r_app1.status_code == 200, r_app1.text
    assert r_app1.json()["data"]["status"] == "APPROVED"

    # Alice's OLD sub_a token MUST be rejected immediately (token_version bumped + session revoked)
    assert (
        await client.get("/api/v1/auth/me", headers=auth_headers(alice_sub_a_tok["access_token"]))
    ).status_code == 401

    # Alice can NO LONGER log into sub_a directly
    r_old_login = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": "sub_a", "identifier": "alice@sub-a.test", "password": "AlicePass123!"},
    )
    assert r_old_login.status_code == 401

    # Alice logs into group_hq with GROUP_AUDITOR permissions and CAN seamlessly switch to sub_a & sub_b!
    alice_hq_tok = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="alice@sub-a.test", password="AlicePass123!"
    )
    assert "GROUP_AUDITOR" in alice_hq_tok["profile"]["roles"]
    assert "iam:group:switch_subsidiary" in alice_hq_tok["profile"]["permissions"]
    r_alice_sw = await client.post(
        "/api/v1/auth/switch-tenant",
        headers=auth_headers(alice_hq_tok["access_token"]),
        json={"target_tenant_code": "sub_b"},
    )
    assert r_alice_sw.status_code == 200
    alice_sup_sub_b_token = r_alice_sw.json()["data"]["access_token"]

    # --- STEP 3: Group HQ Admin initiates DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY (Alice -> sub_b) ---
    r_demote = await client.post(
        "/api/v1/personnel-changes",
        headers=auth_headers(hq_admin["access_token"]),
        json={
            "target_user_id": alice_id,
            "change_type": "DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY",
            "target_tenant_code": "sub_b",
            "target_role_codes": ["FINANCE_APPROVER"],
            "revoke_source_membership": False,  # Even if caller passes False, backend MUST force True!
            "reason": "集团委派空降至华南供应链子公司担任财务审批主管",
        },
    )
    assert r_demote.status_code == 200, r_demote.text
    pcr_demote = r_demote.json()["data"]
    assert pcr_demote["revoke_source_membership"] is True  # Forced invariant!

    # SoD: Proposer (hq_admin) CANNOT approve their own demotion/parachute request (409)!
    r_self_hq = await client.post(
        f"/api/v1/personnel-changes/{pcr_demote['id']}/review",
        headers=auth_headers(hq_admin["access_token"]),
        json={"decision": "APPROVE"},
    )
    assert r_self_hq.status_code == 409
    assert r_self_hq.json()["code"] == "SOD_VIOLATION_409"

    # Distinct Group HR Approver approves -> ALL HQ privileges & tokens stripped immediately!
    r_app2 = await client.post(
        f"/api/v1/personnel-changes/{pcr_demote['id']}/review",
        headers=auth_headers(hq_approver["access_token"]),
        json={"decision": "APPROVE", "comment": "同意空降至华南子公司，同步撤出集团总部权限"},
    )
    assert r_app2.status_code == 200, r_app2.text
    summary = r_app2.json()["data"]["execution_summary"]
    assert "GROUP_AUDITOR" in summary["revoked_source_roles"]
    assert summary["granted_target_roles"] == ["FINANCE_APPROVER"]

    # CRITICAL SECURITY CHECK: Alice's old HQ Access Token, old HQ Refresh Token, AND old Supervisory Token ALL fail!
    assert (await client.get("/api/v1/auth/me", headers=auth_headers(alice_hq_tok["access_token"]))).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=auth_headers(alice_sup_sub_b_token))).status_code == 401
    assert (
        await client.post("/api/v1/auth/refresh", json={"refresh_token": alice_hq_tok["refresh_token"]})
    ).status_code == 401

    # Alice can NO LONGER log into group_hq!
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"tenant_code": "group_hq", "identifier": "alice@sub-a.test", "password": "AlicePass123!"},
        )
    ).status_code == 401

    # Alice logs into sub_b -> has ONLY sub_b FINANCE_APPROVER role, NO HQ switch right, CANNOT switch to group_hq or sub_a!
    alice_sub_b_tok = await login_and_get_tokens(
        client, tenant_code="sub_b", identifier="alice@sub-a.test", password="AlicePass123!"
    )
    assert alice_sub_b_tok["profile"]["roles"] == ["FINANCE_APPROVER"]
    assert "iam:group:switch_subsidiary" not in alice_sub_b_tok["profile"]["permissions"]
    assert len(alice_sub_b_tok["profile"]["available_tenants"]) == 1
    assert alice_sub_b_tok["profile"]["available_tenants"][0]["tenant_code"] == "sub_b"

    assert (
        await client.post(
            "/api/v1/auth/switch-tenant",
            headers=auth_headers(alice_sub_b_tok["access_token"]),
            json={"target_tenant_code": "group_hq"},
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/auth/switch-tenant",
            headers=auth_headers(alice_sub_b_tok["access_token"]),
            json={"target_tenant_code": "sub_a"},
        )
    ).status_code == 403
