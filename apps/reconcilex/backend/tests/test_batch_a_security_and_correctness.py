"""Batch A security & correctness regression tests (converting probes P1-P13 + new requirements)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.core.config import Settings, get_settings, validate_runtime_security
from app.core.decimal_utils import parse_money
from app.core.security import clear_revoked_tokens, login_rate_limiter
from app.core.tenant import apply_sync_rls_context, bind_session_tenant
from app.db.session import AsyncSessionLocal, SyncSessionLocal
from app.engines.standardizer.pipeline import standardize_file
from app.models.governance import AuditLog
from app.models.ingestion import DataSource, FieldMappingTemplate, ImportBatch, StandardizedTransaction
from app.models.tenant import Tenant, User
from app.schemas.auth import BootstrapTenantRequest
from app.services.auth_service import bootstrap_tenant_via_cli
from app.services.standardization_runner import run_batch_standardization_sync

BASE_MAP = {
    "business_key": "k",
    "trans_type": "t",
    "gross_amount": "a",
    "fee_amount": "f",
    "net_amount": "n",
    "raw_status": "s",
    "biz_time": "ts",
}


def _run_std(
    csv_text: str,
    *,
    sign_rules: dict | None = None,
    column_mappings: dict | None = None,
    default_currency: str = "CNY",
    existing_dedup_hashes: set[str] | None = None,
    existing_active_keys: set[tuple[str, str]] | None = None,
    data_source_id=None,
):
    return standardize_file(
        csv_text.encode("utf-8"),
        data_source_id=data_source_id or uuid4(),
        system_type="PAYMENT",
        source_timezone="Asia/Shanghai",
        default_currency=default_currency,
        file_format="CSV",
        header_row_index=0,
        column_mappings=column_mappings or BASE_MAP,
        status_mappings={"OK": "PAID"},
        sign_rules=sign_rules or {},
        existing_dedup_hashes=existing_dedup_hashes,
        existing_active_keys=existing_active_keys,
    )


# --- C1: RLS session binding & post-commit after_begin re-application ---
def test_c1_rls_session_binding_and_post_commit_reapply():
    t1 = uuid4()
    t2 = uuid4()
    with SyncSessionLocal() as sess:
        apply_sync_rls_context(sess, t1)
        # Trigger first transaction
        sess.execute(select(Tenant).limit(1)).all()
        first_count = sess.info.get("rls_apply_count", 0)
        assert first_count >= 1

        # Cross-tenant rebinding on same session must fail loudly
        with pytest.raises(RuntimeError, match="different tenant_id"):
            bind_session_tenant(sess, t2)

        # After commit, next query starts a new transaction and after_begin re-applies RLS
        sess.commit()
        sess.execute(select(Tenant).limit(1)).all()
        assert sess.info.get("rls_apply_count", 0) > first_count


# --- C3: Fail-closed runtime security validation ---
@pytest.mark.parametrize(
    "overrides,expected_fragment",
    [
        ({"SECRET_KEY": "dev-secret-key-please-override-in-production-64-chars-minimum"}, "SECRET_KEY"),
        ({"SECRET_KEY": "short-key"}, "SECRET_KEY"),
        ({"DATABASE_URL": "sqlite+aiosqlite:///./x.db"}, "PostgreSQL"),
        ({"SYNC_DATABASE_URL": "sqlite:///./x.db"}, "PostgreSQL"),
        ({"DEBUG": True}, "DEBUG"),
        ({"CELERY_TASK_ALWAYS_EAGER": True}, "CELERY_TASK_ALWAYS_EAGER"),
        ({"ALLOW_DEV_TENANT_BOOTSTRAP": True}, "ALLOW_DEV_TENANT_BOOTSTRAP"),
    ],
)
def test_c3_validate_runtime_security_rejects_insecure_production_config(overrides, expected_fragment):
    base = {
        "APP_ENV": "production",
        "SECRET_KEY": "p" * 48,
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost:5432/db",
        "SYNC_DATABASE_URL": "postgresql+psycopg://u:p@localhost:5432/db",
        "DEBUG": False,
        "CELERY_TASK_ALWAYS_EAGER": False,
        "ALLOW_DEV_TENANT_BOOTSTRAP": False,
    }
    base.update(overrides)
    settings = Settings(**base)
    with pytest.raises(RuntimeError, match=expected_fragment):
        validate_runtime_security(settings)


# --- C4 (P1, P2) + HEADER/LINE granularity + cross-batch conflict ---
def test_c4_p1_resent_row_different_timestamp_all_key_conflict():
    r = _run_std(
        "k,t,a,f,n,s,ts\n"
        "K1,SALE,100,0,,OK,2026-12-15 10:00:00\n"
        "K1,SALE,100,0,,OK,2026-12-15 10:05:00\n"
    )
    assert [x.duplicate_flag for x in r.rows] == ["KEY_CONFLICT", "KEY_CONFLICT"]
    assert r.valid_rows == 0
    assert r.conflict_rows == 2
    assert r.total_amount == Decimal("0.0000")


def test_c4_p2_key_conflict_pair_excludes_first_row():
    r = _run_std(
        "k,t,a,f,n,s,ts\n"
        "K2,SALE,100,0,,OK,2026-12-15 10:00:00\n"
        "K2,SALE,90,0,,OK,2026-12-15 10:01:00\n"
    )
    assert [x.duplicate_flag for x in r.rows] == ["KEY_CONFLICT", "KEY_CONFLICT"]
    assert r.valid_rows == 0
    assert r.conflict_rows == 2
    assert r.total_amount == Decimal("0.0000")


def test_c4_erp_line_granularity_supports_multi_line_and_flags_dup_line():
    erp_map = {
        "business_key": "erp_doc_no",
        "line_key": "line_no",
        "trans_type": "t",
        "gross_amount": "a",
        "raw_status": "s",
        "biz_time": "ts",
    }
    r = _run_std(
        "erp_doc_no,line_no,t,a,s,ts\n"
        "ERP-100,1,SALE,120.00,OK,2026-12-15 10:00:00\n"
        "ERP-100,2,SALE,80.00,OK,2026-12-15 10:00:00\n"
        "ERP-200,1,SALE,50.00,OK,2026-12-15 10:00:00\n"
        "ERP-200,1,SALE,55.00,OK,2026-12-15 10:01:00\n",
        column_mappings=erp_map,
        sign_rules={"match_granularity": "LINE"},
    )
    assert [x.business_key for x in r.rows] == ["ERP-100#1", "ERP-100#2", "ERP-200#1", "ERP-200#1"]
    assert [x.parent_business_key for x in r.rows] == ["ERP-100", "ERP-100", "ERP-200", "ERP-200"]
    assert [x.duplicate_flag for x in r.rows] == ["NONE", "NONE", "KEY_CONFLICT", "KEY_CONFLICT"]
    assert r.valid_rows == 2
    assert r.total_amount == Decimal("200.0000")


def test_c4_cross_batch_conflict_detected():
    r = _run_std(
        "k,t,a,f,n,s,ts\n"
        "K-HIST,SALE,100,0,,OK,2026-12-15 12:00:00\n",
        existing_active_keys={("K-HIST", "SALE")},
    )
    assert r.rows[0].duplicate_flag == "KEY_CONFLICT"
    assert r.valid_rows == 0
    assert r.total_amount == Decimal("0.0000")


# --- H1 (P3), H2 (P4) ---
def test_h1_p3_inconsistent_net_amount_rejected():
    r = _run_std("k,t,a,f,n,s,ts\nK3,SALE,100,6,50,OK,2026-12-15 10:00:00\n")
    assert r.error_rows == 1
    assert r.valid_rows == 0
    assert "Inconsistent net_amount" in r.errors[0].error


def test_h2_p4_unknown_trans_type_rejected():
    r = _run_std("k,t,a,f,n,s,ts\nK4,CHARGEBACK,100,0,,OK,2026-12-15 10:00:00\n")
    assert r.error_rows == 1
    assert r.valid_rows == 0
    assert "Unknown trans_type" in r.errors[0].error


# --- M1 (P5, P6, P7, P8) ---
def test_m1_p5_p6_p7_strict_money_parsing():
    # P5: EU format rejected by default, accepted with explicit separators
    with pytest.raises(ValueError, match="Invalid monetary format"):
        parse_money("1.234,56")
    assert parse_money("1.234,56", decimal_separator=",", thousands_separator=".") == Decimal("1234.5600")

    # P6: Currency mismatch rejected
    with pytest.raises(ValueError, match="Currency mismatch"):
        parse_money("USD 100", expected_currency="CNY")
    assert parse_money("CNY 100.00", expected_currency="CNY") == Decimal("100.0000")

    # P7: Magnitude beyond NUMERIC(18,4) rejected
    with pytest.raises(ValueError, match="NUMERIC\\(18, 4\\) bounds"):
        parse_money("123456789012345678.00")


def test_m1_p8_ambiguous_date_rejected_unless_explicit_format():
    r_bad = _run_std("k,t,a,f,n,s,ts\nK8,SALE,1,0,,OK,03/04/2026 10:00:00\n")
    assert r_bad.error_rows == 1
    assert r_bad.valid_rows == 0

    r_ok = _run_std(
        "k,t,a,f,n,s,ts\nK8,SALE,1,0,,OK,03/04/2026 10:00:00\n",
        sign_rules={"datetime_format": "%d/%m/%Y %H:%M:%S"},
    )
    assert r_ok.error_rows == 0
    assert r_ok.rows[0].biz_date == date(2026, 4, 3)


# --- API-level regression tests (C2, H6, H7/P13, H8/P10, M2/P12, M3/P11, M5, M8, M11) ---
@pytest.mark.asyncio
async def test_api_batch_a_security_and_idempotency_suite(client, monkeypatch):
    login_rate_limiter.clear_all()
    clear_revoked_tokens()
    settings = get_settings()

    # C2: production disables /auth/bootstrap-tenant
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "ALLOW_DEV_TENANT_BOOTSTRAP", False)
    blocked = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": f"blk_{uuid4().hex[:6]}",
            "tenant_name": "Blocked",
            "admin_email": "x@x.com",
            "admin_name": "X",
            "admin_password": "Password123!",
        },
    )
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "BOOTSTRAP_DISABLED_403"

    # C2: self-service register disabled by default
    reg_disabled = await client.post(
        "/api/v1/tenants/register",
        json={
            "tenant_code": f"reg_{uuid4().hex[:6]}",
            "tenant_name": "Reg",
            "admin_email": "r@r.com",
            "admin_name": "R",
            "admin_password": "Password123!",
        },
    )
    assert reg_disabled.status_code == 403
    assert reg_disabled.json()["code"] == "REGISTRATION_DISABLED_403"

    # C2: self-service register when enabled creates PENDING_REVIEW with NO token
    monkeypatch.setattr(settings, "ALLOW_SELF_SERVICE_TENANT_REGISTRATION", True)
    reg_code = f"pend_{uuid4().hex[:6]}"
    reg_ok = await client.post(
        "/api/v1/tenants/register",
        json={
            "tenant_code": reg_code,
            "tenant_name": "Pending Corp",
            "admin_email": "p@p.com",
            "admin_name": "P",
            "admin_password": "Password123!",
        },
    )
    assert reg_ok.status_code == 200
    assert reg_ok.json()["data"]["status"] == "PENDING_REVIEW"
    assert "access_token" not in reg_ok.json()["data"]

    # Restore development settings for remaining tests
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "ALLOW_DEV_TENANT_BOOTSTRAP", True)
    monkeypatch.setattr(settings, "ALLOW_SELF_SERVICE_TENANT_REGISTRATION", False)

    # C2: CLI bootstrap creates active tenant + audit log
    cli_code = f"cli_{uuid4().hex[:6]}"
    async with AsyncSessionLocal() as sess:
        cli_profile = await bootstrap_tenant_via_cli(
            sess,
            BootstrapTenantRequest(
                tenant_code=cli_code,
                tenant_name="CLI Corp",
                admin_email="admin@cli.com",
                admin_name="CLI Admin",
                admin_password="Password123!",
            ),
        )
        audit_row = await sess.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == cli_profile.tenant_id,
                AuditLog.action == "TENANT_BOOTSTRAPPED",
            )
        )
        assert audit_row is not None
        assert audit_row.actor_id == "cli:init_tenant"

    # Login as CLI admin
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": cli_code, "email": "admin@cli.com", "password": "Password123!"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # M2 (P12): oversized X-Trace-Id replaced with safe <= 64 char ID
    long_trace = "T" * 200
    ds_res = await client.post(
        "/api/v1/data-sources",
        headers={**headers, "X-Trace-Id": long_trace},
        json={
            "code": "PAY_A",
            "name": "Pay A",
            "system_type": "PAYMENT",
            "timezone": "Asia/Shanghai",
            "default_currency": "CNY",
        },
    )
    assert ds_res.status_code == 200
    echoed_trace = ds_res.headers.get("X-Trace-Id", "")
    assert echoed_trace != long_trace
    assert 1 <= len(echoed_trace) <= 64
    ds_id = ds_res.json()["data"]["id"]

    # H7 (P13): lowercase duplicate data source code returns 409 (not 500)
    dup_ds = await client.post(
        "/api/v1/data-sources",
        headers=headers,
        json={
            "code": "pay_a",
            "name": "Dup",
            "system_type": "PAYMENT",
            "timezone": "Asia/Shanghai",
            "default_currency": "CNY",
        },
    )
    assert dup_ds.status_code == 409

    # Create template
    tpl_res = await client.post(
        "/api/v1/mapping-templates",
        headers=headers,
        json={
            "data_source_id": ds_id,
            "name": "pay_tpl",
            "file_format": "CSV",
            "header_row_index": 0,
            "column_mappings": {
                "business_key": "k",
                "gross_amount": "a",
                "raw_status": "s",
                "biz_time": "ts",
            },
            "status_mappings": {"OK": "PAID"},
            "sign_rules": {},
        },
    )
    assert tpl_res.status_code == 200
    tpl_id = tpl_res.json()["data"]["id"]

    # H8 (P10): same Idempotency-Key + DIFFERENT file returns 409 IDEMPOTENCY_CONFLICT_409
    idem_key = str(uuid4())
    form = {
        "data_source_id": ds_id,
        "mapping_template_id": tpl_id,
        "business_date_start": "2026-12-15",
        "business_date_end": "2026-12-15",
    }
    r1 = await client.post(
        "/api/v1/imports/upload",
        headers={**headers, "Idempotency-Key": idem_key},
        data=form,
        files={"file": ("a.csv", b"k,a,s,ts\nA1,10,OK,2026-12-15 10:00:00\n", "text/csv")},
    )
    assert r1.status_code == 200

    r2 = await client.post(
        "/api/v1/imports/upload",
        headers={**headers, "Idempotency-Key": idem_key},
        data=form,
        files={"file": ("b.csv", b"k,a,s,ts\nB1,999,OK,2026-12-15 10:00:00\n", "text/csv")},
    )
    assert r2.status_code == 409
    assert r2.json()["code"] == "IDEMPOTENCY_CONFLICT_409"

    # M3 (P11): upload named standardized.parquet does not overwrite raw file
    raw_csv = b"k,a,s,ts\nC1,5,OK,2026-12-15 10:00:00\n"
    r3 = await client.post(
        "/api/v1/imports/upload",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        data=form,
        files={"file": ("standardized.parquet", raw_csv, "text/csv")},
    )
    assert r3.status_code == 200
    b3_id = r3.json()["data"]["id"]
    async with AsyncSessionLocal() as sess:
        b3 = await sess.scalar(select(ImportBatch).where(ImportBatch.id == uuid_or_str(b3_id)))
        assert b3 is not None
        assert Path(b3.file_storage_path).name == "raw_upload.dat"
        assert Path(b3.file_storage_path).read_bytes() == raw_csv
        assert b3.parquet_path is not None
        assert Path(b3.parquet_path).read_bytes()[:4] == b"PAR1"

    # M3: oversized upload returns 413
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 10)
    r_big = await client.post(
        "/api/v1/imports/upload",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        data=form,
        files={"file": ("big.csv", b"k,a,s,ts\nBIG,1,OK,2026-12-15 10:00:00\n", "text/csv")},
    )
    assert r_big.status_code == 413
    assert r_big.json()["code"] == "FILE_TOO_LARGE_413"
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 100 * 1024 * 1024)

    # M5: OPS_VIEWER denied read access to financial imports and data sources (+ M8 403 audit log)
    ops_res = await client.post(
        "/api/v1/auth/users",
        headers=headers,
        json={
            "email": "ops@cli.com",
            "full_name": "Ops User",
            "password": "Password123!",
            "role_codes": ["OPS_VIEWER"],
        },
    )
    assert ops_res.status_code == 200
    ops_login = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": cli_code, "email": "ops@cli.com", "password": "Password123!"},
    )
    ops_headers = {"Authorization": f"Bearer {ops_login.json()['data']['access_token']}"}
    assert (await client.get("/api/v1/imports", headers=ops_headers)).status_code == 403
    assert (await client.get("/api/v1/data-sources", headers=ops_headers)).status_code == 403

    async with AsyncSessionLocal() as sess:
        denied_audit = await sess.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == cli_profile.tenant_id,
                AuditLog.action == "PERMISSION_DENIED",
            )
        )
        assert denied_audit is not None

    # H6: logout immediately revokes token
    logout_res = await client.post("/api/v1/auth/logout", headers=ops_headers)
    assert logout_res.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=ops_headers)).status_code == 401

    # H6: deactivated user token immediately gets 401
    re_login = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": cli_code, "email": "ops@cli.com", "password": "Password123!"},
    )
    re_headers = {"Authorization": f"Bearer {re_login.json()['data']['access_token']}"}
    async with AsyncSessionLocal() as sess:
        await sess.execute(
            update(User)
            .where(User.tenant_id == cli_profile.tenant_id, User.email == "ops@cli.com")
            .values(is_active=False)
        )
        await sess.commit()
    assert (await client.get("/api/v1/auth/me", headers=re_headers)).status_code == 401

    # M8: failed login writes audit log & 5 failures trigger 429 RATE_LIMIT_429
    login_rate_limiter.clear_all()
    for _ in range(5):
        bad = await client.post(
            "/api/v1/auth/login",
            json={"tenant_code": cli_code, "email": "admin@cli.com", "password": "WrongPassword!"},
        )
        assert bad.status_code == 401
    rate_limited = await client.post(
        "/api/v1/auth/login",
        json={"tenant_code": cli_code, "email": "admin@cli.com", "password": "WrongPassword!"},
    )
    assert rate_limited.status_code == 429
    assert rate_limited.json()["code"] == "RATE_LIMIT_429"
    async with AsyncSessionLocal() as sess:
        fail_audit = await sess.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == cli_profile.tenant_id,
                AuditLog.action == "USER_LOGIN_FAILED",
            )
        )
        assert fail_audit is not None


def uuid_or_str(val):
    from uuid import UUID

    return val if isinstance(val, UUID) else UUID(str(val))


# --- M11: CAS prevents stale worker from overwriting SUPERSEDED batch ---
def test_m11_cas_blocks_superseded_batch_overwrite(tmp_path: Path):
    tenant_id = uuid4()
    user_id = uuid4()
    ds_id = uuid4()
    tpl_id = uuid4()
    batch_id = uuid4()
    raw_file = tmp_path / "raw_upload.csv"
    raw_file.write_bytes(b"k,a,s,ts\nS1,10,OK,2026-12-15 10:00:00\n")

    with SyncSessionLocal() as sess:
        sess.add(
            Tenant(
                id=tenant_id,
                tenant_code=f"cas_{uuid4().hex[:6]}",
                name="CAS Corp",
                status="ACTIVE",
            )
        )
        sess.add(
            User(
                id=user_id,
                tenant_id=tenant_id,
                email=f"u_{uuid4().hex[:6]}@cas.com",
                full_name="CAS",
                password_hash="not-used",
                is_active=True,
            )
        )
        sess.add(
            DataSource(
                id=ds_id,
                tenant_id=tenant_id,
                code="CAS_DS",
                name="CAS DS",
                system_type="PAYMENT",
                timezone="Asia/Shanghai",
                default_currency="CNY",
            )
        )
        sess.add(
            FieldMappingTemplate(
                id=tpl_id,
                tenant_id=tenant_id,
                data_source_id=ds_id,
                name="tpl",
                version=1,
                file_format="CSV",
                header_row_index=0,
                column_mappings={"business_key": "k", "gross_amount": "a", "raw_status": "s", "biz_time": "ts"},
                status_mappings={"OK": "PAID"},
                sign_rules={},
            )
        )
        sess.add(
            ImportBatch(
                id=batch_id,
                tenant_id=tenant_id,
                data_source_id=ds_id,
                mapping_template_id=tpl_id,
                mapping_snapshot={},
                business_date_start=date(2026, 12, 15),
                business_date_end=date(2026, 12, 15),
                file_name="x.csv",
                file_storage_path=str(raw_file),
                file_sha256="a" * 64,
                idempotency_key=str(uuid4()),
                status="SUPERSEDED",
                created_by=user_id,
            )
        )
        sess.commit()

    with SyncSessionLocal() as sess:
        res = run_batch_standardization_sync(
            sess,
            tenant_id=tenant_id,
            batch_id=batch_id,
            task_id="stale-worker-task",
        )
        assert res["skipped"] is True

    with SyncSessionLocal() as sess:
        refreshed = sess.scalar(select(ImportBatch).where(ImportBatch.id == batch_id))
        assert refreshed is not None
        assert refreshed.status == "SUPERSEDED"
        assert (
            sess.execute(
                select(StandardizedTransaction).where(StandardizedTransaction.batch_id == batch_id)
            ).all()
            == []
        )
