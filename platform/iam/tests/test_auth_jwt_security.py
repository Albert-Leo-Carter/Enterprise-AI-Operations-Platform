"""Authentication, RS256 JWKS, Refresh Token rotation/reuse detection, and runtime security tests."""

from __future__ import annotations

import json

import jwt
from jwt.algorithms import RSAAlgorithm
import pytest

from app.core.config import Settings, validate_runtime_security
from tests.conftest import auth_headers, login_and_get_tokens


async def test_jwks_discovery_and_pii_free_rs256_token(client):
    disc = await client.get("/.well-known/eaop-iam-configuration")
    assert disc.status_code == 200
    assert "RS256" in disc.json()["id_token_signing_alg_values_supported"]

    jwks_resp = await client.get("/.well-known/jwks.json")
    assert jwks_resp.status_code == 200
    keys = jwks_resp.json()["keys"]
    assert len(keys) >= 1
    assert keys[0]["alg"] == "RS256"
    assert keys[0]["kty"] == "RSA"

    tokens = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    access_jwt = tokens["access_token"]
    header = jwt.get_unverified_header(access_jwt)
    assert header["alg"] == "RS256"
    assert header["typ"] == "at+jwt"
    assert header["kid"] == keys[0]["kid"]

    pub_key = RSAAlgorithm.from_jwk(json.dumps(keys[0]))
    claims = jwt.decode(
        access_jwt,
        pub_key,
        algorithms=["RS256"],
        issuer="https://iam.eaop.internal",
        audience="eaop_iam",
    )
    # Strict JWT non-sensitive / PII-free assertion
    for forbidden_claim in ("email", "password", "password_hash", "phone", "mobile", "permissions", "secret"):
        assert forbidden_claim not in claims, f"Sensitive/bloated claim '{forbidden_claim}' must NOT be inside JWT"
    assert claims["tcode"] == "platform"
    assert claims["ttype"] == "PLATFORM"
    assert "PLATFORM_SUPER_ADMIN" in claims["roles"]
    assert len(claims["pver"]) == 8


async def test_signing_key_zero_downtime_rotation(client):
    tokens_v1 = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    old_kid = jwt.get_unverified_header(tokens_v1["access_token"])["kid"]

    rot = await client.post("/api/v1/signing-keys/rotate", headers=auth_headers(tokens_v1["access_token"]))
    assert rot.status_code == 200, rot.text
    new_kid = rot.json()["data"]["active_kid"]
    assert new_kid != old_kid

    # JWKS exposes both ACTIVE and VERIFY_ONLY keys
    jwks = (await client.get("/.well-known/jwks.json")).json()["keys"]
    kids = {k["kid"] for k in jwks}
    assert old_kid in kids and new_kid in kids

    # Old token still verifies cleanly during grace window
    me_old = await client.get("/api/v1/auth/me", headers=auth_headers(tokens_v1["access_token"]))
    assert me_old.status_code == 200

    # New login uses new kid
    tokens_v2 = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    assert jwt.get_unverified_header(tokens_v2["access_token"])["kid"] == new_kid


async def test_refresh_token_rotation_and_reuse_attack_circuit_breaker(client):
    tokens1 = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    rt1 = tokens1["refresh_token"]

    # Normal one-time rotation: rt1 -> (at2, rt2)
    r2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert r2.status_code == 200, r2.text
    tokens2 = r2.json()["data"]
    rt2 = tokens2["refresh_token"]
    at2 = tokens2["access_token"]
    assert rt2 != rt1

    # at2 is valid before replay
    assert (await client.get("/api/v1/auth/me", headers=auth_headers(at2))).status_code == 200

    # ATTACK: Replay already-rotated rt1 -> MUST trigger family circuit breaker!
    replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert replay.status_code == 401
    assert replay.json()["code"] == "TOKEN_REVOKED_401"

    # Both rt2 AND at2 in the compromised family MUST now be rejected immediately!
    r_after = await client.post("/api/v1/auth/refresh", json={"refresh_token": rt2})
    assert r_after.status_code == 401
    me_after = await client.get("/api/v1/auth/me", headers=auth_headers(at2))
    assert me_after.status_code == 401

    # Verify high-severity TOKEN_REUSE_ALERT logged in login logs
    fresh = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    logs = (
        await client.get(
            "/api/v1/audit/login-logs?event_type=TOKEN_REUSE_ALERT",
            headers=auth_headers(fresh["access_token"]),
        )
    ).json()["data"]["items"]
    assert len(logs) >= 1


async def test_logout_revocation_and_password_change_invalidates_old_tokens(client):
    t1 = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    t2 = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )

    # Logout t1 revokes only t1
    out = await client.post("/api/v1/auth/logout", headers=auth_headers(t1["access_token"]))
    assert out.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=auth_headers(t1["access_token"]))).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=auth_headers(t2["access_token"]))).status_code == 200

    # Password change bumps token_version and invalidates t2 immediately
    chg = await client.put(
        "/api/v1/auth/me/password",
        headers=auth_headers(t2["access_token"]),
        json={"old_password": "SuperPassword123!", "new_password": "NewSuperPassword456!"},
    )
    assert chg.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=auth_headers(t2["access_token"]))).status_code == 401

    # Can log in with new password
    t3 = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="NewSuperPassword456!"
    )
    assert t3["profile"]["email"] == "superadmin@eaop.test"


async def test_anti_enumeration_and_login_rate_limit(client):
    r_bad_tenant = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": "no_such_tenant", "identifier": "a@b.com", "password": "WrongPassword1!"},
    )
    r_bad_user = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": "platform", "identifier": "nobody@eaop.test", "password": "WrongPassword1!"},
    )
    r_bad_pwd = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": "platform", "identifier": "superadmin@eaop.test", "password": "WrongPassword1!"},
    )
    assert r_bad_tenant.status_code == r_bad_user.status_code == r_bad_pwd.status_code == 401
    # Identical external error message prevents user/tenant enumeration
    assert r_bad_tenant.json()["message"] == r_bad_user.json()["message"] == r_bad_pwd.json()["message"]

    # Exceed rate limit (5 failures -> 6th returns 429)
    for _ in range(4):
        await client.post(
            "/api/v1/auth/login",
            json={"tenant_code": "platform", "identifier": "superadmin@eaop.test", "password": "WrongPassword1!"},
        )
    r_limited = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": "platform", "identifier": "superadmin@eaop.test", "password": "WrongPassword1!"},
    )
    assert r_limited.status_code == 429


def test_production_runtime_security_fail_closed():
    insecure = Settings(
        APP_ENV="production",
        DEBUG=True,
        DATABASE_URL="sqlite+aiosqlite:///./bad.db",
        SYNC_DATABASE_URL="sqlite:///./bad.db",
        KEY_ENCRYPTION_KEY="",
        INTERNAL_SERVICE_KEYS="",
    )
    with pytest.raises(RuntimeError, match="Insecure EAOP-IAM runtime configuration"):
        validate_runtime_security(insecure)
