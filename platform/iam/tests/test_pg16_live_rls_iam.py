"""Live PostgreSQL 16 FORCE RLS (11 tables), Append-Only triggers (2 tables), and Redis 7 verification."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
import redis as redis_lib
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

PG16_APP_URL = os.getenv("IAM_PG16_TEST_APP_URL", "").strip()
REDIS7_URL = os.getenv("IAM_REDIS7_TEST_URL", "").strip()

if not PG16_APP_URL and os.getenv("EAOP_REQUIRE_LIVE_PG16", "").strip() == "1":
    pytest.fail(
        "EAOP_REQUIRE_LIVE_PG16=1 is set but IAM_PG16_TEST_APP_URL is missing (Fail-Closed CI gate).",
        pytrace=False,
    )

pytestmark = pytest.mark.skipif(
    not PG16_APP_URL,
    reason="Set IAM_PG16_TEST_APP_URL (and optionally IAM_REDIS7_TEST_URL) to run live PG16 FORCE RLS tests",
)


def test_pg16_iam_force_rls_and_append_only_triggers():
    engine = create_engine(PG16_APP_URL, future=True)
    with engine.connect() as conn:
        # 1. Verify runtime DB role is non-superuser NOBYPASSRLS
        role_row = conn.execute(
            text("SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).first()
        assert role_row is not None
        assert role_row[1] is False, "IAM runtime DB role MUST NOT be superuser"
        assert role_row[2] is False, "IAM runtime DB role MUST have NOBYPASSRLS"

        # 2. Verify all 11 tenant-scoped IAM tables have ENABLE + FORCE ROW LEVEL SECURITY
        expected_rls = {
            "iam_tenant_memberships",
            "iam_org_units",
            "iam_user_org_units",
            "iam_roles",
            "iam_role_permissions",
            "iam_user_roles",
            "iam_sod_policies",
            "iam_refresh_sessions",
            "iam_login_logs",
            "iam_audit_logs",
            "iam_personnel_change_requests",
        }
        rls_rows = conn.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND relname LIKE 'iam_%'"
            )
        ).all()
        rls_map = {r[0]: (bool(r[1]), bool(r[2])) for r in rls_rows}
        for tbl in expected_rls:
            assert rls_map.get(tbl) == (True, True), f"Table {tbl} missing ENABLE+FORCE RLS: {rls_map.get(tbl)}"

        # 3. Verify 2 Append-Only triggers are ENABLED on iam_login_logs and iam_audit_logs
        trg_rows = conn.execute(
            text(
                "SELECT t.tgname, c.relname, t.tgenabled "
                "FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE t.tgname IN ('trg_iam_login_logs_append_only', 'trg_iam_audit_logs_append_only')"
            )
        ).all()
        assert len(trg_rows) == 2
        for _name, _tbl, enabled in trg_rows:
            assert enabled != "D"

        # 4. Live cross-tenant RLS isolation proof on iam_org_units & iam_personnel_change_requests
        hq_id = uuid4()
        sub_a_id = uuid4()
        sub_b_id = uuid4()
        user_a_id = uuid4()
        pcr_id = uuid4()
        org_a_id = uuid4()
        audit_id = uuid4()
        conn.execute(
            text(
                "INSERT INTO iam_tenants (id, tenant_code, name, tenant_type, status, is_system_tenant, security_policy, created_at, updated_at) "
                "VALUES (:id, :code, :name, 'GROUP_HQ', 'ACTIVE', false, '{}'::jsonb, now(), now())"
            ),
            {"id": hq_id, "code": f"rls_hq_{hq_id.hex[:8]}", "name": "RLS HQ"},
        )
        for sid, label in ((sub_a_id, "A"), (sub_b_id, "B")):
            conn.execute(
                text(
                    "INSERT INTO iam_tenants (id, tenant_code, name, tenant_type, parent_tenant_id, status, is_system_tenant, security_policy, created_at, updated_at) "
                    "VALUES (:id, :code, :name, 'SUBSIDIARY', :pid, 'ACTIVE', false, '{}'::jsonb, now(), now())"
                ),
                {"id": sid, "code": f"rls_sub_{label}_{sid.hex[:6]}", "name": f"RLS Sub {label}", "pid": hq_id},
            )
        conn.execute(
            text(
                "INSERT INTO iam_users (id, email, display_name, password_hash, identity_type, home_tenant_id, status, failed_login_count, must_change_password, token_version, password_changed_at, created_at, updated_at) "
                "VALUES (:id, :email, 'RLS User A', 'hash', 'HUMAN', :tid, 'ACTIVE', 0, false, 1, now(), now(), now())"
            ),
            {"id": user_a_id, "email": f"rls_{user_a_id.hex[:8]}@test.local", "tid": sub_a_id},
        )

        # Insert org_unit, personnel_change_request, and audit_log under sub_a RLS context
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(sub_a_id)})
        conn.execute(
            text(
                "INSERT INTO iam_org_units (id, tenant_id, org_code, name, org_type, org_path, depth, sort_order, status, created_at, updated_at) "
                "VALUES (:id, :tid, 'FIN_A', 'Finance A', 'DEPARTMENT', :path, 0, 0, 'ACTIVE', now(), now())"
            ),
            {"id": org_a_id, "tid": sub_a_id, "path": f"/{org_a_id}/"},
        )
        conn.execute(
            text(
                "INSERT INTO iam_personnel_change_requests (id, hq_tenant_id, source_tenant_id, target_tenant_id, target_user_id, change_type, status, revoke_source_membership, target_role_codes, reason, requested_by, requested_from_tenant_id, created_at, updated_at) "
                "VALUES (:id, :hq, :src, :tgt, :uid, 'PROMOTE_TO_HQ', 'PENDING', true, '[\"GROUP_AUDITOR\"]'::jsonb, 'RLS test', :uid, :src, now(), now())"
            ),
            {"id": pcr_id, "hq": hq_id, "src": sub_a_id, "tgt": hq_id, "uid": user_a_id},
        )
        conn.execute(
            text(
                "INSERT INTO iam_audit_logs (id, tenant_id, actor_type, actor_id, action, resource_type, trace_id, created_at) "
                "VALUES (:id, :tid, 'SYSTEM', 'rls-test', 'TEST_EVT', 'org', 'tr_rls', now())"
            ),
            {"id": audit_id, "tid": sub_a_id},
        )

        # Switch RLS to sub_b -> MUST see 0 rows of sub_a's orgs AND 0 rows of sub_a's personnel change requests!
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(sub_b_id)})
        assert conn.execute(text("SELECT count(*) FROM iam_org_units WHERE id = :id"), {"id": org_a_id}).scalar() == 0
        assert (
            conn.execute(
                text("SELECT count(*) FROM iam_personnel_change_requests WHERE id = :id"), {"id": pcr_id}
            ).scalar()
            == 0
        )

        # Switch RLS to GROUP_HQ -> MUST see sub_a's personnel change request!
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(hq_id)})
        assert (
            conn.execute(
                text("SELECT count(*) FROM iam_personnel_change_requests WHERE id = :id"), {"id": pcr_id}
            ).scalar()
            == 1
        )

        # 5. Append-Only tamper attempt on iam_audit_logs MUST be rejected by PG16
        conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(sub_a_id)})
        with pytest.raises(DBAPIError):
            conn.execute(text("DELETE FROM iam_audit_logs WHERE id = :id"), {"id": audit_id})
        conn.rollback()


def test_redis7_iam_shared_revocation_state():
    if not REDIS7_URL:
        pytest.skip("IAM_REDIS7_TEST_URL not configured")
    client = redis_lib.Redis.from_url(REDIS7_URL, decode_responses=True)
    assert client.ping() is True
    key = f"eaop:iam:revoked:jti:test-{uuid4().hex}"
    client.setex(key, 30, "1")
    assert client.exists(key) == 1
    client.delete(key)
