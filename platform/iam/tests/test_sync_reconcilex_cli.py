"""Unit tests for tenant-scoped sync_reconcilex CLI: UUID/Argon2id preservation & duplicate-email isolation."""

from __future__ import annotations

from pathlib import Path
import tempfile
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from app.cli.sync_reconcilex import sync_from_reconcilex
from app.core.crypto import hash_password
from tests.conftest import login_and_get_tokens, setup_group_hierarchy


async def test_sync_reconcilex_preserves_uuid_argon2id_and_blocks_cross_tenant_email_merge(client):
    await setup_group_hierarchy(client)

    with tempfile.TemporaryDirectory(prefix="rx_sync_test_") as tmpdir:
        rx_db = (Path(tmpdir) / "rx_src.db").as_posix()
        rx_url = f"sqlite:///{rx_db}"
        eng = create_engine(rx_url, future=True)
        try:
            t1_id = uuid4()
            t2_id = uuid4()
            u1_id = uuid4()
            u2_id = uuid4()
            r_admin_id = uuid4()
            pwd_hash_1 = hash_password("OrigSub1Pass123!")
            pwd_hash_2 = hash_password("OrigSub2Pass456!")

            with eng.begin() as conn:
                conn.execute(text("CREATE TABLE tenants (id TEXT PRIMARY KEY, tenant_code TEXT, name TEXT, status TEXT, iam_tenant_id TEXT)"))
                conn.execute(text("CREATE TABLE users (id TEXT PRIMARY KEY, tenant_id TEXT, email TEXT, full_name TEXT, password_hash TEXT, is_active BOOLEAN, iam_user_id TEXT, created_at TEXT)"))
                conn.execute(text("CREATE TABLE roles (id TEXT PRIMARY KEY, code TEXT)"))
                conn.execute(text("CREATE TABLE user_roles (tenant_id TEXT, user_id TEXT, role_id TEXT)"))

                conn.execute(
                    text("INSERT INTO tenants VALUES (:id, :c, :n, 'ACTIVE', NULL)"),
                    [
                        {"id": str(t1_id), "c": "legacy_sub_1", "n": "主业务子公司1"},
                        {"id": str(t2_id), "c": "legacy_sub_2", "n": "重复邮箱测试子公司2"},
                    ],
                )
                conn.execute(text("INSERT INTO roles VALUES (:id, 'TENANT_ADMIN')"), {"id": str(r_admin_id)})
                # Both tenants share the SAME email `admin@dup.test` with DIFFERENT UUIDs & hashes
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
            assert report["synced_tenants"] == 1
            assert report["synced_users"] == 1
            assert report["backfilled_reconcilex_tenants"] == 1
            assert report["backfilled_reconcilex_users"] == 1
            assert report["users"][0]["uuid_preserved"] is True
            assert report["users"][0]["argon2id_preserved"] is True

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
        finally:
            eng.dispose()
