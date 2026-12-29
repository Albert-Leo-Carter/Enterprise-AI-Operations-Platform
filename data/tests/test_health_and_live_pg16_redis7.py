"""Health readiness tests & Live PG16 (NOBYPASSRLS FORCE RLS + HQ Read-Only + Append-Only) + Live Redis 7 Fail-Closed gates."""

from __future__ import annotations

from decimal import Decimal
import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import clear_settings_cache
from app.core.errors import ConflictError, ServiceUnavailableError
from app.core.redis_coordinator import DataRedisCoordinator
from app.core.rls import bind_rls_context
from governance.models import GovernanceAuditEvent
from metadata.models import DataAsset
from quality.models import QualityRunLog

LIVE_PG16_URL = os.environ.get("DATA_PG16_TEST_APP_URL", "").strip()
LIVE_REDIS7_URL = os.environ.get("DATA_REDIS7_TEST_URL", "").strip()
REQUIRE_LIVE_PG16 = os.environ.get("EAOP_REQUIRE_LIVE_PG16", "0") == "1"


@pytest.mark.asyncio
async def test_health_live_ready_and_prometheus_metrics(data_env, monkeypatch):
    client = data_env["client"]

    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.json()["service"] == "eaop-data-platform-api"

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["database"] == "ok"
    assert ready.json()["analytics_backend"] == "duckdb"

    # When HEALTH_REQUIRE_REDIS=true and Redis is not configured -> MUST return 503
    monkeypatch.setenv("HEALTH_REQUIRE_REDIS", "true")
    monkeypatch.setenv("REDIS_URL", "")
    clear_settings_cache()
    degraded = await client.get("/health/ready")
    assert degraded.status_code == 503
    assert degraded.json()["status"] == "degraded"

    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert "eaop_data_" in metrics.text


@pytest.mark.asyncio
async def test_redis_coordinator_prefix_and_fail_closed_unit():
    # Invalid prefix rejected immediately
    with pytest.raises(ValueError, match="eaop:data:"):
        DataRedisCoordinator(redis_url="", key_prefix="wrong:prefix:")

    # Unreachable Redis MUST fail-closed with 503 ServiceUnavailableError by default
    bad_coord = DataRedisCoordinator(
        redis_url="redis://127.0.0.1:1/5",
        key_prefix="eaop:data:",
        fail_closed_on_redis_error=True,
    )
    try:
        with pytest.raises(ServiceUnavailableError):
            await bad_coord.acquire_sync_lease(tenant_id=uuid4(), connector_id=uuid4())
    finally:
        await bad_coord.reset_connection()


@pytest.mark.asyncio
async def test_live_pg16_force_rls_hq_scope_and_append_only():
    if not LIVE_PG16_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but DATA_PG16_TEST_APP_URL is unset")
        pytest.skip("Live PG16 not configured (set DATA_PG16_TEST_APP_URL to run)")

    engine = create_async_engine(LIVE_PG16_URL, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with session_factory() as session:
            # 1. Verify non-superuser NOBYPASSRLS role
            role_row = (
                await session.execute(
                    text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
                )
            ).one()
            assert role_row[0] is False, "App role must NOT be superuser"
            assert role_row[1] is False, "App role must be NOBYPASSRLS"

            # 2. Verify Alembic version in eaop_data
            ver = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            assert ver == "0001_init_data_platform"

            # 3. Verify all 13 tables enforce FORCE ROW LEVEL SECURITY
            rls_rows = (
                await session.execute(
                    text(
                        """
                        SELECT relname, relrowsecurity, relforcerowsecurity
                        FROM pg_class
                        WHERE relname IN (
                            'data_connectors', 'data_sync_runs',
                            'data_assets', 'data_asset_fields', 'data_asset_versions',
                            'data_classification_policies', 'data_masking_rules',
                            'data_share_policies', 'data_governance_audit_events',
                            'data_quality_rules', 'data_quality_run_logs',
                            'data_lineage_nodes', 'data_lineage_edges'
                        )
                        """
                    )
                )
            ).all()
            assert len(rls_rows) == 13
            for name, rls_on, force_on in rls_rows:
                assert rls_on is True, f"{name} missing ENABLE ROW LEVEL SECURITY"
                assert force_on is True, f"{name} missing FORCE ROW LEVEL SECURITY"

        tenant_a = uuid4()
        tenant_b = uuid4()
        tenant_hq = uuid4()
        user_a = uuid4()
        qname_a = f"pg16_db.public.tbl_{tenant_a.hex[:8]}"

        # 4. Tenant A inserts + Session.after_begin persistence across commit/refresh
        async with session_factory() as sess_a:
            await bind_rls_context(sess_a, tenant_a, is_hq_supervisory=False)
            asset = DataAsset(
                tenant_id=tenant_a,
                asset_qualified_name=qname_a,
                database_name="pg16_db",
                schema_name="public",
                table_name=f"tbl_{tenant_a.hex[:8]}",
                business_owner="owner-a",
                created_by=user_a,
            )
            qrun = QualityRunLog(
                tenant_id=tenant_a,
                asset_qualified_name=qname_a,
                engine_name="duckdb",
                total_rows=10,
                rules_evaluated=1,
                rules_passed=1,
                overall_score=Decimal("1.000000"),
                status="PASSED",
                rule_results_json=[],
                triggered_by=user_a,
                trace_id="pg16-trace",
            )
            audit = GovernanceAuditEvent(
                tenant_id=tenant_a,
                event_type="PG16_TEST",
                resource_type="asset",
                resource_id=qname_a,
                actor_id=user_a,
                decision="RECORDED",
                details_redacted_json={},
                trace_id="pg16-trace",
            )
            sess_a.add_all([asset, qrun, audit])
            await sess_a.commit()
            await sess_a.refresh(asset)
            assert asset.asset_qualified_name == qname_a

        # 5. Tenant B sees 0 rows of Tenant A
        async with session_factory() as sess_b:
            await bind_rls_context(sess_b, tenant_b, is_hq_supervisory=False)
            cnt = (
                await sess_b.execute(
                    text("SELECT COUNT(*) FROM data_assets WHERE asset_qualified_name = :qn"),
                    {"qn": qname_a},
                )
            ).scalar_one()
            assert cnt == 0

        # 6. HQ Read-Only Supervisory Scope sees Tenant A's rows, but INSERT is rejected by FORCE RLS
        async with session_factory() as sess_hq:
            await bind_rls_context(sess_hq, tenant_hq, is_hq_supervisory=True)
            hq_cnt = (
                await sess_hq.execute(
                    text("SELECT COUNT(*) FROM data_assets WHERE asset_qualified_name = :qn"),
                    {"qn": qname_a},
                )
            ).scalar_one()
            assert hq_cnt == 1

            with pytest.raises(DBAPIError):
                sess_hq.add(
                    DataAsset(
                        tenant_id=tenant_hq,
                        asset_qualified_name=f"pg16_hq.public.forbidden_{tenant_hq.hex[:8]}",
                        database_name="pg16_hq",
                        schema_name="public",
                        table_name="forbidden",
                        business_owner="hq",
                        created_by=user_a,
                    )
                )
                await sess_hq.flush()
            await sess_hq.rollback()

        # 7. Append-Only protection on data_quality_run_logs & data_governance_audit_events
        async with session_factory() as sess_ao:
            await bind_rls_context(sess_ao, tenant_a, is_hq_supervisory=False)
            with pytest.raises(DBAPIError):
                await sess_ao.execute(
                    text("UPDATE data_quality_run_logs SET status = 'TAMPERED' WHERE asset_qualified_name = :qn"),
                    {"qn": qname_a},
                )
            await sess_ao.rollback()

            await bind_rls_context(sess_ao, tenant_a, is_hq_supervisory=False)
            with pytest.raises(DBAPIError):
                await sess_ao.execute(
                    text("DELETE FROM data_governance_audit_events WHERE resource_id = :qn"),
                    {"qn": qname_a},
                )
            await sess_ao.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_redis7_sync_lease_and_prefix_isolation():
    if not LIVE_REDIS7_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but DATA_REDIS7_TEST_URL is unset")
        pytest.skip("Live Redis 7 not configured (set DATA_REDIS7_TEST_URL to run)")

    coord = DataRedisCoordinator(redis_url=LIVE_REDIS7_URL, key_prefix="eaop:data:", fail_closed_on_redis_error=True)
    tid = uuid4()
    cid = uuid4()
    try:
        status, reason = await coord.probe_health()
        assert status == "ok", f"Redis health probe failed: {reason}"

        lease = await coord.acquire_sync_lease(tenant_id=tid, connector_id=cid, ttl_seconds=30)
        assert lease.lock_key.startswith("eaop:data:")
        assert coord.last_backend == "redis"

        # Concurrent acquire on same connector must fail with 409 ConflictError
        with pytest.raises(ConflictError):
            await coord.acquire_sync_lease(tenant_id=tid, connector_id=cid, ttl_seconds=30)

        # Safe Lua release succeeds
        released = await coord.release_sync_lease(lease)
        assert released is True

        # Re-acquire after release succeeds
        lease2 = await coord.acquire_sync_lease(tenant_id=tid, connector_id=cid, ttl_seconds=30)
        assert await coord.release_sync_lease(lease2) is True
    finally:
        await coord.reset_connection()
