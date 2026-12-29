"""EAOP QSR-W3 comprehensive regression suite: RX-01..RX-07, RX2-01..RX2-06, and W3-03 Celery tenant isolation."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import jwt
import paramiko
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import ValidationError
from sqlalchemy import select, update

from app.ai.guardrails import run_policy_guardrail_check
from app.ai.llm_gateway import LlmDiagnosisOutput, OpenAICompatibleProvider
from app.ai.pii import assert_no_sensitive_egress, mask_pii_dict
from app.core import iam_bridge
from app.core.config import Settings, get_settings, validate_runtime_security
from app.core.exceptions import ReconcileXError
from app.core.platform_bridge import USING_SHARED_PLATFORM_CORE
from app.core.security import (
    account_login_rate_limiter,
    acquire_distributed_lock,
    acquire_distributed_lock_lease,
    check_redis_health,
    clear_revoked_tokens,
    is_token_revoked,
    login_rate_limiter,
    verify_password,
)
from app.core.tenant import get_tenant_context, tenant_sync_session
from app.db.session import AsyncSessionLocal, SyncSessionLocal
from app.engines.connectors.security import (
    sanitize_sftp_filename,
    sanitize_sftp_remote_dir,
    validate_connector_http_url,
    validate_sftp_host,
)
from app.engines.connectors.transports import (
    HttpApiTransport,
    ParamikoSftpTransport,
    _format_sha256_fingerprint,
)
from app.engines.standardizer.pipeline import _load_dataframe, standardize_file
from app.models.batch_ops import (
    AiClusterRun,
    BatchApprovalRecord,
    BatchResolution,
    BatchResolutionItem,
    ExceptionCluster,
    ExceptionClusterMember,
)
from app.models.carryover import CrossPeriodCarryover
from app.models.exception import ReconciliationException
from app.models.governance import AuditLog, ReverificationRun, TaskCheckpoint
from app.models.ingestion import DataSource, ImportBatch, StandardizedTransaction
from app.models.reconciliation import ReconciliationJob, ReconciliationRule
from app.models.tenant import Tenant, User
from app.services.batch_ops_service import reverify_batch_resolution_sync, run_cluster_ai_sync
from app.services.task_heartbeat import TaskLeaseHeartbeat, TaskOwnershipLostError
from app.tasks import ai_tasks, recovery_tasks
from eaop_iam_sdk import IAMVerifier

REPO_RECONCILEX_ROOT = Path(__file__).resolve().parents[2]


def _make_rsa_keypair(kid: str = "w3-kid-1") -> tuple[str, dict]:
    import base64

    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    pub = priv.public_key().public_numbers()

    def _b64u(n: int) -> str:
        raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return pem, {"keys": [{"kty": "RSA", "use": "sig", "alg": "RS256", "kid": kid, "n": _b64u(pub.n), "e": _b64u(pub.e)}]}


def _sign_iam_jwt(
    priv_pem: str,
    *,
    kid: str,
    user_id: str,
    tenant_id: str,
    email: str,
    tenant_code: str = "w3-tenant",
    jti: str | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "iss": "https://iam.eaop.internal",
        "sub": user_id,
        "sid": str(uuid4()),
        "aud": ["reconcilex", "eaop_iam"],
        "jti": jti or str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
        "tid": tenant_id,
        "tcode": tenant_code,
        "ttype": "SUBSIDIARY",
        "ver": 1,
        "roles": ["FINANCE_APPROVER"],
        "pver": "w3pver1",
    }
    return jwt.encode(payload, priv_pem, algorithm="RS256", headers={"kid": kid, "typ": "at+jwt"})


def _make_verifier(jwks: dict, handler) -> IAMVerifier:
    return IAMVerifier(
        iam_base_url="http://iam.test",
        issuer="https://iam.eaop.internal",
        app_code="reconcilex",
        internal_service_key="w3-internal-key",
        static_jwks=jwks,
        http_transport=httpx.MockTransport(handler),
    )


# ---------------------------------------------------------------------------
# RX-01 & RX-04: AUTH_MODE fail-closed, IAM identity hijack/resurrection,
# logout JTI revocation, shadow user /auth/me permissions, sentinel password
# ---------------------------------------------------------------------------


def test_rx01_auth_mode_invalid_fails_closed_at_startup():
    with pytest.raises(ValidationError):
        Settings(AUTH_MODE="bogus_mode")

    s = Settings(APP_ENV="development", AUTH_MODE="local")
    object.__setattr__(s, "AUTH_MODE", "bogus_runtime")
    with pytest.raises(RuntimeError, match="AUTH_MODE"):
        validate_runtime_security(s)

    # Non-dev hybrid/iam must require EAOP_IAM_BASE_URL
    prod_missing_iam = Settings(
        APP_ENV="testing",
        DEBUG=False,
        AUTH_MODE="hybrid",
        EAOP_IAM_BASE_URL="",
        SECRET_KEY="x" * 40,
        DATABASE_URL="postgresql+asyncpg://u:p@localhost/db",
        SYNC_DATABASE_URL="postgresql+psycopg://u:p@localhost/db",
        CELERY_TASK_ALWAYS_EAGER=False,
        CORS_ALLOW_ORIGINS="https://rx.eaop.internal",
        ALLOW_DEV_TENANT_BOOTSTRAP=False,
    )
    with pytest.raises(RuntimeError, match="EAOP_IAM_BASE_URL"):
        validate_runtime_security(prod_missing_iam)


async def test_rx01_rx04_iam_hijack_resurrection_revocation_me_and_iam_only(client: httpx.AsyncClient, monkeypatch):
    clear_revoked_tokens()
    login_rate_limiter.clear_all()
    code_suffix = uuid4().hex[:6]
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": f"w3_sec_{code_suffix}",
            "tenant_name": "W3 Security Tenant",
            "admin_email": f"admin_{code_suffix}@w3.test",
            "admin_name": "W3 Admin",
            "admin_password": "W3Password123!",
        },
    )
    assert boot.status_code == 200, boot.text
    tenant_id = boot.json()["data"]["profile"]["tenant_id"]

    kid = "w3-k1"
    priv_pem, jwks = _make_rsa_keypair(kid)
    iam_uid_1 = str(uuid4())
    iam_uid_2 = str(uuid4())
    disabled_uid = str(uuid4())
    shared_email = f"shared_{code_suffix}@w3.test"
    disabled_email = f"disabled_{code_suffix}@w3.test"

    def _iam_handler(request: httpx.Request) -> httpx.Response:
        uid = request.url.path.split("/")[-2]
        email = shared_email if uid in (iam_uid_1, iam_uid_2) else disabled_email
        return httpx.Response(
            200,
            json={
                "code": "OK",
                "data": {
                    "tenant_id": tenant_id,
                    "user_id": uid,
                    "app_code": "reconcilex",
                    "email": email,
                    "display_name": "W3 IAM Shadow",
                    "token_version": 1,
                    "authz_version": 1,
                    "roles": ["FINANCE_APPROVER"],
                    "permissions": [
                        "reconcilex:datasource:read",
                        "reconcilex:approval:approve_l1",
                        "reconcilex:audit_log:read",
                    ],
                    "pver": "w3pver1",
                },
            },
        )

    settings = get_settings()
    orig_mode = settings.AUTH_MODE
    iam_bridge.set_iam_verifier_override(_make_verifier(jwks, _iam_handler))
    try:
        # 1. local mode MUST reject IAM RS256 token
        tcode = f"w3_sec_{code_suffix}"
        monkeypatch.setattr(settings, "AUTH_MODE", "local")
        tok_1 = _sign_iam_jwt(priv_pem, kid=kid, user_id=iam_uid_1, tenant_id=tenant_id, email=shared_email, tenant_code=tcode)
        r_local = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_1}"})
        assert r_local.status_code == 401

        # 2. Invalid runtime AUTH_MODE MUST fail closed (401 on /me, 403/401 on /login)
        monkeypatch.setattr(settings, "AUTH_MODE", "unknown_mode")
        r_bad_mode = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_1}"})
        assert r_bad_mode.status_code == 401

        # 3. hybrid mode: first IAM user JIT-provisions shadow user & GET /auth/me returns live mapped roles/permissions (RX-04)
        monkeypatch.setattr(settings, "AUTH_MODE", "hybrid")
        me_1 = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_1}"})
        assert me_1.status_code == 200, me_1.text
        profile = me_1.json()["data"]
        assert "FINANCE_APPROVER" in profile["roles"]
        assert "approval:approve_l1" in profile["permissions"]
        assert "datasource:read" in profile["permissions"]

        # 4. RX-04: Local login against IAM shadow user (!IAM_MANAGED_NO_LOCAL_PASSWORD!) returns 401, NEVER 500
        assert verify_password("any-password", "!IAM_MANAGED_NO_LOCAL_PASSWORD!") is False
        r_shadow_login = await client.post(
            "/api/v1/auth/login",
            json={
                "tenant_code": f"w3_sec_{code_suffix}",
                "email": shared_email,
                "password": "W3Password123!",
            },
        )
        assert r_shadow_login.status_code == 401

        # 5. RX-01: DIFFERENT iam_user_id presenting the SAME email MUST be rejected 401 (no hijack/overwrite)
        tok_hijack = _sign_iam_jwt(priv_pem, kid=kid, user_id=iam_uid_2, tenant_id=tenant_id, email=shared_email, tenant_code=tcode)
        r_hijack = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_hijack}"})
        assert r_hijack.status_code == 401
        async with AsyncSessionLocal() as s:
            u = (await s.execute(select(User).where(User.email == shared_email))).scalar_one()
            assert str(u.iam_user_id) == iam_uid_1

        # 6. RX-01: Disabled user MUST NEVER be auto-reactivated by IAM JIT provisioning
        tok_dis = _sign_iam_jwt(priv_pem, kid=kid, user_id=disabled_uid, tenant_id=tenant_id, email=disabled_email, tenant_code=tcode)
        r_dis_init = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_dis}"})
        assert r_dis_init.status_code == 200
        async with AsyncSessionLocal() as s:
            await s.execute(update(User).where(User.email == disabled_email).values(is_active=False))
            await s.commit()
        r_dis_again = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_dis}"})
        assert r_dis_again.status_code == 401
        async with AsyncSessionLocal() as s:
            u_dis = (await s.execute(select(User).where(User.email == disabled_email))).scalar_one()
            assert u_dis.is_active is False

        # 7. RX-01: Logout MUST immediately revoke IAM RS256 token JTI on subsequent requests
        jti_rev = str(uuid4())
        tok_rev = _sign_iam_jwt(priv_pem, kid=kid, user_id=iam_uid_1, tenant_id=tenant_id, email=shared_email, tenant_code=tcode, jti=jti_rev)
        assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_rev}"})).status_code == 200
        r_logout = await client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {tok_rev}"})
        assert r_logout.status_code == 200
        assert is_token_revoked(jti_rev) is True
        r_after_logout = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_rev}"})
        assert r_after_logout.status_code == 401

        # 8. RX-04: AUTH_MODE=iam MUST block local password login with 403 LOCAL_LOGIN_DISABLED_403
        monkeypatch.setattr(settings, "AUTH_MODE", "iam")
        r_iam_only = await client.post(
            "/api/v1/auth/login",
            json={
                "tenant_code": f"w3_sec_{code_suffix}",
                "email": f"admin_{code_suffix}@w3.test",
                "password": "W3Password123!",
            },
        )
        assert r_iam_only.status_code == 403
        assert r_iam_only.json()["code"] == "LOCAL_LOGIN_DISABLED_403"
    finally:
        monkeypatch.setattr(settings, "AUTH_MODE", orig_mode)
        iam_bridge.set_iam_verifier_override(None)
        clear_revoked_tokens()
        login_rate_limiter.clear_all()


async def test_rx01_iam_jit_concurrent_upsert_idempotent(client: httpx.AsyncClient, monkeypatch):
    kid = "w3-race-k1"
    priv_pem, jwks = _make_rsa_keypair(kid)
    tid = str(uuid4())
    uid = str(uuid4())
    email = f"race_{uuid4().hex[:8]}@w3.test"

    def _race_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "code": "OK",
                "data": {
                    "tenant_id": tid,
                    "user_id": uid,
                    "app_code": "reconcilex",
                    "email": email,
                    "display_name": "Race User",
                    "token_version": 1,
                    "authz_version": 1,
                    "roles": ["RECON_OPERATOR"],
                    "permissions": ["reconcilex:datasource:read"],
                    "pver": "p1",
                },
            },
        )

    settings = get_settings()
    orig_mode = settings.AUTH_MODE
    iam_bridge.set_iam_verifier_override(_make_verifier(jwks, _race_handler))
    try:
        monkeypatch.setattr(settings, "AUTH_MODE", "hybrid")
        tok = _sign_iam_jwt(priv_pem, kid=kid, user_id=uid, tenant_id=tid, email=email)
        r1, r2 = await asyncio.gather(
            client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}),
            client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}),
        )
        assert r1.status_code == 200, r1.text
        assert r2.status_code == 200, r2.text
        assert r1.json()["data"]["user_id"] == r2.json()["data"]["user_id"]
    finally:
        monkeypatch.setattr(settings, "AUTH_MODE", orig_mode)
        iam_bridge.set_iam_verifier_override(None)


# ---------------------------------------------------------------------------
# RX-02: Shared platform_core SSRF & SFTP pre-auth host key pinning
# ---------------------------------------------------------------------------


def test_rx02_shared_platform_core_ssrf_and_sftp_validation(monkeypatch):
    assert USING_SHARED_PLATFORM_CORE is True

    # HTTP SSRF blocked cases
    for bad_url in (
        "http://127.0.0.1:8080/api",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://[::ffff:127.0.0.1]/admin",
        "http://[::ffff:169.254.169.254]/latest",
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_INFO",
    ):
        with pytest.raises(ReconcileXError) as exc:
            validate_connector_http_url(bad_url)
        assert exc.value.status_code == 422

    # SFTP SSRF blocked cases (literal + DNS resolving to RFC1918/loopback)
    for bad_host in ("127.0.0.1", "169.254.169.254", "192.168.1.5", "localhost", "::1", "::ffff:10.0.0.1"):
        with pytest.raises(ReconcileXError) as exc:
            validate_sftp_host(bad_host)
        assert exc.value.status_code == 422

    # DNS rebinding / private IP resolution blocked via shared eaop_platform_core.ssrf
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda host, port, *a, **kw: [(2, 1, 6, "", ("10.20.30.40", 22))],
    )
    with pytest.raises(ReconcileXError) as exc:
        validate_sftp_host("sftp.evil-rebind.example.com")
    assert exc.value.status_code == 422

    # Path traversal & NUL injection blocked
    with pytest.raises(ReconcileXError):
        sanitize_sftp_remote_dir("/export/../../etc")
    with pytest.raises(ReconcileXError):
        sanitize_sftp_filename("bad\x00name.csv")


def test_rx02_sftp_host_key_verified_before_credentials_and_required_in_prod(monkeypatch):
    fake_host_key = paramiko.RSAKey.generate(2048)
    expected_fp = _format_sha256_fingerprint(fake_host_key)
    wrong_fp = "SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"

    # Allow test host resolution to public TEST-NET-3 IP
    monkeypatch.setattr(
        "app.engines.connectors.transports.validate_sftp_host_with_ips",
        lambda host, port=22: (host, ["203.0.113.10"]),
    )

    call_order: list[str] = []

    class _FakeTransport:
        def __init__(self, sock):
            self.sock = sock
            self.banner_timeout = 0
            self.auth_timeout = 0

        def start_client(self, timeout=15):
            call_order.append("start_client")

        def get_remote_server_key(self):
            call_order.append("get_remote_server_key")
            return fake_host_key

        def auth_password(self, username, password):
            call_order.append("auth_password")

        def auth_publickey(self, username, pkey):
            call_order.append("auth_publickey")

        def is_authenticated(self):
            return True

        def close(self):
            call_order.append("close")

    fake_sock = MagicMock()
    monkeypatch.setattr("socket.create_connection", lambda addr, timeout=15: fake_sock)
    monkeypatch.setattr("paramiko.Transport", _FakeTransport)
    monkeypatch.setattr("paramiko.SFTPClient.from_transport", lambda t: MagicMock())

    client = ParamikoSftpTransport()

    # 1. Host key mismatch MUST abort BEFORE auth_password is ever invoked!
    call_order.clear()
    with pytest.raises(ReconcileXError) as exc_mismatch:
        client._connect(
            {"host": "sftp.partner.example", "port": 22, "host_key_fingerprint_sha256": wrong_fp},
            {"username": "partner_user", "password": "secret-never-sent"},
        )
    assert exc_mismatch.value.status_code == 403
    assert exc_mismatch.value.code == "SFTP_HOST_KEY_MISMATCH_403"
    assert "auth_password" not in call_order
    assert "auth_publickey" not in call_order
    assert call_order[:2] == ["start_client", "get_remote_server_key"]

    # 2. Matching host key verifies BEFORE auth_password
    call_order.clear()
    t, sftp = client._connect(
        {"host": "sftp.partner.example", "port": 22, "host_key_fingerprint_sha256": expected_fp},
        {"username": "partner_user", "password": "valid-password"},
    )
    assert call_order[:3] == ["start_client", "get_remote_server_key", "auth_password"]

    # 3. Outside development, missing host_key_fingerprint_sha256 MUST fail closed 422 BEFORE auth
    settings = get_settings()
    monkeypatch.setattr(settings, "APP_ENV", "production")
    call_order.clear()
    with pytest.raises(ReconcileXError) as exc_nopin:
        client._connect(
            {"host": "sftp.partner.example", "port": 22},
            {"username": "partner_user", "password": "secret-never-sent"},
        )
    assert exc_nopin.value.status_code == 422
    assert exc_nopin.value.code == "SFTP_HOST_KEY_REQUIRED_422"
    assert "auth_password" not in call_order


# ---------------------------------------------------------------------------
# RX-03: Nginx / Compose proxy trust & IP-independent account lockout
# ---------------------------------------------------------------------------


async def test_rx03_proxy_hardening_and_ip_independent_account_lockout(client: httpx.AsyncClient):
    nginx_conf = (REPO_RECONCILEX_ROOT / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    assert "$remote_addr" in nginx_conf
    assert "$proxy_add_x_forwarded_for" not in nginx_conf

    compose_yaml = (REPO_RECONCILEX_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "--forwarded-allow-ips '*'" not in compose_yaml
    assert '--forwarded-allow-ips "*"' not in compose_yaml
    assert "TRUSTED_PROXY_IPS" in compose_yaml

    # 1. Spoofing rotating X-Forwarded-For headers CANNOT bypass per-IP rate limiting (locked after 5 attempts)
    login_rate_limiter.clear_all()
    lock_suffix = uuid4().hex[:6]
    lock_tcode = f"w3_lock_{lock_suffix}"
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": lock_tcode,
            "tenant_name": "Lockout Tenant",
            "admin_email": f"lockout_{lock_suffix}@w3.test",
            "admin_name": "Lockout Admin",
            "admin_password": "ValidPassword123!",
        },
    )
    assert boot.status_code == 200, boot.text
    target_email = f"lockout_{lock_suffix}@w3.test"
    try:
        for i in range(login_rate_limiter.max_attempts):
            r = await client.post(
                "/api/v1/auth/login",
                json={"tenant_code": lock_tcode, "email": target_email, "password": "WrongPassword123!"},
                headers={"X-Forwarded-For": f"198.51.100.{i + 1}"},
            )
            assert r.status_code == 401
        r_xff_blocked = await client.post(
            "/api/v1/auth/login",
            json={"tenant_code": lock_tcode, "email": target_email, "password": "WrongPassword123!"},
            headers={"X-Forwarded-For": "203.0.113.250"},
        )
        assert r_xff_blocked.status_code == 429

        # 2. Even across 15 DISTINCT real source IPs, IP-independent account_login_rate_limiter locks out the account
        from app.core.exceptions import UnauthorizedError
        from app.schemas.auth import LoginRequest
        from app.services import auth_service

        login_rate_limiter.clear_all()
        req = LoginRequest(tenant_code=lock_tcode, email=target_email, password="WrongPassword123!")
        async with AsyncSessionLocal() as s:
            for i in range(account_login_rate_limiter.max_attempts):
                with pytest.raises(UnauthorizedError):
                    await auth_service.authenticate_user(s, req, client_ip=f"198.51.100.{i + 1}")
            with pytest.raises(ReconcileXError) as exc_429:
                await auth_service.authenticate_user(s, req, client_ip="203.0.113.250")
            assert exc_429.value.status_code == 429
            assert exc_429.value.code == "RATE_LIMIT_429"
    finally:
        login_rate_limiter.clear_all()


# ---------------------------------------------------------------------------
# RX-05: JSON import exact Decimal preservation
# ---------------------------------------------------------------------------


def test_rx05_json_import_preserves_exact_decimal_precision():
    # IEEE-754 float64 CANNOT accurately represent 12345678901234.5678 (rounds to .568359...)
    raw_json = (
        b'[{"order_no":"ORD-DEC-1","gross_amount":12345678901234.5678,'
        b'"fee_amount":0.1000,"net_amount":12345678901234.4678,'
        b'"status":"PAID","biz_time":"2026-12-20 10:00:00"}]'
    )
    df = _load_dataframe(raw_json, file_format="JSON")
    assert df.iloc[0]["gross_amount"] == "12345678901234.5678"
    assert df.iloc[0]["net_amount"] == "12345678901234.4678"

    res = standardize_file(
        raw_json,
        data_source_id=uuid4(),
        system_type="ORDER",
        source_timezone="Asia/Shanghai",
        default_currency="CNY",
        file_format="JSON",
        header_row_index=0,
        column_mappings={
            "business_key": "order_no",
            "gross_amount": "gross_amount",
            "fee_amount": "fee_amount",
            "net_amount": "net_amount",
            "raw_status": "status",
            "biz_time": "biz_time",
        },
        status_mappings={"PAID": "SUCCESS"},
        sign_rules={"default_trans_type": "SALE"},
        existing_dedup_hashes=set(),
        existing_active_keys=set(),
    )
    assert res.valid_rows == 1
    assert res.error_rows == 0
    assert res.rows[0].gross_amount == Decimal("12345678901234.5678")
    assert res.rows[0].fee_amount == Decimal("0.1000")
    assert res.rows[0].net_amount == Decimal("12345678901234.4678")


# ---------------------------------------------------------------------------
# RX-06: HTTP API connector streaming size cap + follow_redirects=False
# ---------------------------------------------------------------------------


def test_rx06_http_connector_streaming_limit_and_no_redirects(monkeypatch):
    monkeypatch.setattr(
        "app.engines.connectors.transports.validate_connector_http_url_with_ips",
        lambda url: (url, ["203.0.113.20"]),
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 1024)

    captured_client_kwargs: dict = {}

    class _StreamResp:
        status_code = 200
        headers: dict[str, str] = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self, chunk_size=65536):
            yield b"a" * 600
            yield b"b" * 600  # Exceeds 1024 byte limit!

    class _FakeHttpxClient:
        def __init__(self, **kwargs):
            captured_client_kwargs.update(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, method, url, **kwargs):
            return _StreamResp()

    monkeypatch.setattr("httpx.Client", _FakeHttpxClient)

    transport = HttpApiTransport()
    with pytest.raises(ReconcileXError) as exc:
        transport.fetch_page(
            {"endpoint_url": "https://api.partner.example/orders", "http_method": "GET"},
            {},
            cursor=None,
            biz_date_start="2026-12-01",
            biz_date_end="2026-12-02",
        )
    assert exc.value.status_code == 413
    assert exc.value.code == "FILE_TOO_LARGE_413"
    assert captured_client_kwargs.get("follow_redirects") is False
    assert captured_client_kwargs.get("trust_env") is False


# ---------------------------------------------------------------------------
# RX-07: Configurable CORS (no wildcard outside dev) + Redis health close()
# ---------------------------------------------------------------------------


def test_rx07_cors_wildcard_rejected_and_redis_health_closes_socket(monkeypatch):
    prod_wildcard = Settings(
        APP_ENV="testing",
        DEBUG=False,
        AUTH_MODE="local",
        SECRET_KEY="x" * 40,
        DATABASE_URL="postgresql+asyncpg://u:p@localhost/db",
        SYNC_DATABASE_URL="postgresql+psycopg://u:p@localhost/db",
        CELERY_TASK_ALWAYS_EAGER=False,
        CORS_ALLOW_ORIGINS="https://a.example,*",
        ALLOW_DEV_TENANT_BOOTSTRAP=False,
    )
    with pytest.raises(RuntimeError, match="CORS_ALLOW_ORIGINS"):
        validate_runtime_security(prod_wildcard)

    # check_redis_health closes socket on BOTH success and exception
    closed_flags: list[bool] = []

    class _FakeRedis:
        def __init__(self, fail: bool):
            self._fail = fail

        def ping(self):
            if self._fail:
                raise RuntimeError("boom")
            return True

        def close(self):
            closed_flags.append(True)

    monkeypatch.setattr("app.core.security.redis_lib.Redis.from_url", lambda *a, **kw: _FakeRedis(False))
    assert check_redis_health() is True
    monkeypatch.setattr("app.core.security.redis_lib.Redis.from_url", lambda *a, **kw: _FakeRedis(True))
    assert check_redis_health() is False
    assert closed_flags == [True, True]


# ---------------------------------------------------------------------------
# RX2-01: Watchdog active long-running protection, dead recovery, exhaustion,
# and stale-worker ownership fencing
# ---------------------------------------------------------------------------


def test_rx201_watchdog_lease_protection_recovery_exhaustion_and_fencing(monkeypatch):
    tid = uuid4()
    uid = uuid4()
    ds_l = uuid4()
    ds_r = uuid4()
    rs_id = uuid4()
    job_alive_id = uuid4()
    job_dead_id = uuid4()
    job_exhausted_id = uuid4()
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=600)

    with SyncSessionLocal() as s:
        s.add(Tenant(id=tid, tenant_code=f"w3_wd_{uuid4().hex[:6]}", name="Watchdog Tenant", status="ACTIVE"))
        s.add(User(id=uid, tenant_id=tid, email=f"wd_{uuid4().hex[:6]}@w3.test", full_name="WD", password_hash="x"))
        s.add(DataSource(id=ds_l, tenant_id=tid, code=f"WDL_{uuid4().hex[:5]}", name="WD L", system_type="ORDER"))
        s.add(DataSource(id=ds_r, tenant_id=tid, code=f"WDR_{uuid4().hex[:5]}", name="WD R", system_type="PAYMENT"))
        s.add(
            ReconciliationRule(
                id=rs_id,
                tenant_id=tid,
                name="WD Rules",
                recon_scope="ORDER_PAYMENT",
                left_source_id=ds_l,
                right_source_id=ds_r,
                match_key_config={"left_key": "business_key", "right_key": "business_key"},
                status_compatibility_matrix={"SUCCESS": ["SUCCESS"]},
                version=1,
                is_active=True,
            )
        )
        for jid in (job_alive_id, job_dead_id, job_exhausted_id):
            s.add(
                ReconciliationJob(
                    id=jid,
                    tenant_id=tid,
                    rule_id=rs_id,
                    rule_snapshot={"name": "WD Rules"},
                    input_batch_ids={},
                    biz_date_start=date(2026, 12, 1),
                    biz_date_end=date(2026, 12, 1),
                    idempotency_key=f"wd_{jid}",
                    status="RUNNING",
                    current_stage="DUCKDB_MATCHING",
                    created_by=uid,
                )
            )
        s.commit()

    alive_lock_key = f"recon:{tid}:{job_alive_id}"
    dispatched: list[tuple[str, str]] = []
    monkeypatch.setattr(
        recovery_tasks.execute_reconciliation_job_task,
        "delay",
        lambda t_s, j_s: dispatched.append((t_s, j_s)),
    )

    with acquire_distributed_lock_lease(alive_lock_key, ttl_seconds=60) as active_lease:
        assert active_lease.acquired is True
        with SyncSessionLocal() as s:
            s.add(
                TaskCheckpoint(
                    tenant_id=tid,
                    task_type="RECONCILE",
                    business_id=job_alive_id,
                    celery_task_id=f"celery-alive-{job_alive_id}",
                    stage="DUCKDB_MATCHING",
                    stage_status="RUNNING",
                    last_heartbeat_at=stale_time,
                    retry_count=0,
                    checkpoint_payload={"lock_key": alive_lock_key, "owner_token": active_lease.token},
                )
            )
            s.add(
                TaskCheckpoint(
                    tenant_id=tid,
                    task_type="RECONCILE",
                    business_id=job_dead_id,
                    celery_task_id=f"celery-dead-{job_dead_id}",
                    stage="DUCKDB_MATCHING",
                    stage_status="RUNNING",
                    last_heartbeat_at=stale_time,
                    retry_count=0,
                    checkpoint_payload={"lock_key": f"recon:{tid}:{job_dead_id}", "owner_token": "dead-worker-tok"},
                )
            )
            s.add(
                TaskCheckpoint(
                    tenant_id=tid,
                    task_type="RECONCILE",
                    business_id=job_exhausted_id,
                    celery_task_id=f"celery-exh-{job_exhausted_id}",
                    stage="DUCKDB_MATCHING",
                    stage_status="RUNNING",
                    last_heartbeat_at=stale_time,
                    retry_count=3,
                    checkpoint_payload={"lock_key": f"recon:{tid}:{job_exhausted_id}", "owner_token": "dead-2"},
                )
            )
            s.commit()

        res = recovery_tasks.recover_stalled_tasks(stale_seconds=120, max_retries=3)
        assert res["active_long_running_skipped"] >= 1
        assert res["recovered_tasks"] >= 1
        assert res["exhausted_tasks"] >= 1
        assert (str(tid), str(job_dead_id)) in dispatched
        assert (str(tid), str(job_alive_id)) not in dispatched
        assert (str(tid), str(job_exhausted_id)) not in dispatched

        # Verify DB states
        with SyncSessionLocal() as s:
            j_alive = s.get(ReconciliationJob, job_alive_id)
            j_dead = s.get(ReconciliationJob, job_dead_id)
            j_exh = s.get(ReconciliationJob, job_exhausted_id)
            assert j_alive.status == "RUNNING"
            assert j_dead.status == "FAILED" and j_dead.current_stage == "RECOVERY_QUEUED"
            assert j_exh.status == "FAILED" and j_exh.current_stage == "RECOVERY_EXHAUSTED"

            cp_exh = s.execute(
                select(TaskCheckpoint).where(TaskCheckpoint.business_id == job_exhausted_id)
            ).scalar_one()
            assert cp_exh.stage_status == "EXHAUSTED"
            assert cp_exh.checkpoint_payload["timeout_category"] == "CRASHED_LOCK_LOST_EXHAUSTED"

            aud = s.execute(
                select(AuditLog).where(
                    AuditLog.resource_id == job_exhausted_id,
                    AuditLog.action == "TASK_RECOVERY_EXHAUSTED",
                )
            ).scalar_one_or_none()
            assert aud is not None

        # Verify TaskLeaseHeartbeat fencing: once lease is marked lost, verify_ownership_or_raise MUST abort!
        with SyncSessionLocal() as s:
            cp_alive = s.execute(
                select(TaskCheckpoint).where(TaskCheckpoint.business_id == job_alive_id)
            ).scalar_one()
            hb = TaskLeaseHeartbeat(
                tenant_id=tid,
                checkpoint_id=cp_alive.id,
                task_id=cp_alive.celery_task_id,
                lock_lease=active_lease,
            )
            hb.verify_ownership_or_raise(s)  # passes while owned
            active_lease.acquired = False  # simulate lease expiry / takeover
            with pytest.raises(TaskOwnershipLostError):
                hb.verify_ownership_or_raise(s)


# ---------------------------------------------------------------------------
# RX2-02 & RX2-06: Batch reverify & cluster AI redelivery idempotency + frontend key helper
# ---------------------------------------------------------------------------


def test_rx202_rx206_reverify_and_cluster_ai_redelivery_idempotency(monkeypatch):
    tid = uuid4()
    uid = uuid4()
    approver_id = uuid4()
    ds_l = uuid4()
    ds_r = uuid4()
    rs_id = uuid4()
    batch_imp_id = uuid4()
    tx_id = uuid4()
    job_id = uuid4()
    exc_id = uuid4()
    batch_id = uuid4()
    cluster_id = uuid4()
    now_ts = datetime.now(timezone.utc)

    with SyncSessionLocal() as s:
        s.add(Tenant(id=tid, tenant_code=f"w3_id_{uuid4().hex[:6]}", name="Idem Tenant", status="ACTIVE"))
        s.add(User(id=uid, tenant_id=tid, email=f"id_{uuid4().hex[:6]}@w3.test", full_name="ID", password_hash="x"))
        s.add(User(id=approver_id, tenant_id=tid, email=f"apr_{uuid4().hex[:6]}@w3.test", full_name="APR", password_hash="x"))
        s.add(DataSource(id=ds_l, tenant_id=tid, code=f"IDL_{uuid4().hex[:5]}", name="ID L", system_type="ORDER"))
        s.add(DataSource(id=ds_r, tenant_id=tid, code=f"IDR_{uuid4().hex[:5]}", name="ID R", system_type="PAYMENT"))
        s.add(
            ImportBatch(
                id=batch_imp_id,
                tenant_id=tid,
                data_source_id=ds_l,
                mapping_snapshot={"file_format": "CSV"},
                business_date_start=date(2026, 12, 1),
                business_date_end=date(2026, 12, 1),
                file_name="idem.csv",
                file_storage_path="/tmp/idem.csv",
                file_sha256="b" * 64,
                idempotency_key=f"imp_{batch_imp_id}",
                status="COMPLETED",
                created_by=uid,
            )
        )
        s.add(
            StandardizedTransaction(
                id=tx_id,
                tenant_id=tid,
                batch_id=batch_imp_id,
                data_source_id=ds_l,
                system_type="ORDER",
                business_key="ORD-IDEM-1",
                trans_type="SALE",
                currency="CNY",
                gross_amount=Decimal("25.0000"),
                fee_amount=Decimal("0.0000"),
                net_amount=Decimal("25.0000"),
                raw_status="PAID",
                standard_status="SUCCESS",
                biz_time=now_ts,
                biz_date=date(2026, 12, 1),
                dedup_hash="c" * 64,
                duplicate_flag="NONE",
                raw_row_number=2,
                raw_payload={"order_no": "ORD-IDEM-1"},
            )
        )
        s.add(
            ReconciliationRule(
                id=rs_id,
                tenant_id=tid,
                name="Idem Rules",
                recon_scope="ORDER_PAYMENT",
                left_source_id=ds_l,
                right_source_id=ds_r,
                match_key_config={"left_key": "business_key", "right_key": "business_key"},
                status_compatibility_matrix={"SUCCESS": ["SUCCESS"]},
                version=1,
                is_active=True,
            )
        )
        s.add(
            ReconciliationJob(
                id=job_id,
                tenant_id=tid,
                rule_id=rs_id,
                rule_snapshot={
                    "name": "Idem Rules",
                    "left_source_id": str(ds_l),
                    "right_source_id": str(ds_r),
                    "carryover_window_days": 31,
                },
                input_batch_ids={},
                biz_date_start=date(2026, 12, 1),
                biz_date_end=date(2026, 12, 1),
                idempotency_key=f"id_{job_id}",
                status="COMPLETED",
                created_by=uid,
            )
        )
        s.add(
            ReconciliationException(
                id=exc_id,
                tenant_id=tid,
                job_id=job_id,
                exception_type="MISSING_RIGHT",
                severity="MEDIUM",
                primary_business_key="ORD-IDEM-1",
                related_tx_ids={"left": [str(tx_id)], "right": []},
                expected_amount=Decimal("25.0000"),
                actual_amount=Decimal("0.0000"),
                diff_amount=Decimal("25.0000"),
                diff_detail={"note": "test"},
                status="APPROVED",
            )
        )
        s.add(
            BatchResolution(
                id=batch_id,
                tenant_id=tid,
                job_id=job_id,
                exception_type="MISSING_RIGHT",
                action_type="MARK_CROSS_PERIOD",
                adjustment_mode="ZERO_NON_MONETARY",
                item_count=1,
                total_abs_diff_amount=Decimal("25.0000"),
                total_adjustment_amount=Decimal("0.0000"),
                reason="Cross period settlement",
                attachments=[],
                risk_level="LOW",
                required_approval_levels=1,
                current_approval_level=1,
                status="APPROVED",
                proposer_id=uid,
            )
        )
        s.add(
            BatchResolutionItem(
                tenant_id=tid,
                batch_resolution_id=batch_id,
                exception_id=exc_id,
                before_diff_amount=Decimal("25.0000"),
                adjustment_amount=Decimal("0.0000"),
                verify_status="PENDING",
            )
        )
        s.add(
            BatchApprovalRecord(
                tenant_id=tid,
                batch_resolution_id=batch_id,
                approval_level=1,
                approver_id=approver_id,
                decision="APPROVED",
                comment="L1 distinct SoD approval",
                snapshot_hash="a" * 64,
            )
        )
        s.add(
            ExceptionCluster(
                id=cluster_id,
                tenant_id=tid,
                job_id=job_id,
                cluster_key=f"sig_{uuid4().hex[:8]}",
                cluster_label="Amount diff cluster",
                exception_type="AMOUNT_DIFF",
                severity="MEDIUM",
                diff_direction="POS",
                system_pattern="ORDER_PAYMENT",
                currency="CNY",
                member_count=1,
                total_abs_diff_amount=Decimal("25.0000"),
                net_diff_amount=Decimal("25.0000"),
                sample_exception_ids=[str(exc_id)],
            )
        )
        s.add(
            ExceptionClusterMember(
                tenant_id=tid,
                job_id=job_id,
                cluster_id=cluster_id,
                exception_id=exc_id,
            )
        )
        s.commit()

    # 1. Double invocation of reverify_batch_resolution_sync (Celery redelivery)
    with tenant_sync_session(tid, trace_id="reverify-1") as s:
        r1 = reverify_batch_resolution_sync(s, tenant_id=tid, user_id=uid, batch_id=batch_id, trace_id="reverify-1")
        assert r1["verified_count"] == 1
        assert r1["status"] == "VERIFIED"

    with tenant_sync_session(tid, trace_id="reverify-2") as s:
        r2 = reverify_batch_resolution_sync(s, tenant_id=tid, user_id=uid, batch_id=batch_id, trace_id="reverify-2")
        assert r2.get("skipped") is True or r2.get("status") == "VERIFIED"
        assert len(s.execute(select(ReverificationRun).where(ReverificationRun.exception_id == exc_id)).scalars().all()) == 1
        assert len(s.execute(select(CrossPeriodCarryover).where(CrossPeriodCarryover.origin_exception_id == exc_id)).scalars().all()) == 1

    # 2. Cluster AI redelivery with same trace_id calls LLM EXACTLY ONCE!
    llm_calls = 0

    class _FakeProvider:
        def diagnose(self, context):
            nonlocal llm_calls
            llm_calls += 1
            return LlmDiagnosisOutput(
                root_cause_category="FEE_DIFF",
                root_cause_summary="Channel fee",
                confidence_score="0.9200",
                cited_record_ids=[],
                proposed_action_type="WRITE_OFF_FEE",
                proposed_adjustment_amount="25.0000",
                proposed_rationale="Standard fee",
                model_name="mock-w3",
                token_usage={"total_tokens": 42},
            )

    monkeypatch.setattr("app.ai.graph.get_llm_provider", lambda: _FakeProvider())
    with tenant_sync_session(tid, trace_id="cluster-trace-1") as s:
        run1 = run_cluster_ai_sync(s, tenant_id=tid, cluster_id=cluster_id, trace_id="cluster-trace-1")
        run1_id = run1.id
    with tenant_sync_session(tid, trace_id="cluster-trace-1") as s:
        run2 = run_cluster_ai_sync(s, tenant_id=tid, cluster_id=cluster_id, trace_id="cluster-trace-1")
        run2_id = run2.id
        all_runs = s.execute(select(AiClusterRun).where(AiClusterRun.cluster_id == cluster_id)).scalars().all()
    assert llm_calls == 1
    assert run1_id == run2_id
    assert len(all_runs) == 1

    # 3. RX2-06: Frontend scoped idempotency helper wired across mutation APIs
    client_ts = (REPO_RECONCILEX_ROOT / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    assert "getOrCreateScopedIdempotencyKey" in client_ts
    assert "clearScopedIdempotencyKey" in client_ts
    for api_file in ("dataCenter.ts", "reconciliation.ts", "connectors.ts"):
        src = (REPO_RECONCILEX_ROOT / "frontend" / "src" / "api" / api_file).read_text(encoding="utf-8")
        assert "getOrCreateScopedIdempotencyKey" in src


# ---------------------------------------------------------------------------
# RX2-03 & RX2-05: Mandatory AI PII egress redaction + fail-closed + guardrails
# ---------------------------------------------------------------------------


def test_rx203_rx205_llm_egress_redacts_all_pii_fails_closed_and_high_risk_guardrail():
    provider = OpenAICompatibleProvider(
        base_url="https://llm.mock.local/v1",
        api_key="sk-live-supersecret1234567890",
        model="mock-gpt",
    )
    synthetic_evidence = [
        {
            "record_id": "tx-001",
            "business_key": "ORD-2026-001",
            "diff_amount": "88000.0000",
            "buyer_name": "张三",
            "phone": "13812345678",
            "收货人": "李四",
            "身份证": "110101199001011234",
            "银行卡": "6222021234567890",
            "nested": {
                "email": "alice@corp.example",
                "note": "Contact 13900001111, ID 110101199001011234, DSN postgresql://admin:SuperPass99@db.local:5432/rx, key sk-abcdef1234567890",
                "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
            },
        }
    ]
    captured_payload: dict = {}

    resp_200 = MagicMock(spec=httpx.Response)
    resp_200.status_code = 200
    resp_200.raise_for_status.return_value = None
    resp_200.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "root_cause_category": "CHANNEL_FEE",
                            "root_cause_summary": "diff ok",
                            "confidence_score": "0.90",
                            "cited_record_ids": ["tx-001"],
                            "proposed_action_type": "MANUAL_ADJUSTMENT",
                            "proposed_adjustment_amount": "88000.0000",
                            "rationale": "ok",
                        }
                    )
                }
            }
        ],
        "usage": {"total_tokens": 100},
    }

    def _fake_post(url, *, headers, json: dict, timeout, follow_redirects=None):
        captured_payload["url"] = url
        captured_payload["json"] = json
        captured_payload["follow_redirects"] = follow_redirects
        return resp_200

    ctx_payload = {
        "exception_type": "AMOUNT_DIFF",
        "business_key": "ORD-2026-001",
        "diff_amount": "88000.0000",
        "evidence_items": synthetic_evidence,
    }
    with patch("app.ai.llm_gateway.httpx.post", side_effect=_fake_post):
        provider.diagnose(ctx_payload)

    outbound_raw = json.dumps(captured_payload["json"], ensure_ascii=False)
    # ZERO raw PII or secrets in outbound LLM payload!
    for forbidden in (
        "张三",
        "李四",
        "13812345678",
        "13900001111",
        "110101199001011234",
        "6222021234567890",
        "alice@corp.example",
        "SuperPass99",
        "sk-abcdef1234567890",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
    ):
        assert forbidden not in outbound_raw, f"Leaked sensitive token in outbound LLM payload: {forbidden}"

    # Financial diagnosis fields + untrusted evidence framing MUST be preserved
    assert "tx-001" in outbound_raw
    assert "88000.0000" in outbound_raw
    assert "<UNTRUSTED_EVIDENCE_JSON>" in outbound_raw
    assert captured_payload["follow_redirects"] is False

    # Fail-closed gate: if redaction fails, ZERO outbound HTTP call is made!
    with patch("app.ai.llm_gateway.mask_pii_dict", side_effect=RuntimeError("redactor crashed")), patch(
        "app.ai.llm_gateway.httpx.post"
    ) as mock_post:
        with pytest.raises(ReconcileXError) as exc_fail:
            provider.diagnose(ctx_payload)
        assert exc_fail.value.code == "AI_PII_REDACTION_FAILED_500"
        mock_post.assert_not_called()

    # assert_no_sensitive_egress detects residual leaks directly, while preserving canonical UUIDs with phone-like hex tails
    assert_no_sensitive_egress('{"record_id":"01a2bdb6-0000-7000-8000-a13812345678"}')
    with pytest.raises(ValueError, match="cn_mobile"):
        assert_no_sensitive_egress('{"raw":"13812345678"}')

    # RX2-05: low-confidence fallback on >50,000 high-risk exception MUST preserve HIGH / L2 dual approval!
    passed, errs, sanitized = run_policy_guardrail_check(
        diff_amount_str="88000.0000",
        evidence_items=[{"record_id": "tx-001"}],
        cited_record_ids=["tx-001"],
        confidence_score_str="0.4000",
        suggested_actions=[{"action_type": "MANUAL_ADJUSTMENT", "adjustment_amount": "88000.0000", "rationale": "x"}],
    )
    assert passed is True
    assert sanitized[0]["risk_level"] == "HIGH"
    assert sanitized[0]["required_approval_levels"] == 2
    assert sanitized[0]["action_type"] == "ESCALATE_MANUAL_INVESTIGATION"

    # RX2-05: AI Celery tasks retry on httpx.HTTPError
    assert httpx.HTTPError in ai_tasks.analyze_exception_task.autoretry_for
    assert httpx.HTTPError in ai_tasks.analyze_cluster_task.autoretry_for


# ---------------------------------------------------------------------------
# RX2-04 & W3-03: Celery tenant_sync_session fail-closed & Beat tenant isolation
# ---------------------------------------------------------------------------


def test_rx204_w303_celery_tenant_fail_closed_and_beat_isolation(monkeypatch):
    # Missing, malformed, or non-existent tenant MUST fail closed and leave TenantContext empty
    for bad_tid in ("", "not-a-uuid"):
        with pytest.raises(ValueError):
            with tenant_sync_session(bad_tid, trace_id="bad-tid-test"):
                pass
        assert get_tenant_context() is None

    with pytest.raises(PermissionError, match="not ACTIVE"):
        with tenant_sync_session(str(uuid4()), trace_id="missing-tid-test"):
            pass
    assert get_tenant_context() is None

    # Inactive tenant MUST fail closed
    inactive_tid = uuid4()
    with SyncSessionLocal() as s:
        s.add(Tenant(id=inactive_tid, tenant_code=f"w3_inact_{uuid4().hex[:6]}", name="Suspended", status="SUSPENDED"))
        s.commit()
    with pytest.raises(PermissionError, match="not ACTIVE"):
        with tenant_sync_session(inactive_tid, trace_id="inactive-test"):
            pass
    assert get_tenant_context() is None

    # RX2-04: Beat loop isolates single-tenant failure so subsequent tenants still execute
    tid_a = uuid4()
    tid_b = uuid4()
    with SyncSessionLocal() as s:
        s.add(Tenant(id=tid_a, tenant_code=f"w3_ba_{uuid4().hex[:6]}", name="Beat A", status="ACTIVE"))
        s.add(Tenant(id=tid_b, tenant_code=f"w3_bb_{uuid4().hex[:6]}", name="Beat B", status="ACTIVE"))
        s.commit()

    visited_tenants: list = []

    def _flaky_expire(session, *, tenant_id, as_of_date=None):
        if tenant_id == tid_a:
            raise RuntimeError("simulated tenant A failure with secret sk-1234567890abcdef")
        visited_tenants.append(tenant_id)
        return 0

    monkeypatch.setattr("app.services.carryover_service.expire_overdue_carryovers_sync", _flaky_expire)
    beat_res = recovery_tasks.expire_overdue_carryovers_task()
    assert beat_res["failed_tenants"] >= 1
    assert tid_b in visited_tenants
