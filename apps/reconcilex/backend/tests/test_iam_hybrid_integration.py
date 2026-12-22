"""End-to-end dual-mode integration test: ReconcileX AUTH_MODE=hybrid accepting BOTH local HS256 & EAOP IAM RS256."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
from sqlalchemy import select

from app.core import iam_bridge
from app.core.config import Settings
from app.db.session import AsyncSessionLocal
from app.models.tenant import User
from eaop_iam_sdk import IAMVerifier


def _generate_test_rsa_key(kid: str):
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    pub_nums = priv.public_key().public_numbers()

    def _b64u(n: int) -> str:
        import base64

        b = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")

    jwk = {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": kid, "n": _b64u(pub_nums.n), "e": _b64u(pub_nums.e)}
    return pem, {"keys": [jwk]}


async def test_reconcilex_hybrid_mode_accepts_both_local_hs256_and_iam_rs256(client: httpx.AsyncClient, monkeypatch):
    # 1. Existing ReconcileX local HS256 bootstrap & API continues working untouched
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": "hybrid_sub_a",
            "tenant_name": "Hybrid Subsidiary A",
            "admin_email": "local_admin@sub-a.test",
            "admin_name": "Local Admin",
            "admin_password": "LocalPassword123!",
        },
    )
    assert boot.status_code == 200, boot.text
    local_token = boot.json()["data"]["access_token"]
    local_tenant_id = boot.json()["data"]["profile"]["tenant_id"]

    # 2. Enable AUTH_MODE=hybrid with mock EAOP IAM RS256 JWKS + internal effective-authz transport
    kid = "iam-k-test-01"
    priv_pem, jwks = _generate_test_rsa_key(kid)
    iam_user_id = uuid4()
    hq_user_id = uuid4()
    hq_tenant_id = uuid4()

    def _mock_iam_handler(request: httpx.Request) -> httpx.Response:
        uid = request.url.path.split("/")[-2]
        if uid == str(iam_user_id):
            return httpx.Response(
                200,
                json={
                    "code": "OK",
                    "data": {
                        "tenant_id": local_tenant_id,
                        "user_id": str(iam_user_id),
                        "app_code": "reconcilex",
                        "email": "iam_admin@sub-a.test",
                        "display_name": "IAM 同步管理员",
                        "token_version": 1,
                        "authz_version": 1,
                        "roles": ["TENANT_ADMIN"],
                        "permissions": [
                            "reconcilex:datasource:read",
                            "reconcilex:datasource:manage",
                            "reconcilex:audit_log:read",
                        ],
                        "pver": "abcd1234",
                    },
                },
            )
        # Group HQ supervisory read-only session
        return httpx.Response(
            200,
            json={
                "code": "OK",
                "data": {
                    "tenant_id": local_tenant_id,
                    "user_id": str(hq_user_id),
                    "app_code": "reconcilex",
                    "email": "hq_auditor@group.test",
                    "display_name": "集团审计官(监管只读)",
                    "token_version": 1,
                    "authz_version": 1,
                    "roles": ["GROUP_HQ_SUPERVISORY_VIEW"],
                    "permissions": [
                        "reconcilex:datasource:read",
                        "reconcilex:audit_log:read",
                    ],
                    "pver": "1234abcd",
                },
            },
        )

    verifier = IAMVerifier(
        iam_base_url="http://iam.test",
        issuer="https://iam.eaop.internal",
        app_code="reconcilex",
        internal_service_key="test-key",
        static_jwks=jwks,
        http_transport=httpx.MockTransport(_mock_iam_handler),
    )
    iam_bridge.set_iam_verifier_override(verifier)
    monkeypatch.setattr("app.api.deps.get_settings", lambda: Settings(AUTH_MODE="hybrid"))

    try:
        # 2a. Local HS256 token STILL works cleanly in hybrid mode
        r_local = await client.get(
            "/api/v1/data-sources", headers={"Authorization": f"Bearer {local_token}"}
        )
        assert r_local.status_code == 200

        # 2b. EAOP IAM RS256 token works seamlessly, JIT-projects shadow user, and creates a DataSource (FK intact!)
        now = datetime.now(timezone.utc)
        iam_jwt = jwt.encode(
            {
                "iss": "https://iam.eaop.internal",
                "sub": str(iam_user_id),
                "aud": ["reconcilex", "eaop_iam"],
                "tid": local_tenant_id,
                "tcode": "hybrid_sub_a",
                "ttype": "SUBSIDIARY",
                "sid": str(uuid4()),
                "jti": str(uuid4()),
                "ver": 1,
                "roles": ["TENANT_ADMIN"],
                "pver": "abcd1234",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
            },
            priv_pem,
            algorithm="RS256",
            headers={"kid": kid, "typ": "at+jwt"},
        )
        r_ds = await client.post(
            "/api/v1/data-sources",
            headers={"Authorization": f"Bearer {iam_jwt}"},
            json={
                "code": "IAM_OMS_01",
                "name": "IAM 令牌创建的订单源",
                "system_type": "ORDER",
                "ingest_mode": "API",
                "timezone_name": "Asia/Shanghai",
                "currency": "CNY",
            },
        )
        assert r_ds.status_code == 200, r_ds.text

        # Verify shadow user was projected with iam_user_id mapped and NO local password
        async with AsyncSessionLocal() as sess:
            shadow = await sess.scalar(select(User).where(User.iam_user_id == iam_user_id))
            assert shadow is not None
            assert shadow.email == "iam_admin@sub-a.test"
            assert shadow.password_hash == "!IAM_MANAGED_NO_LOCAL_PASSWORD!"

        # 2c. Group HQ supervisory RS256 token can READ DataSources, but CANNOT create/mutate (403!)
        hq_jwt = jwt.encode(
            {
                "iss": "https://iam.eaop.internal",
                "sub": str(hq_user_id),
                "aud": ["reconcilex", "eaop_iam"],
                "tid": local_tenant_id,
                "tcode": "hybrid_sub_a",
                "ttype": "SUBSIDIARY",
                "hq_tid": str(hq_tenant_id),
                "sid": str(uuid4()),
                "jti": str(uuid4()),
                "ver": 1,
                "roles": ["GROUP_HQ_SUPERVISORY_VIEW"],
                "pver": "1234abcd",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
            },
            priv_pem,
            algorithm="RS256",
            headers={"kid": kid, "typ": "at+jwt"},
        )
        assert (
            await client.get("/api/v1/data-sources", headers={"Authorization": f"Bearer {hq_jwt}"})
        ).status_code == 200
        assert (
            await client.post(
                "/api/v1/data-sources",
                headers={"Authorization": f"Bearer {hq_jwt}"},
                json={
                    "code": "HQ_SHOULD_FAIL",
                    "name": "不应允许总部只读监管写入",
                    "system_type": "ORDER",
                    "ingest_mode": "FILE",
                },
            )
        ).status_code == 403
    finally:
        iam_bridge.set_iam_verifier_override(None)


def test_alembic_0005_iam_identity_mapping_roundtrip(monkeypatch):
    """Verify additive migration 0005 upgrades, downgrades, and re-upgrades cleanly without altering existing tables."""
    from pathlib import Path
    import tempfile

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect, text

    with tempfile.TemporaryDirectory(prefix="rx_mig0005_") as tmpdir:
        db_path = (Path(tmpdir) / "mig0005.db").as_posix()
        sync_url = f"sqlite:///{db_path}"
        monkeypatch.setenv("MIGRATION_DATABASE_URL", sync_url)

        backend_dir = Path(__file__).resolve().parents[1]
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        command.upgrade(cfg, "head")
        eng = create_engine(sync_url, future=True)
        try:
            insp = inspect(eng)
            assert "iam_tenant_id" in {c["name"] for c in insp.get_columns("tenants")}
            assert "iam_user_id" in {c["name"] for c in insp.get_columns("users")}
            with eng.connect() as conn:
                assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0005_add_iam_identity_mapping"
        finally:
            eng.dispose()

        command.downgrade(cfg, "0004_v121_ops_idx_archive")
        eng2 = create_engine(sync_url, future=True)
        try:
            insp2 = inspect(eng2)
            assert "iam_tenant_id" not in {c["name"] for c in insp2.get_columns("tenants")}
            assert "iam_user_id" not in {c["name"] for c in insp2.get_columns("users")}
        finally:
            eng2.dispose()

        command.upgrade(cfg, "head")
        eng3 = create_engine(sync_url, future=True)
        try:
            with eng3.connect() as conn:
                assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0005_add_iam_identity_mapping"
        finally:
            eng3.dispose()
