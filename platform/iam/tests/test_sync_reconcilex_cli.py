"""Tests for tenant-scoped sync_reconcilex CLI (IAM-CLI-01 / IAM-CLI-02 / IAM-CLI-03)."""

from __future__ import annotations

import argparse
from pathlib import Path
import tempfile
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text

from app.cli.sync_reconcilex import _resolve_cli_reconcilex_db_url, sync_from_reconcilex
from app.core.crypto import hash_password
from app.core.exceptions import ForbiddenError, SodViolationError
from app.db.session import AsyncSessionLocal
from app.models.audit import IAMAuditLog
from app.models.platform import IAMTenant
from tests.conftest import auth_headers, login_and_get_tokens, setup_group_hierarchy


def _init_rx_sqlite(rx_url: str):
    eng = create_engine(rx_url, future=True)
    with eng.begin() as conn:
        conn.execute(
            text("CREATE TABLE tenants (id TEXT PRIMARY KEY, tenant_code TEXT, name TEXT, status TEXT, iam_tenant_id TEXT)")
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


async def test_sync_reconcilex_preserves_uuid_argon2id_and_blocks_cross_tenant_email_merge(client):
    await setup_group_hierarchy(client)

    with tempfile.TemporaryDirectory(prefix="rx_sync_test_") as tmpdir:
        rx_db = (Path(tmpdir) / "rx_src.db").as_posix()
        rx_url = f"sqlite:///{rx_db}"
        eng = _init_rx_sqlite(rx_url)
        try:
            t1_id = uuid4()
            t2_id = uuid4()
            u1_id = uuid4()
            u2_id = uuid4()
            r_admin_id = uuid4()
            pwd_hash_1 = hash_password("OrigSub1Pass123!")
            pwd_hash_2 = hash_password("OrigSub2Pass456!")

            with eng.begin() as conn:
                conn.execute(
                    text("INSERT INTO tenants VALUES (:id, :c, :n, 'ACTIVE', NULL)"),
                    [
                        {"id": str(t1_id), "c": "legacy_sub_1", "n": "主业务子公司1"},
                        {"id": str(t2_id), "c": "legacy_sub_2", "n": "重复邮箱测试子公司2"},
                    ],
                )
                conn.execute(text("INSERT INTO roles VALUES (:id, 'TENANT_ADMIN')"), {"id": str(r_admin_id)})
                conn.execute(
                    text("INSERT INTO users VALUES (:id, :tid, :em, :fn, :ph, 1, NULL, '2026-12-21T00:00:00Z')"),
                    [
                        {"id": str(u1_id), "tid": str(t1_id), "em": "admin@dup.test", "fn": "Sub1 Admin", "ph": pwd_hash_1},
                        {"id": str(u2_id), "tid": str(t2_id), "em": "admin@dup.test", "fn": "Sub2 Admin", "ph": pwd_hash_2},
                    ],
                )
                conn.execute(
                    text("INSERT INTO user_roles VALUES (:tid, :uid, :rid)"),
                    [
                        {"tid": str(t1_id), "uid": str(u1_id), "rid": str(r_admin_id)},
                        {"tid": str(t2_id), "uid": str(u2_id), "rid": str(r_admin_id)},
                    ],
                )

            # 1. Sync ONLY legacy_sub_1 cleanly -> preserves exact UUIDv7 & Argon2id hash + backfills ReconcileX mapping
            report = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["legacy_sub_1"],
                hq_tenant_code="group_hq",
                backfill_reconcilex_mapping=True,
            )
            assert report["dry_run"] is False
            assert report["synced_tenants"] == 1
            assert report["synced_users"] == 1
            assert report["backfilled_reconcilex_tenants"] == 1
            assert report["backfilled_reconcilex_users"] == 1
            assert report["users"][0]["uuid_preserved"] is True
            assert report["users"][0]["argon2id_preserved"] is True
            assert "$argon2id$" not in str(report)

            # User logs into EAOP IAM with ORIGINAL ReconcileX password (ZERO password reset!)
            tok = await login_and_get_tokens(
                client, tenant_code="legacy_sub_1", identifier="admin@dup.test", password="OrigSub1Pass123!"
            )
            assert tok["profile"]["user_id"] == str(u1_id)
            assert tok["profile"]["tenant_id"] == str(t1_id)
            assert "TENANT_ADMIN" in tok["profile"]["roles"]

            # 2. Attempting to sync legacy_sub_2 (which has duplicate email `admin@dup.test`) MUST FAIL-CLOSED!
            with pytest.raises(RuntimeError, match="Duplicate email conflict detected"):
                await sync_from_reconcilex(
                    reconcilex_db_url=rx_url,
                    tenant_codes=["legacy_sub_2"],
                    hq_tenant_code="group_hq",
                )
            # Confirm full rollback: legacy_sub_2 was NOT partially created in IAM!
            async with AsyncSessionLocal() as sess:
                assert await sess.scalar(select(IAMTenant).where(IAMTenant.tenant_code == "legacy_sub_2")) is None
        finally:
            eng.dispose()


async def test_sync_reconcilex_dry_run_idempotency_deactivation_role_revoke_and_audit(client):
    await setup_group_hierarchy(client)

    with tempfile.TemporaryDirectory(prefix="rx_sync_idem_") as tmpdir:
        rx_db = (Path(tmpdir) / "rx_idem.db").as_posix()
        rx_url = f"sqlite:///{rx_db}"
        eng = _init_rx_sqlite(rx_url)
        try:
            t1_id = uuid4()
            u1_id = uuid4()
            r_op_id = uuid4()
            r_view_id = uuid4()
            pwd_hash = hash_password("SyncIdemPass123!")

            with eng.begin() as conn:
                conn.execute(
                    text("INSERT INTO tenants VALUES (:id, 'sync_sub_a', '同步子公司A', 'ACTIVE', NULL)"),
                    {"id": str(t1_id)},
                )
                conn.execute(
                    text("INSERT INTO roles VALUES (:id, :code)"),
                    [{"id": str(r_op_id), "code": "RECON_OPERATOR"}, {"id": str(r_view_id), "code": "OPS_VIEWER"}],
                )
                conn.execute(
                    text(
                        "INSERT INTO users VALUES (:id, :tid, 'op@sync-a.test', '对账员A', :ph, 1, NULL, '2026-12-21T00:00:00Z')"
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

            # 1. Dry-run preflight MUST NOT write to IAM or backfill ReconcileX
            dry = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["sync_sub_a"],
                hq_tenant_code="group_hq",
                backfill_reconcilex_mapping=True,
                dry_run=True,
            )
            assert dry["dry_run"] is True
            assert dry["synced_tenants"] == 1
            assert dry["synced_users"] == 1
            assert dry["backfilled_reconcilex_tenants"] == 0
            assert dry["backfilled_reconcilex_users"] == 0
            async with AsyncSessionLocal() as sess:
                assert await sess.scalar(select(IAMTenant).where(IAMTenant.tenant_code == "sync_sub_a")) is None

            # 2. First real sync succeeds and writes RECONCILEX_IDENTITY_SYNC audit record
            r1 = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["sync_sub_a"],
                hq_tenant_code="group_hq",
                backfill_reconcilex_mapping=True,
            )
            assert r1["synced_tenants"] == 1
            assert r1["synced_users"] == 1
            assert r1["synced_role_bindings"] == 2
            async with AsyncSessionLocal() as sess:
                audits = (
                    await sess.execute(
                        select(IAMAuditLog).where(
                            IAMAuditLog.tenant_id == t1_id,
                            IAMAuditLog.action == "RECONCILEX_IDENTITY_SYNC",
                        )
                    )
                ).scalars().all()
                assert len(audits) == 1

            # 3. Second sync with identical state is strictly idempotent (zero mutations)
            r2 = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["sync_sub_a"],
                hq_tenant_code="group_hq",
            )
            assert r2["synced_tenants"] == 0
            assert r2["synced_users"] == 0
            assert r2["updated_users"] == 0
            assert r2["synced_role_bindings"] == 0
            assert r2["revoked_role_bindings"] == 0

            # User logs in cleanly with both roles
            tok = await login_and_get_tokens(
                client, tenant_code="sync_sub_a", identifier="op@sync-a.test", password="SyncIdemPass123!"
            )
            assert set(tok["profile"]["roles"]) == {"OPS_VIEWER", "RECON_OPERATOR"}

            # 4. Revoke OPS_VIEWER in ReconcileX and re-sync -> role revoked, token_version bumped, old tokens rejected (IAM04)
            with eng.begin() as conn:
                conn.execute(
                    text("DELETE FROM user_roles WHERE user_id = :uid AND role_id = :rid"),
                    {"uid": str(u1_id), "rid": str(r_view_id)},
                )
            r3 = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["sync_sub_a"],
                hq_tenant_code="group_hq",
            )
            assert r3["revoked_role_bindings"] == 1
            assert (await client.get("/api/v1/auth/me", headers=auth_headers(tok["access_token"]))).status_code == 401
            assert (
                await client.post("/api/v1/auth/refresh", json={"refresh_token": tok["refresh_token"]})
            ).status_code == 401
            tok = await login_and_get_tokens(
                client, tenant_code="sync_sub_a", identifier="op@sync-a.test", password="SyncIdemPass123!"
            )
            me_after_revoke = await client.get("/api/v1/auth/me", headers=auth_headers(tok["access_token"]))
            assert me_after_revoke.status_code == 200
            assert me_after_revoke.json()["data"]["roles"] == ["RECON_OPERATOR"]

            # 5. Deactivate user in ReconcileX and re-sync -> bumps token_version, revokes sessions, logs audit!
            with eng.begin() as conn:
                conn.execute(text("UPDATE users SET is_active = 0 WHERE id = :uid"), {"uid": str(u1_id)})
            r4 = await sync_from_reconcilex(
                reconcilex_db_url=rx_url,
                tenant_codes=["sync_sub_a"],
                hq_tenant_code="group_hq",
            )
            assert r4["deactivated_users"] == 1

            # Both old Access Token and old Refresh Token MUST be rejected immediately!
            assert (await client.get("/api/v1/auth/me", headers=auth_headers(tok["access_token"]))).status_code == 401
            assert (
                await client.post("/api/v1/auth/refresh", json={"refresh_token": tok["refresh_token"]})
            ).status_code == 401
            async with AsyncSessionLocal() as sess:
                deact_audits = (
                    await sess.execute(
                        select(IAMAuditLog).where(
                            IAMAuditLog.tenant_id == t1_id,
                            IAMAuditLog.action == "RECONCILEX_SYNC_USER_DEACTIVATED",
                        )
                    )
                ).scalars().all()
                assert len(deact_audits) == 1
        finally:
            eng.dispose()


async def test_sync_reconcilex_fail_closed_zero_users_sod_nonhuman_unauthorized_and_env_dsn(client, monkeypatch):
    await setup_group_hierarchy(client)

    with tempfile.TemporaryDirectory(prefix="rx_sync_neg_") as tmpdir:
        rx_db = (Path(tmpdir) / "rx_neg.db").as_posix()
        rx_url = f"sqlite:///{rx_db}"
        eng = _init_rx_sqlite(rx_url)
        try:
            t_empty = uuid4()
            t_sod = uuid4()
            t_ai = uuid4()
            u_sod = uuid4()
            u_ai = uuid4()
            r_aud = uuid4()
            r_fin = uuid4()
            r_ai = uuid4()
            ph = hash_password("NegSyncPass123!")

            with eng.begin() as conn:
                conn.execute(
                    text("INSERT INTO tenants VALUES (:id, :c, :n, 'ACTIVE', NULL)"),
                    [
                        {"id": str(t_empty), "c": "empty_sub", "n": "空租户"},
                        {"id": str(t_sod), "c": "sod_sub", "n": "SoD冲突租户"},
                        {"id": str(t_ai), "c": "ai_sub", "n": "非人类角色租户"},
                    ],
                )
                conn.execute(
                    text("INSERT INTO roles VALUES (:id, :c)"),
                    [
                        {"id": str(r_aud), "c": "AUDITOR"},
                        {"id": str(r_fin), "c": "FINANCE_APPROVER"},
                        {"id": str(r_ai), "c": "SYSTEM_AI_AGENT"},
                    ],
                )
                conn.execute(
                    text("INSERT INTO users VALUES (:id, :tid, :em, :fn, :ph, 1, NULL, '2026-12-21T00:00:00Z')"),
                    [
                        {"id": str(u_sod), "tid": str(t_sod), "em": "sod@neg.test", "fn": "SoD User", "ph": ph},
                        {"id": str(u_ai), "tid": str(t_ai), "em": "ai@neg.test", "fn": "AI Human", "ph": ph},
                    ],
                )
                conn.execute(
                    text("INSERT INTO user_roles VALUES (:tid, :uid, :rid)"),
                    [
                        {"tid": str(t_sod), "uid": str(u_sod), "rid": str(r_aud)},
                        {"tid": str(t_sod), "uid": str(u_sod), "rid": str(r_fin)},
                        {"tid": str(t_ai), "uid": str(u_ai), "rid": str(r_ai)},
                    ],
                )

            # 1. Unauthorized tenant code rejected before any DB access
            with pytest.raises(PermissionError, match="Unauthorized tenant_code"):
                await sync_from_reconcilex(
                    reconcilex_db_url=rx_url,
                    tenant_codes=["sod_sub"],
                    allowed_tenant_codes=["only_allowed_sub"],
                )

            # 2. Reserved `platform` tenant code rejected
            with pytest.raises(PermissionError, match="Reserved system tenant"):
                await sync_from_reconcilex(reconcilex_db_url=rx_url, tenant_codes=["platform"])

            # 3. Zero-user tenant MUST fail-closed (never silently create empty tenant!)
            with pytest.raises(RuntimeError, match="0 users readable"):
                await sync_from_reconcilex(reconcilex_db_url=rx_url, tenant_codes=["empty_sub"])
            async with AsyncSessionLocal() as sess:
                assert await sess.scalar(select(IAMTenant).where(IAMTenant.tenant_code == "empty_sub")) is None

            # 4. Static SoD violation (AUDITOR + FINANCE_APPROVER) MUST fail-closed and rollback!
            with pytest.raises(SodViolationError):
                await sync_from_reconcilex(reconcilex_db_url=rx_url, tenant_codes=["sod_sub"])
            async with AsyncSessionLocal() as sess:
                assert await sess.scalar(select(IAMTenant).where(IAMTenant.tenant_code == "sod_sub")) is None

            # 5. Non-human role (SYSTEM_AI_AGENT) MUST fail-closed and rollback!
            with pytest.raises(ForbiddenError, match="not human-assignable"):
                await sync_from_reconcilex(reconcilex_db_url=rx_url, tenant_codes=["ai_sub"])
            async with AsyncSessionLocal() as sess:
                assert await sess.scalar(select(IAMTenant).where(IAMTenant.tenant_code == "ai_sub")) is None

            # 6. IAM-CLI-03: --reconcilex-db-url-env resolves safely from environment without CLI password exposure
            monkeypatch.setenv("TEST_RX_SYNC_DSN", rx_url)
            resolved = _resolve_cli_reconcilex_db_url(
                argparse.Namespace(reconcilex_db_url_env="TEST_RX_SYNC_DSN", reconcilex_db_url=None)
            )
            assert resolved == rx_url
            monkeypatch.delenv("TEST_RX_SYNC_DSN", raising=False)
            with pytest.raises(ValueError, match="unset or empty"):
                _resolve_cli_reconcilex_db_url(
                    argparse.Namespace(reconcilex_db_url_env="TEST_RX_SYNC_DSN", reconcilex_db_url=None)
                )
        finally:
            eng.dispose()
