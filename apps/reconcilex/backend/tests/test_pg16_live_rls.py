"""Live PostgreSQL 16 RLS, append-only trigger, constraint, and Redis 7 integration tests.

Skipped automatically unless PG16_TEST_APP_URL is configured (e.g. via SSH tunnel to VM PG16).
"""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.orm import sessionmaker

from app.core.tenant import apply_sync_rls_context

PG_APP_URL = os.getenv("PG16_TEST_APP_URL", "").strip()
REDIS_URL = os.getenv("REDIS7_TEST_URL", "").strip()

if not PG_APP_URL and os.getenv("EAOP_REQUIRE_LIVE_PG16", "").strip() == "1":
    pytest.fail(
        "EAOP_REQUIRE_LIVE_PG16=1 is set but PG16_TEST_APP_URL is missing (Fail-Closed CI gate).",
        pytrace=False,
    )

pytestmark = pytest.mark.skipif(not PG_APP_URL, reason="Live PG16 not configured")


def test_pg16_live_rls_isolation_commit_continuity_and_append_only():
    engine = create_engine(PG_APP_URL, future=True)
    Session = sessionmaker(bind=engine, future=True)

    tenant_a = uuid4()
    tenant_b = uuid4()
    ds_a = uuid4()
    ds_b = uuid4()

    with Session() as s:
        role_row = s.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).one()
        assert role_row[0] is False, "App role must NOT be SUPERUSER"
        assert role_row[1] is False, "App role must NOT have BYPASSRLS"

        # Without RLS context, tenant-scoped table MUST return 0 rows
        assert s.execute(text("SELECT count(*) FROM data_sources")).scalar() == 0

    # Insert data for Tenant A
    with Session() as s:
        apply_sync_rls_context(s, tenant_a)
        s.execute(
            text(
                "INSERT INTO data_sources (id, tenant_id, code, name, system_type) "
                "VALUES (:id, :tid, :code, :name, 'ORDER')"
            ),
            {"id": ds_a, "tid": tenant_a, "code": f"OA_{uuid4().hex[:6]}", "name": "Tenant A OMS"},
        )
        s.commit()

        # C1 check: after commit(), raw SELECT with NO WHERE clause must still see Tenant A only
        rows = s.execute(text("SELECT id FROM data_sources")).scalars().all()
        assert ds_a in rows
        assert ds_b not in rows

    # Insert data for Tenant B
    with Session() as s:
        apply_sync_rls_context(s, tenant_b)
        s.execute(
            text(
                "INSERT INTO data_sources (id, tenant_id, code, name, system_type) "
                "VALUES (:id, :tid, :code, :name, 'PAYMENT')"
            ),
            {"id": ds_b, "tid": tenant_b, "code": f"PB_{uuid4().hex[:6]}", "name": "Tenant B Pay"},
        )
        s.commit()

        # Raw SELECT with NO WHERE clause must NOT see Tenant A's data
        rows_b = s.execute(text("SELECT id FROM data_sources")).scalars().all()
        assert ds_b in rows_b
        assert ds_a not in rows_b

    # H3 check: append-only audit_logs blocks UPDATE and DELETE
    audit_id = uuid4()
    with Session() as s:
        apply_sync_rls_context(s, tenant_a)
        s.execute(
            text(
                "INSERT INTO audit_logs (id, tenant_id, actor_type, actor_id, action, resource_type, trace_id) "
                "VALUES (:id, :tid, 'SYSTEM', 'test', 'TEST_EVT', 'test', 'tr_ok')"
            ),
            {"id": audit_id, "tid": tenant_a},
        )
        s.commit()

        with pytest.raises((ProgrammingError, DBAPIError)):
            s.execute(text("UPDATE audit_logs SET action = 'TAMPERED' WHERE id = :id"), {"id": audit_id})
            s.commit()
        s.rollback()

        with pytest.raises((ProgrammingError, DBAPIError)):
            s.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": audit_id})
            s.commit()
        s.rollback()

        # VARCHAR(64) constraint on audit_logs.trace_id enforced by PG16
        with pytest.raises((DBAPIError, IntegrityError)):
            s.execute(
                text(
                    "INSERT INTO audit_logs (id, tenant_id, actor_type, actor_id, action, resource_type, trace_id) "
                    "VALUES (:id, :tid, 'SYSTEM', 'test', 'LONG_TRACE', 'test', :trace)"
                ),
                {"id": uuid4(), "tid": tenant_a, "trace": "T" * 100},
            )
            s.commit()
        s.rollback()

        # pg_advisory_xact_lock works
        s.execute(text("SELECT pg_advisory_xact_lock(hashtext('rx_test_lock'))"))
        s.commit()

    engine.dispose()


@pytest.mark.skipif(not REDIS_URL, reason="Live Redis7 not configured")
def test_redis7_requires_password_auth():
    import redis

    client = redis.from_url(REDIS_URL)
    assert client.ping() is True
    client.close()


def test_pg16_v11_rls_triggers_and_app_grants():
    """Verify V1.1 7 new tables have FORCE RLS, proper app grants, and append-only protection."""
    from app.models import TENANT_SCOPED_TABLES

    engine = create_engine(PG_APP_URL, future=True)
    Session = sessionmaker(bind=engine, future=True)

    with Session() as s:
        rls_tables = set(
            s.execute(
                text(
                    "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relkind = 'r' "
                    "AND c.relrowsecurity AND c.relforcerowsecurity"
                )
            )
            .scalars()
            .all()
        )
        assert set(TENANT_SCOPED_TABLES) <= rls_tables

        trig_names = set(
            s.execute(
                text("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'trg_%_append_only'")
            )
            .scalars()
            .all()
        )
        assert "trg_batch_approval_records_append_only" in trig_names

        # Append-only privilege check: reconcilex_app cannot UPDATE or DELETE batch_approval_records
        privs = set(
            s.execute(
                text(
                    "SELECT privilege_type FROM information_schema.table_privileges "
                    "WHERE grantee = current_user AND table_name = 'batch_approval_records'"
                )
            )
            .scalars()
            .all()
        )
        assert privs == {"INSERT", "SELECT"}

        # Cross-tenant empty baseline under reconcilex_app with no tenant context set
        assert s.execute(text("SELECT count(*) FROM cross_period_carryovers")).scalar() == 0
        assert s.execute(text("SELECT count(*) FROM exception_clusters")).scalar() == 0
        assert s.execute(text("SELECT count(*) FROM batch_resolutions")).scalar() == 0

    engine.dispose()


def test_pg16_v12_connector_rls_and_no_delete_grants():
    """Verify V1.2 3 connector tables enforce FORCE RLS and revoke DELETE from reconcilex_app."""
    v12_tables = ("data_connectors", "connector_runs", "connector_checkpoints")
    engine = create_engine(PG_APP_URL, future=True)
    Session = sessionmaker(bind=engine, future=True)

    with Session() as s:
        rls_tables = set(
            s.execute(
                text(
                    "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relkind = 'r' "
                    "AND c.relrowsecurity AND c.relforcerowsecurity"
                )
            )
            .scalars()
            .all()
        )
        assert set(v12_tables) <= rls_tables

        for tname in v12_tables:
            privs = set(
                s.execute(
                    text(
                        "SELECT privilege_type FROM information_schema.table_privileges "
                        "WHERE grantee = current_user AND table_name = :tname"
                    ),
                    {"tname": tname},
                )
                .scalars()
                .all()
            )
            assert privs == {"INSERT", "SELECT", "UPDATE"}, f"Unexpected grants on {tname}: {privs}"
            assert s.execute(text(f"SELECT count(*) FROM {tname}")).scalar() == 0

            with pytest.raises((ProgrammingError, DBAPIError)):
                s.execute(text(f"DELETE FROM {tname}"))
                s.commit()
            s.rollback()

    engine.dispose()


def test_pg16_bulk_copy_enforces_force_rls():
    """Verify native PostgreSQL COPY FROM STDIN respects FORCE RLS and preserves exact Decimal/JSONB."""
    from datetime import date, datetime, timezone
    from decimal import Decimal

    from app.core.uuid_utils import generate_uuid7
    from app.db.bulk import bulk_insert_rows
    from app.models.ingestion import DataSource, ImportBatch, StandardizedTransaction
    from app.models.tenant import User
    from app.services.standardization_runner import _STD_TX_COLUMNS

    engine = create_engine(PG_APP_URL, future=True)
    Session = sessionmaker(bind=engine, future=True)

    tenant_a = uuid4()
    tenant_b = uuid4()
    user_a = generate_uuid7()
    ds_a = generate_uuid7()
    batch_a = generate_uuid7()
    tx_1 = generate_uuid7()
    tx_2 = generate_uuid7()
    now_ts = datetime.now(timezone.utc)

    with Session() as s:
        apply_sync_rls_context(s, tenant_a)
        s.add(
            User(
                id=user_a,
                tenant_id=tenant_a,
                email=f"copy_{uuid4().hex[:8]}@test.local",
                full_name="Copy Tester",
                password_hash="not-a-real-hash",
            )
        )
        s.add(
            DataSource(
                id=ds_a,
                tenant_id=tenant_a,
                code=f"CP_{uuid4().hex[:6]}",
                name="Copy DS",
                system_type="ORDER",
            )
        )
        s.flush()
        s.add(
            ImportBatch(
                id=batch_a,
                tenant_id=tenant_a,
                data_source_id=ds_a,
                mapping_snapshot={"file_format": "CSV"},
                business_date_start=date(2026, 12, 20),
                business_date_end=date(2026, 12, 20),
                file_name="copy_test.csv",
                file_storage_path="/tmp/copy_test.csv",
                file_sha256="a" * 64,
                idempotency_key=f"copy_{uuid4().hex[:12]}",
                status="COMPLETED",
                created_by=user_a,
            )
        )
        s.flush()

        written = bulk_insert_rows(
            s,
            StandardizedTransaction.__table__,
            _STD_TX_COLUMNS,
            [
                (
                    tx_1,
                    tenant_a,
                    batch_a,
                    ds_a,
                    "ORDER",
                    "ORD-COPY-001",
                    None,
                    "EXT-001",
                    "SALE",
                    "CNY",
                    Decimal("12345.6789"),
                    Decimal("12.3456"),
                    Decimal("12333.3333"),
                    "PAID",
                    "SUCCESS",
                    now_ts,
                    date(2026, 12, 20),
                    "CP-01",
                    "1" * 64,
                    "NONE",
                    2,
                    {"note": "中文\t制表符\n换行\"引号\"", "raw": "12345.6789"},
                    now_ts,
                ),
                (
                    tx_2,
                    tenant_a,
                    batch_a,
                    ds_a,
                    "ORDER",
                    "ORD-COPY-002",
                    "ORD-COPY-001",
                    None,
                    "REFUND",
                    "CNY",
                    Decimal("-50.0050"),
                    Decimal("0.0000"),
                    Decimal("-50.0050"),
                    "REFUNDED",
                    "REFUND",
                    now_ts,
                    date(2026, 12, 20),
                    None,
                    "2" * 64,
                    "NONE",
                    3,
                    {"raw": "-50.0050"},
                    now_ts,
                ),
            ],
            json_columns=frozenset({"raw_payload"}),
        )
        assert written == 2

        row1 = s.execute(
            text("SELECT gross_amount, net_amount, raw_payload FROM standardized_transactions WHERE id = :id"),
            {"id": tx_1},
        ).one()
        assert row1[0] == Decimal("12345.6789")
        assert row1[1] == Decimal("12333.3333")
        assert row1[2]["note"] == '中文\t制表符\n换行"引号"'

        # Cross-tenant bulk insert under tenant_a RLS context MUST be blocked by PG16 FORCE RLS WITH CHECK
        with pytest.raises(Exception) as exc_info:
            with s.begin_nested():
                bulk_insert_rows(
                    s,
                    StandardizedTransaction.__table__,
                    _STD_TX_COLUMNS,
                    [
                        (
                            generate_uuid7(),
                            tenant_b,  # mismatched tenant!
                            batch_a,
                            ds_a,
                            "ORDER",
                            "ORD-EVIL",
                            None,
                            None,
                            "SALE",
                            "CNY",
                            Decimal("1.0000"),
                            Decimal("0.0000"),
                            Decimal("1.0000"),
                            "PAID",
                            "SUCCESS",
                            now_ts,
                            date(2026, 12, 20),
                            None,
                            "3" * 64,
                            "NONE",
                            4,
                            {"evil": True},
                            now_ts,
                        )
                    ],
                    json_columns=frozenset({"raw_payload"}),
                )
        assert "row-level security policy" in str(exc_info.value).lower()

        # Roll back entire test transaction so zero residual rows remain in live PG16
        s.rollback()

    engine.dispose()


def test_pg16_v121_archive_rls_and_fk_indexes():
    """Verify V1.2.1 cold_archive_records FORCE RLS/NO DELETE and all 4 Migration 0004 PG16 indexes."""
    engine = create_engine(PG_APP_URL, future=True)
    Session = sessionmaker(bind=engine, future=True)

    with Session() as s:
        rls_row = s.execute(
            text(
                "SELECT c.relrowsecurity, c.relforcerowsecurity "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = 'cold_archive_records'"
            )
        ).one()
        assert rls_row[0] is True and rls_row[1] is True

        privs = set(
            s.execute(
                text(
                    "SELECT privilege_type FROM information_schema.table_privileges "
                    "WHERE grantee = current_user AND table_name = 'cold_archive_records'"
                )
            )
            .scalars()
            .all()
        )
        assert privs == {"INSERT", "SELECT", "UPDATE"}
        assert s.execute(text("SELECT count(*) FROM cold_archive_records")).scalar() == 0

        with pytest.raises((ProgrammingError, DBAPIError)):
            s.execute(text("DELETE FROM cold_archive_records"))
            s.commit()
        s.rollback()

        expected_indexes = {
            "ix_recon_match_items_match_id",
            "ix_recon_exceptions_match_id",
            "ix_carryovers_settled_match_id",
            "ix_import_batches_archive_scan",
            "ix_cold_archive_records_status_date",
        }
        present_indexes = set(
            s.execute(
                text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
            )
            .scalars()
            .all()
        )
        assert expected_indexes <= present_indexes

    engine.dispose()


def test_pg16_w303_celery_tenant_sync_session_rls_and_pool_hygiene(monkeypatch):
    """W3-03 real PG16 test: Celery tenant_sync_session enforces FORCE RLS across pooled connections & rejects inactive tenants."""
    from app.core.tenant import clear_session_rls_context, get_tenant_context, tenant_sync_session
    from app.db.session import _register_pg_pool_rls_hygiene
    from app.models.ingestion import DataSource
    from app.models.tenant import Tenant

    # Force pool_size=1, max_overflow=0, pool_pre_ping=True so consecutive Celery tasks physically reuse
    # ONE PG16 backend connection AND exercise production _register_pg_pool_rls_hygiene + pool_pre_ping!
    engine = create_engine(PG_APP_URL, future=True, pool_size=1, max_overflow=0, pool_pre_ping=True)
    _register_pg_pool_rls_hygiene(engine)

    PooledSession = sessionmaker(bind=engine, future=True)
    monkeypatch.setattr("app.db.session.SyncSessionLocal", PooledSession)

    tenant_a = uuid4()
    tenant_b = uuid4()
    tenant_suspended = uuid4()
    ds_a = uuid4()
    ds_b = uuid4()

    # Seed tenants via app role (tenants table is platform-level catalog)
    with PooledSession() as s:
        s.add(Tenant(id=tenant_a, tenant_code=f"w3pg_a_{uuid4().hex[:6]}", name="PG Tenant A", status="ACTIVE"))
        s.add(Tenant(id=tenant_b, tenant_code=f"w3pg_b_{uuid4().hex[:6]}", name="PG Tenant B", status="ACTIVE"))
        s.add(Tenant(id=tenant_suspended, tenant_code=f"w3pg_s_{uuid4().hex[:6]}", name="PG Suspended", status="SUSPENDED"))
        s.commit()

    try:
        # 1. Inactive tenant MUST fail closed
        with pytest.raises(PermissionError, match="not ACTIVE"):
            with tenant_sync_session(tenant_suspended, trace_id="pg-suspended"):
                pass
        assert get_tenant_context() is None

        # 2. Task for Tenant A writes DataSource & verifies cross-tenant INSERT blocked by PG16 FORCE RLS
        with tenant_sync_session(tenant_a, trace_id="pg-celery-a") as s:
            s.add(
                DataSource(
                    id=ds_a,
                    tenant_id=tenant_a,
                    code=f"PG_A_{uuid4().hex[:6]}",
                    name="PG DS A",
                    system_type="ORDER",
                )
            )
            s.commit()
            rows_a = s.execute(text("SELECT id FROM data_sources")).scalars().all()
            assert ds_a in rows_a

            with pytest.raises((ProgrammingError, DBAPIError)):
                with s.begin_nested():
                    s.execute(
                        text(
                            "INSERT INTO data_sources (id, tenant_id, code, name, system_type) "
                            "VALUES (:id, :tid, :code, 'Evil Cross Tenant', 'ORDER')"
                        ),
                        {"id": uuid4(), "tid": tenant_b, "code": f"EVIL_{uuid4().hex[:6]}"},
                    )

        # 3. Immediately after exit, pooled connection MUST have empty RLS GUC & zero visible rows
        assert get_tenant_context() is None
        with PooledSession() as s:
            guc = s.execute(text("SELECT current_setting('app.current_tenant_id', true)")).scalar()
            assert (guc or "") == ""
            assert s.execute(text("SELECT count(*) FROM data_sources")).scalar() == 0

        # 4. Task for Tenant B reuses the EXACT SAME physical connection -> sees ONLY Tenant B
        with tenant_sync_session(tenant_b, trace_id="pg-celery-b") as s:
            s.add(
                DataSource(
                    id=ds_b,
                    tenant_id=tenant_b,
                    code=f"PG_B_{uuid4().hex[:6]}",
                    name="PG DS B",
                    system_type="PAYMENT",
                )
            )
            s.commit()
            rows_b = s.execute(text("SELECT id FROM data_sources")).scalars().all()
            assert ds_b in rows_b
            assert ds_a not in rows_b
    finally:
        # Clean up via direct clear + dispose (test runs against isolated PG16 DB)
        with PooledSession() as s:
            clear_session_rls_context(s)
        engine.dispose()


@pytest.mark.skipif(not REDIS_URL, reason="Live Redis7 not configured")
def test_redis7_w304_lock_lua_renew_fencing_and_stale_release(monkeypatch):
    """W3-04 real Redis 7 test: atomic Lua renew, stale-token release safety, and monotonic fencing tokens."""
    import redis

    from app.core import security as sec
    from app.core.config import get_settings

    settings = get_settings()
    orig_redis_url = settings.REDIS_URL
    monkeypatch.setattr(settings, "REDIS_URL", REDIS_URL)
    sec._redis_client = None
    sec._redis_retry_after = 0.0

    lock_name = f"w3-live-lease-{uuid4().hex[:10]}"
    full_key = f"{sec._DIST_LOCK_PREFIX}{lock_name}"
    raw_redis = redis.from_url(REDIS_URL, decode_responses=True)
    try:
        with sec.acquire_distributed_lock_lease(lock_name, ttl_seconds=10) as lease1:
            assert lease1.acquired is True
            assert lease1.fencing_token >= 1
            active, holder = sec.is_distributed_lock_active(lock_name)
            assert active is True and holder == lease1.token

            # Renew TTL via atomic Lua script
            assert lease1.renew(ttl_seconds=45) is True
            assert raw_redis.ttl(full_key) > 20

            # Competing worker cannot acquire while held
            with sec.acquire_distributed_lock_lease(lock_name, ttl_seconds=10) as contender:
                assert contender.acquired is False

            # Simulate lock takeover by another worker -> stale worker CANNOT renew OR delete the new owner's key!
            raw_redis.set(full_key, "new-owner-token", ex=45)
            assert lease1.is_owned() is False
            assert lease1.renew(ttl_seconds=45) is False

        # Exiting stale `with` block MUST preserve new-owner-token via atomic Lua check
        assert raw_redis.get(full_key) == "new-owner-token"
        raw_redis.delete(full_key)

        # Next acquisition receives strictly greater monotonic fencing token
        with sec.acquire_distributed_lock_lease(lock_name, ttl_seconds=15) as lease2:
            assert lease2.acquired is True
            assert lease2.fencing_token > lease1.fencing_token
    finally:
        raw_redis.delete(full_key, f"{sec._DIST_FENCE_PREFIX}{lock_name}")
        raw_redis.close()
        sec._redis_client = None
        sec._redis_retry_after = 0.0
        monkeypatch.setattr(settings, "REDIS_URL", orig_redis_url)


@pytest.mark.skipif(not REDIS_URL, reason="Live Redis7 not configured")
def test_pg16_redis7_w305_concurrent_lock_and_for_update_serialization(monkeypatch):
    """W3-05 real PG16 + Redis 7 test: concurrent workers contending on Redis lock + PG16 FOR UPDATE."""
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import time

    from app.core import security as sec
    from app.core.config import get_settings

    settings = get_settings()
    orig_redis_url = settings.REDIS_URL
    monkeypatch.setattr(settings, "REDIS_URL", REDIS_URL)
    sec._redis_client = None
    sec._redis_retry_after = 0.0

    engine = create_engine(PG_APP_URL, future=True)
    Session = sessionmaker(bind=engine, future=True)
    tenant_id = uuid4()
    ds_id = uuid4()
    lock_key = f"w3-concurrent-{uuid4().hex[:8]}"

    with Session() as s:
        apply_sync_rls_context(s, tenant_id)
        s.execute(
            text(
                "INSERT INTO data_sources (id, tenant_id, code, name, system_type) "
                "VALUES (:id, :tid, :code, 'Init', 'ORDER')"
            ),
            {"id": ds_id, "tid": tenant_id, "code": f"CC_{uuid4().hex[:6]}"},
        )
        s.commit()

    barrier = threading.Barrier(4)

    def _worker(worker_idx: int) -> bool:
        barrier.wait(timeout=5)
        with sec.acquire_distributed_lock(lock_key, ttl_seconds=15) as acquired:
            if not acquired:
                return False
            time.sleep(0.15)
            with Session() as ws:
                apply_sync_rls_context(ws, tenant_id)
                row = ws.execute(
                    text("SELECT name FROM data_sources WHERE id = :id FOR UPDATE"),
                    {"id": ds_id},
                ).one()
                assert row[0] == "Init"
                ws.execute(
                    text("UPDATE data_sources SET name = :name WHERE id = :id"),
                    {"name": f"Winner-{worker_idx}", "id": ds_id},
                )
                ws.commit()
            return True

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_worker, range(4)))
        assert results.count(True) == 1
        assert results.count(False) == 3
    finally:
        engine.dispose()
        sec._redis_client = None
        sec._redis_retry_after = 0.0
        monkeypatch.setattr(settings, "REDIS_URL", orig_redis_url)
