"""Tests for shared/iam_sdk (JWKS verification, effective AuthZ, ReconcileX permission mapping) and subsidiary transfers."""

from __future__ import annotations

from httpx import ASGITransport
import pytest

from app.main import app as iam_app
from eaop_iam_sdk import (
    IAMVerificationError,
    IAMVerifier,
    map_iam_permissions_to_reconcilex,
)
from tests.conftest import auth_headers, login_and_get_tokens, setup_group_hierarchy


async def test_shared_iam_sdk_verifies_rs256_and_maps_reconcilex_permissions(client):
    await setup_group_hierarchy(client)
    sub_a = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )
    # Create a FINANCE_APPROVER in sub_a
    r_fin = await client.post(
        "/api/v1/users",
        headers=auth_headers(sub_a["access_token"]),
        json={
            "email": "fin_mgr@sub-a.test",
            "display_name": "子公司A财务主管",
            "password": "FinPassword123!",
            "role_bindings": [{"role_code": "FINANCE_APPROVER"}],
        },
    )
    assert r_fin.status_code == 200
    fin_tok = await login_and_get_tokens(
        client,
        tenant_code="sub_a",
        identifier="fin_mgr@sub-a.test",
        password="FinPassword123!",
        app_code="reconcilex",
    )

    jwks = (await client.get("/.well-known/jwks.json")).json()
    verifier = IAMVerifier(
        iam_base_url="http://testserver",
        issuer="https://iam.eaop.internal",
        app_code="reconcilex",
        internal_service_key="test-reconcilex-internal-secret-key-0123456789",
        static_jwks=jwks,
        http_transport=ASGITransport(app=iam_app),
    )

    verified = await verifier.verify_bearer_token(fin_tok["access_token"])
    assert verified.email == "fin_mgr@sub-a.test"
    assert verified.claims.tenant_code == "sub_a"
    assert verified.effective_roles == ("FINANCE_APPROVER",)
    assert "reconcilex:approval:approve_l1" in verified.effective_permissions

    legacy_perms = map_iam_permissions_to_reconcilex(verified.effective_permissions)
    assert "approval:approve_l1" in legacy_perms
    assert "recon_job:run" in legacy_perms
    assert "approval:approve_l2" not in legacy_perms

    # After password change (token_version bump), SDK MUST reject old token on next uncached check!
    chg = await client.put(
        "/api/v1/auth/me/password",
        headers=auth_headers(fin_tok["access_token"]),
        json={"old_password": "FinPassword123!", "new_password": "FinNewPass456!"},
    )
    assert chg.status_code == 200
    verifier._authz_cache.clear()
    with pytest.raises(IAMVerificationError):
        await verifier.verify_bearer_token(fin_tok["access_token"])


async def test_cross_subsidiary_transfer_requires_group_hq_approval(client):
    await setup_group_hierarchy(client)
    hq_admin = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_admin@eaop.test", password="HqPassword123!"
    )
    sub_a_admin = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="admin_a@sub-a.test", password="SubAPassword123!"
    )

    # Create HR liaison and Bob in sub_a; HR approver in group_hq
    await client.post(
        "/api/v1/users",
        headers=auth_headers(hq_admin["access_token"]),
        json={
            "email": "hq_hr@eaop.test",
            "display_name": "集团HR审批官",
            "password": "HqHrPass123!",
            "role_bindings": [{"role_code": "GROUP_HR_APPROVER"}],
        },
    )
    await client.post(
        "/api/v1/users",
        headers=auth_headers(sub_a_admin["access_token"]),
        json={
            "email": "liaison_a@sub-a.test",
            "display_name": "子公司A人事专员",
            "password": "LiaisonPass123!",
            "role_bindings": [{"role_code": "SUBSIDIARY_HR_LIAISON"}],
        },
    )
    bob = (
        await client.post(
            "/api/v1/users",
            headers=auth_headers(sub_a_admin["access_token"]),
            json={
                "email": "bob@sub-a.test",
                "display_name": "鲍勃",
                "password": "BobPassword123!",
                "role_bindings": [{"role_code": "RECON_OPERATOR"}],
            },
        )
    ).json()["data"]

    liaison_tok = await login_and_get_tokens(
        client, tenant_code="sub_a", identifier="liaison_a@sub-a.test", password="LiaisonPass123!"
    )
    r_xfer = await client.post(
        "/api/v1/personnel-changes",
        headers=auth_headers(liaison_tok["access_token"]),
        json={
            "target_user_id": bob["id"],
            "change_type": "TRANSFER_BETWEEN_SUBSIDIARIES",
            "target_tenant_code": "sub_b",
            "target_role_codes": ["OPS_VIEWER"],
            "reason": "业务线调整，申请平调至华南子公司",
        },
    )
    assert r_xfer.status_code == 200, r_xfer.text
    pcr_id = r_xfer.json()["data"]["id"]

    # Group HQ HR Approver approves transfer
    hq_hr_tok = await login_and_get_tokens(
        client, tenant_code="group_hq", identifier="hq_hr@eaop.test", password="HqHrPass123!"
    )
    r_ok = await client.post(
        f"/api/v1/personnel-changes/{pcr_id}/review",
        headers=auth_headers(hq_hr_tok["access_token"]),
        json={"decision": "APPROVE", "comment": "同意跨子公司平调"},
    )
    assert r_ok.status_code == 200, r_ok.text

    # Bob loses sub_a access and gains sub_b OPS_VIEWER access
    assert (
        await client.post(
            "/api/v1/auth/login",
            json={"tenant_code": "sub_a", "identifier": "bob@sub-a.test", "password": "BobPassword123!"},
        )
    ).status_code == 401
    bob_sub_b = await login_and_get_tokens(
        client, tenant_code="sub_b", identifier="bob@sub-a.test", password="BobPassword123!"
    )
    assert bob_sub_b["profile"]["roles"] == ["OPS_VIEWER"]
