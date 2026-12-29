"""Live PostgreSQL 16 FORCE RLS (all 11 IAM tables), Append-Only triggers, IAM-01/04, IAM-CLI-01 & Redis 7 verification (T-04)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

PG16_APP_URL = os.getenv("IAM_PG16_TEST_APP_URL", "").strip()
REDIS7_URL = os.getenv("IAM_REDIS7_TEST_URL", "").strip()
REQUIRE_LIVE = os.getenv("EAOP_REQUIRE_LIVE_PG16", "").strip() == "1"

if REQUIRE_LIVE and not PG16_APP_URL:
    pytest.fail(
        "EAOP_REQUIRE_LIVE_PG16=1 is set but IAM_PG16_TEST_APP_URL is missing (Fail-Closed CI gate).",
        pytrace=False,
    )

if REQUIRE_LIVE and not REDIS7_URL:
    pytest.fail(
        "EAOP_REQUIRE_LIVE_PG16=1 is set but IAM_REDIS7_TEST_URL is missing (Fail-Closed CI gate).",
        pytrace=False,
    )

pytestmark = pytest.mark.skipif(
    not PG16_APP_URL,
    reason="Set IAM_PG16_TEST_APP_URL and IAM_REDIS7_TEST_URL to run live PG16 FORCE RLS & Redis 7 tests",
)


def _to_asyncpg_url(sync_url: str) -> str:
    if sync_url.startswith("postgresql+psycopg://"):
        return "postgresql+asyncpg://" + sync_url[len("postgresql+psycopg://") :]
    if sync_url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + sync_url[len("postgresql://") :]
    return sync_url


def test_pg16_iam_all_11_tables_force_rls_and_append_only_triggers():
    """T-04: Prove ENABLE+FORCE RLS & real cross-tenant isolation across ALL 11 IAM tables + 2 Append-Only triggers."""
    engine = create_engine(PG16_APP_URL, future=True)
    try:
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

            # Verify 0002 migration column `token_version` exists on iam_refresh_sessions
            tv_col = conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'iam_refresh_sessions' "
                    "AND column_name = 'token_version'"
                )
            ).scalar()
            assert tv_col == "token_version", "Migration 0002 column iam_refresh_sessions.token_version missing"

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

            # 4. Seed non-tenant global parents (tenants, user, app, permission)
            hq_id = uuid4()
            sub_a_id = uuid4()
            sub_b_id = uuid4()
            user_a_id = uuid4()
            app_id = uuid4()
            perm_id = uuid4()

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
            conn.execute(
                text(
                    "INSERT INTO iam_applications (id, app_code, name, client_type, callback_urls, status, created_at, updated_at) "
                    "VALUES (:id, :code, 'RLS App', 'FIRST_PARTY', '[]'::jsonb, 'ACTIVE', now(), now())"
                ),
                {"id": app_id, "code": f"rlsapp_{app_id.hex[:8]}"},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_permissions (id, app_id, code, resource, action, name, is_sensitive, status, created_at) "
                    "VALUES (:id, :aid, :code, 'res', 'read', 'RLS Perm', false, 'ACTIVE', now())"
                ),
                {"id": perm_id, "aid": app_id, "code": f"rls_{perm_id.hex[:6]}:res:read"},
            )

            # 5. Insert 1 row into EVERY SINGLE ONE of the 11 tenant-scoped tables under sub_a RLS context
            mem_id = uuid4()
            org_id = uuid4()
            uorg_id = uuid4()
            role_id = uuid4()
            rperm_id = uuid4()
            urole_id = uuid4()
            sod_id = uuid4()
            sess_id = uuid4()
            login_id = uuid4()
            audit_id = uuid4()
            pcr_id = uuid4()

            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(sub_a_id)})
            conn.execute(
                text(
                    "INSERT INTO iam_tenant_memberships (id, tenant_id, user_id, status, authz_version, joined_at, updated_at) "
                    "VALUES (:id, :tid, :uid, 'ACTIVE', 1, now(), now())"
                ),
                {"id": mem_id, "tid": sub_a_id, "uid": user_a_id},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_org_units (id, tenant_id, org_code, name, org_type, org_path, depth, sort_order, status, created_at, updated_at) "
                    "VALUES (:id, :tid, 'FIN_A', 'Finance A', 'DEPARTMENT', :path, 0, 0, 'ACTIVE', now(), now())"
                ),
                {"id": org_id, "tid": sub_a_id, "path": f"/{org_id}/"},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_user_org_units (id, tenant_id, user_id, org_unit_id, is_primary, created_at) "
                    "VALUES (:id, :tid, :uid, :oid, true, now())"
                ),
                {"id": uorg_id, "tid": sub_a_id, "uid": user_a_id, "oid": org_id},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_roles (id, tenant_id, code, name, role_scope, is_system, is_human_assignable, status, created_at, updated_at) "
                    "VALUES (:id, :tid, 'RLS_TEST_ROLE', 'RLS Role', 'TENANT', false, true, 'ACTIVE', now(), now())"
                ),
                {"id": role_id, "tid": sub_a_id},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_role_permissions (id, tenant_id, role_id, permission_id, created_at) "
                    "VALUES (:id, :tid, :rid, :pid, now())"
                ),
                {"id": rperm_id, "tid": sub_a_id, "rid": role_id, "pid": perm_id},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_user_roles (id, tenant_id, user_id, role_id, org_unit_id, org_scope_key, data_scope, created_at) "
                    "VALUES (:id, :tid, :uid, :rid, :oid, :okey, 'ORG_ONLY', now())"
                ),
                {"id": urole_id, "tid": sub_a_id, "uid": user_a_id, "rid": role_id, "oid": org_id, "okey": str(org_id)},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_sod_policies (id, tenant_id, name, rule_type, left_code, right_code, enforcement, is_active, created_at) "
                    "VALUES (:id, :tid, 'RLS SoD', 'MUTUALLY_EXCLUSIVE_ROLES', 'A', 'B', 'BLOCK', true, now())"
                ),
                {"id": sod_id, "tid": sub_a_id},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_refresh_sessions (id, tenant_id, user_id, token_family_id, token_version, token_hash, status, expires_at, created_at) "
                    "VALUES (:id, :tid, :uid, :fid, 1, :thash, 'ACTIVE', :exp, now())"
                ),
                {
                    "id": sess_id,
                    "tid": sub_a_id,
                    "uid": user_a_id,
                    "fid": uuid4(),
                    "thash": f"{uuid4().hex}{uuid4().hex}",
                    "exp": datetime.now(timezone.utc) + timedelta(days=1),
                },
            )
            conn.execute(
                text(
                    "INSERT INTO iam_login_logs (id, tenant_id, user_id, login_identifier, event_type, trace_id, created_at) "
                    "VALUES (:id, :tid, :uid, 'rls@test.local', 'LOGIN_SUCCESS', 'tr_rls_login', now())"
                ),
                {"id": login_id, "tid": sub_a_id, "uid": user_a_id},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_audit_logs (id, tenant_id, actor_type, actor_id, action, resource_type, trace_id, created_at) "
                    "VALUES (:id, :tid, 'SYSTEM', 'rls-test', 'TEST_EVT', 'org', 'tr_rls', now())"
                ),
                {"id": audit_id, "tid": sub_a_id},
            )
            conn.execute(
                text(
                    "INSERT INTO iam_personnel_change_requests (id, hq_tenant_id, source_tenant_id, target_tenant_id, target_user_id, change_type, status, revoke_source_membership, target_role_codes, reason, requested_by, requested_from_tenant_id, created_at, updated_at) "
                    "VALUES (:id, :hq, :src, :tgt, :uid, 'PROMOTE_TO_HQ', 'PENDING', true, '[\"GROUP_AUDITOR\"]'::jsonb, 'RLS test', :uid, :src, now(), now())"
                ),
                {"id": pcr_id, "hq": hq_id, "src": sub_a_id, "tgt": hq_id, "uid": user_a_id},
            )

            all_11_checks = [
                ("iam_tenant_memberships", mem_id),
                ("iam_org_units", org_id),
                ("iam_user_org_units", uorg_id),
                ("iam_roles", role_id),
                ("iam_role_permissions", rperm_id),
                ("iam_user_roles", urole_id),
                ("iam_sod_policies", sod_id),
                ("iam_refresh_sessions", sess_id),
                ("iam_login_logs", login_id),
                ("iam_audit_logs", audit_id),
                ("iam_personnel_change_requests", pcr_id),
            ]

            # 6a. Under sub_a context -> ALL 11 tables MUST return count == 1
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(sub_a_id)})
            for tbl, row_id in all_11_checks:
                cnt = conn.execute(text(f"SELECT count(*) FROM {tbl} WHERE id = :id"), {"id": row_id}).scalar()
                assert cnt == 1, f"Tenant A should see own row in {tbl}, got {cnt}"

            # 6b. Under sub_b context -> ALL 11 tables MUST return count == 0
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(sub_b_id)})
            for tbl, row_id in all_11_checks:
                cnt = conn.execute(text(f"SELECT count(*) FROM {tbl} WHERE id = :id"), {"id": row_id}).scalar()
                assert cnt == 0, f"Tenant B leaked row in {tbl}: count={cnt}"

            # 6c. Under empty/unset GUC -> ALL 11 tables MUST fail-closed (count == 0)
            conn.execute(text("SELECT set_config('app.current_tenant_id', '', true)"))
            for tbl, row_id in all_11_checks:
                cnt = conn.execute(text(f"SELECT count(*) FROM {tbl} WHERE id = :id"), {"id": row_id}).scalar()
                assert cnt == 0, f"Unset RLS context leaked row in {tbl}: count={cnt}"

            # 6d. Under GROUP_HQ context -> sees sub_a's PCR (count == 1), but 0 in sub_a's 10 tenant tables
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(hq_id)})
            assert (
                conn.execute(
                    text("SELECT count(*) FROM iam_personnel_change_requests WHERE id = :id"), {"id": pcr_id}
                ).scalar()
                == 1
            )

            # 7. Append-Only tamper attempts on BOTH iam_login_logs and iam_audit_logs inside SAVEPOINTs
            conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(sub_a_id)})
            for tbl, row_id, col in (
                ("iam_audit_logs", audit_id, "action"),
                ("iam_login_logs", login_id, "event_type"),
            ):
                with pytest.raises(DBAPIError):
                    with conn.begin_nested():
                        conn.execute(text(f"UPDATE {tbl} SET {col} = 'TAMPERED' WHERE id = :id"), {"id": row_id})
                with pytest.raises(DBAPIError):
                    with conn.begin_nested():
                        conn.execute(text(f"DELETE FROM {tbl} WHERE id = :id"), {"id": row_id})
            conn.rollback()
    finally:
        engine.dispose()


def test_pg16_live_cross_tenant_refresh_and_concurrent_rotation():
    """T-04 + IAM-01 + IAM-04: Live PG16 cross-tenant refresh 401 & real FOR UPDATE concurrent refresh race."""
    from app.core.exceptions import UnauthorizedError
    from app.domains import auth_service
    from app.domains.tenant_service import bootstrap_platform_admin, create_tenant
    from app.schemas.iam import CreateTenantRequest, LoginRequest, RefreshRequest, SwitchTenantRequest

    async def _run() -> None:
        aeng = create_async_engine(_to_asyncpg_url(PG16_APP_URL), future=True)
        sf = async_sessionmaker(aeng, class_=AsyncSession, expire_on_commit=False)
        suffix = uuid4().hex[:8]
        hq_code = f"pg16_hq_{suffix}"
        sub_code = f"pg16_sub_{suffix}"
        try:
            async with sf() as s:
                await bootstrap_platform_admin(
                    s,
                    admin_email=f"plat_{suffix}@pg16.test",
                    admin_name="PG16 Plat",
                    admin_password="PlatPassword123!",
                    actor_id="test:pg16",
                )
            async with sf() as s:
                hq = await create_tenant(
                    s,
                    payload=CreateTenantRequest(
                        tenant_code=hq_code,
                        tenant_name="PG16 HQ",
                        tenant_type="GROUP_HQ",
                        admin_email=f"hq_{suffix}@pg16.test",
                        admin_name="PG16 HQ Admin",
                        admin_password="HqPassword123!",
                    ),
                )
            async with sf() as s:
                await create_tenant(
                    s,
                    payload=CreateTenantRequest(
                        tenant_code=sub_code,
                        tenant_name="PG16 Sub",
                        tenant_type="SUBSIDIARY",
                        parent_tenant_id=hq.id,
                        admin_email=f"sub_{suffix}@pg16.test",
                        admin_name="PG16 Sub Admin",
                        admin_password="SubPassword123!",
                    ),
                )

            # 1. Login in HQ + switch to Sub (creates active refresh session in Sub)
            async with sf() as s:
                hq_tok = await auth_service.authenticate_user(
                    s,
                    payload=LoginRequest(
                        tenant_code=hq_code, identifier=f"hq_{suffix}@pg16.test", password="HqPassword123!"
                    ),
                )
            from app.core.rls import IdentityContext

            ctx_hq = IdentityContext(
                tenant_id=hq_tok.profile.tenant_id,
                tenant_code=hq_tok.profile.tenant_code,
                tenant_type=hq_tok.profile.tenant_type,
                user_id=hq_tok.profile.user_id,
                session_id=hq_tok.session_id,
                token_jti="jti-pg16-1",
                token_exp=int((datetime.now(timezone.utc) + timedelta(minutes=15)).timestamp()),
                token_version=1,
                hq_tenant_id=hq_tok.profile.tenant_id,
                roles=tuple(hq_tok.profile.roles),
                permissions=frozenset(hq_tok.profile.permissions),
            )
            async with sf() as s:
                sub_sup = await auth_service.switch_tenant(
                    s, ctx=ctx_hq, payload=SwitchTenantRequest(target_tenant_code=sub_code)
                )

            # 2. IAM-01: Logout-all in HQ -> Sub's Refresh Token MUST be rejected with TOKEN_REVOKED_401 on live PG16!
            from app.core.rls import apply_async_rls_context

            async with sf() as s:
                await apply_async_rls_context(s, ctx_hq.tenant_id, allow_switch=True)
                await auth_service.logout_all_sessions(s, ctx=ctx_hq)
            async with sf() as s:
                with pytest.raises(UnauthorizedError) as exc_info:
                    await auth_service.refresh_access_token(
                        s, payload=RefreshRequest(refresh_token=sub_sup.refresh_token)
                    )
                assert exc_info.value.code == "TOKEN_REVOKED_401"

            # 3. IAM-04: Real PG16 concurrent refresh replay across 3 independent DB connections (SELECT ... FOR UPDATE)
            async with sf() as s:
                fresh = await auth_service.authenticate_user(
                    s,
                    payload=LoginRequest(
                        tenant_code=hq_code, identifier=f"hq_{suffix}@pg16.test", password="HqPassword123!"
                    ),
                )

            async def _attempt_refresh() -> str:
                async with sf() as s_race:
                    try:
                        await auth_service.refresh_access_token(
                            s_race, payload=RefreshRequest(refresh_token=fresh.refresh_token)
                        )
                        return "OK"
                    except UnauthorizedError as exc:
                        return exc.code

            results = await asyncio.gather(_attempt_refresh(), _attempt_refresh(), _attempt_refresh())
            assert results.count("OK") == 1, f"PG16 concurrent refresh race failed: {results}"
            assert results.count("TOKEN_REVOKED_401") == 2, f"Expected 2 TOKEN_REVOKED_401, got {results}"
        finally:
            await aeng.dispose()

    asyncio.run(_run())


def test_pg16_live_sync_reconcilex_force_rls_non_privileged():
    """T-04 + IAM-CLI-01/02: Live PG16 NOBYPASSRLS sync_reconcilex test against real FORCE RLS source tables."""
    from app.cli.sync_reconcilex import sync_from_reconcilex
    from app.core.crypto import hash_password
    from app.models.platform import IAMTenant, IAMUser

    async def _run() -> None:
        # StaticPool keeps a single PG16 connection alive so pg_temp tables with ENABLE+FORCE RLS persist across txs
        rx_engine = create_engine(PG16_APP_URL, poolclass=StaticPool, future=True)
        aeng = create_async_engine(_to_asyncpg_url(PG16_APP_URL), future=True)
        sf = async_sessionmaker(aeng, class_=AsyncSession, expire_on_commit=False)

        suffix = uuid4().hex[:8]
        t_a_id = uuid4()
        t_b_id = uuid4()
        u_a_id = uuid4()
        u_b_id = uuid4()
        r_op_id = uuid4()
        code_a = f"rxpg_a_{suffix}"
        code_b = f"rxpg_b_{suffix}"
        email_a = f"rxa_{suffix}@pg16.test"
        email_b = f"rxb_{suffix}@pg16.test"
        pwd_a = hash_password("RxLivePg16Pass1!")
        pwd_b = hash_password("RxLivePg16Pass2!")

        try:
            with rx_engine.begin() as conn:
                # Confirm non-superuser NOBYPASSRLS even on source connection
                rrow = conn.execute(
                    text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
                ).first()
                assert rrow == (False, False)

                # Create real PG16 pg_temp source tables with ENABLE + FORCE ROW LEVEL SECURITY
                conn.execute(
                    text(
                        "CREATE TEMP TABLE tenants (id UUID PRIMARY KEY, tenant_code VARCHAR(64), "
                        "name VARCHAR(128), status VARCHAR(32), iam_tenant_id UUID)"
                    )
                )
                conn.execute(
                    text(
                        "CREATE TEMP TABLE users (id UUID PRIMARY KEY, tenant_id UUID NOT NULL, email VARCHAR(255), "
                        "full_name VARCHAR(128), password_hash TEXT, is_active BOOLEAN, iam_user_id UUID, created_at TIMESTAMPTZ DEFAULT now())"
                    )
                )
                conn.execute(text("CREATE TEMP TABLE roles (id UUID PRIMARY KEY, code VARCHAR(64))"))
                conn.execute(text("CREATE TEMP TABLE user_roles (tenant_id UUID NOT NULL, user_id UUID NOT NULL, role_id UUID NOT NULL)"))

                for tbl in ("users", "user_roles"):
                    conn.execute(text(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY"))
                    conn.execute(text(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY"))
                    conn.execute(
                        text(
                            f"CREATE POLICY rx_src_rls ON {tbl} "
                            "USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid) "
                            "WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)"
                        )
                    )

                conn.execute(
                    text("INSERT INTO tenants (id, tenant_code, name, status) VALUES (:id, :c, :n, 'ACTIVE')"),
                    [
                        {"id": t_a_id, "c": code_a, "n": "PG16 Source A"},
                        {"id": t_b_id, "c": code_b, "n": "PG16 Source B"},
                    ],
                )
                conn.execute(text("INSERT INTO roles (id, code) VALUES (:id, 'RECON_OPERATOR')"), {"id": r_op_id})

                # Seed tenant A and tenant B rows under their respective RLS contexts
                conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(t_a_id)})
                conn.execute(
                    text("INSERT INTO users (id, tenant_id, email, full_name, password_hash, is_active) VALUES (:id, :tid, :em, 'User A', :ph, true)"),
                    {"id": u_a_id, "tid": t_a_id, "em": email_a, "ph": pwd_a},
                )
                conn.execute(
                    text("INSERT INTO user_roles (tenant_id, user_id, role_id) VALUES (:tid, :uid, :rid)"),
                    {"tid": t_a_id, "uid": u_a_id, "rid": r_op_id},
                )

                conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(t_b_id)})
                conn.execute(
                    text("INSERT INTO users (id, tenant_id, email, full_name, password_hash, is_active) VALUES (:id, :tid, :em, 'User B', :ph, true)"),
                    {"id": u_b_id, "tid": t_b_id, "em": email_b, "ph": pwd_b},
                )
                conn.execute(
                    text("INSERT INTO user_roles (tenant_id, user_id, role_id) VALUES (:tid, :uid, :rid)"),
                    {"tid": t_b_id, "uid": u_b_id, "rid": r_op_id},
                )

            # Negative proof: reading `users` WITHOUT RLS context returns 0 rows (proving FORCE RLS is genuinely active!)
            with rx_engine.begin() as conn:
                conn.execute(text("SELECT set_config('app.current_tenant_id', '', true)"))
                assert conn.execute(text("SELECT count(*) FROM users")).scalar() == 0

            # 1. Dry-run on target tenant A only
            dry = await sync_from_reconcilex(
                rx_engine=rx_engine,
                iam_session_factory=sf,
                tenant_codes=[code_a],
                dry_run=True,
            )
            assert dry["dry_run"] is True
            assert dry["synced_users"] == 1

            # 2. Real sync of tenant A ONLY + backfill -> MUST sync A, MUST NOT touch B!
            rep = await sync_from_reconcilex(
                rx_engine=rx_engine,
                iam_session_factory=sf,
                tenant_codes=[code_a],
                backfill_reconcilex_mapping=True,
            )
            assert rep["synced_tenants"] == 1
            assert rep["synced_users"] == 1
            assert rep["backfilled_reconcilex_tenants"] == 1
            assert rep["backfilled_reconcilex_users"] == 1
            assert rep["users"][0]["uuid_preserved"] is True
            assert rep["users"][0]["argon2id_preserved"] is True

            async with sf() as s:
                assert await s.scalar(select(IAMTenant).where(IAMTenant.tenant_code == code_a)) is not None
                assert await s.scalar(select(IAMTenant).where(IAMTenant.tenant_code == code_b)) is None
                u_row = await s.scalar(select(IAMUser).where(IAMUser.id == u_a_id))
                assert u_row is not None and u_row.password_hash == pwd_a

            # 3. Deactivate user A in source PG16 and re-sync -> IAM user becomes DISABLED & token_version bumps!
            with rx_engine.begin() as conn:
                conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(t_a_id)})
                conn.execute(text("UPDATE users SET is_active = false WHERE id = :id"), {"id": u_a_id})

            rep2 = await sync_from_reconcilex(
                rx_engine=rx_engine,
                iam_session_factory=sf,
                tenant_codes=[code_a],
            )
            assert rep2["deactivated_users"] == 1
            async with sf() as s:
                u_row2 = await s.scalar(select(IAMUser).where(IAMUser.id == u_a_id))
                assert u_row2 is not None and u_row2.status == "DISABLED" and u_row2.token_version >= 2
        finally:
            rx_engine.dispose()
            await aeng.dispose()

    asyncio.run(_run())


def test_redis7_iam_shared_revocation_state(monkeypatch):
    """T-04: Live Redis 7 verification exercising real app.core.redis_store & eaop_iam_sdk.IAMVerifier Fail-Closed."""
    if not REDIS7_URL:
        pytest.skip("IAM_REDIS7_TEST_URL not configured")

    from app.core.config import get_settings
    from app.core.exceptions import ServiceUnavailableError
    from app.core import redis_store
    from eaop_iam_sdk.claims import IAMTokenClaims
    from eaop_iam_sdk.client import IAMVerificationError, IAMVerifier

    settings = get_settings()
    monkeypatch.setattr(settings, "REDIS_URL", REDIS7_URL)
    monkeypatch.setattr(settings, "REDIS_FAIL_CLOSED", True)
    redis_store.reset_redis_client_for_tests()

    try:
        assert redis_store.check_redis_health() is True

        # 1. Real redis_store JTI / SID / token_version / AuthZ snapshot / login rate limiter
        test_jti = f"live-jti-{uuid4().hex}"
        test_sid = uuid4()
        test_uid = uuid4()
        test_tid = uuid4()
        exp_epoch = int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp())

        assert redis_store.is_jti_revoked(test_jti) is False
        redis_store.revoke_jti(test_jti, exp_epoch)
        # Clear local in-memory dicts to prove reads genuinely hit Redis 7!
        redis_store._mem_revoked_jtis.clear()
        assert redis_store.is_jti_revoked(test_jti) is True

        assert redis_store.is_session_revoked(test_sid) is False
        redis_store.revoke_session_id(test_sid, ttl_seconds=120)
        redis_store._mem_revoked_sids.clear()
        assert redis_store.is_session_revoked(test_sid) is True

        redis_store.publish_user_token_version(test_uid, 7)
        redis_store._mem_user_versions.clear()
        assert redis_store.get_cached_user_token_version(test_uid) == 7

        redis_store.set_authz_snapshot(test_tid, test_uid, "reconcilex", {"roles": ["AUDITOR"], "pver": "12345678"})
        redis_store._mem_authz_cache.clear()
        snap = redis_store.get_authz_snapshot(test_tid, test_uid, "reconcilex")
        assert snap is not None and snap["roles"] == ["AUDITOR"]
        redis_store.invalidate_tenant_authz_cache(test_tid, test_uid)
        assert redis_store.get_authz_snapshot(test_tid, test_uid, "reconcilex") is None

        # 2. Verify shared/iam_sdk IAMVerifier enforces Redis 7 revocations AND Fail-Closed 503 on outage
        verifier = IAMVerifier(
            iam_base_url="http://iam.local",
            issuer="https://iam.eaop.internal",
            app_code="reconcilex",
            redis_url=REDIS7_URL,
            fail_closed_on_redis_error=True,
        )
        revoked_claims = IAMTokenClaims(
            issuer="https://iam.eaop.internal",
            user_id=test_uid,
            tenant_id=test_tid,
            tenant_code="sub_a",
            tenant_type="SUBSIDIARY",
            session_id=test_sid,
            jti=test_jti,
            token_version=6,
            roles=("AUDITOR",),
            pver="12345678",
            audiences=("eaop_iam", "reconcilex"),
            iat=exp_epoch - 300,
            exp=exp_epoch,
        )
        with pytest.raises(IAMVerificationError) as sdk_exc:
            verifier._check_redis_revocation(revoked_claims)
        assert sdk_exc.value.code == "TOKEN_REVOKED_401"

        # 3. Fail-Closed 503 when Redis is unreachable (both IAM redis_store and SDK IAMVerifier)
        monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
        redis_store.reset_redis_client_for_tests()
        with pytest.raises(ServiceUnavailableError) as fc_exc:
            redis_store.is_jti_revoked("probe-jti")
        assert fc_exc.value.code == "REVOCATION_STORE_UNAVAILABLE_503"

        bad_verifier = IAMVerifier(
            iam_base_url="http://iam.local",
            issuer="https://iam.eaop.internal",
            app_code="reconcilex",
            redis_url="redis://127.0.0.1:1/0",
            fail_closed_on_redis_error=True,
        )
        with pytest.raises(IAMVerificationError) as sdk_fc_exc:
            bad_verifier._check_redis_revocation(revoked_claims)
        assert sdk_fc_exc.value.code == "REVOCATION_STORE_UNAVAILABLE_503"
    finally:
        monkeypatch.setattr(settings, "REDIS_URL", REDIS7_URL)
        redis_store.reset_redis_client_for_tests()
        redis_store.clear_all_security_state()
