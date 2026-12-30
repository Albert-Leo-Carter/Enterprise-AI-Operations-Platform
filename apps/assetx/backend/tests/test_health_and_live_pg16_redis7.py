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
from app.core.redis_coordinator import AssetXRedisCoordinator
from app.core.rls import bind_rls_context
from app.models.assetx_models import AssetAuditEvent, DepreciationEntry, DepreciationRun, EnterpriseAsset

LIVE_PG16_URL = os.environ.get("ASSETX_PG16_TEST_APP_URL", "").strip()
LIVE_REDIS7_URL = os.environ.get("ASSETX_REDIS7_TEST_URL", "").strip()
REQUIRE_LIVE_PG16 = os.environ.get("EAOP_REQUIRE_LIVE_PG16", "0") == "1"


@pytest.mark.asyncio
async def test_health_live_ready_and_prometheus_metrics(assetx_env, monkeypatch):
    client = assetx_env["client"]

    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.json()["service"] == "eaop-assetx-api"

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["database"] == "ok"

    # When HEALTH_REQUIRE_REDIS=true and Redis is not configured -> MUST return 503
    monkeypatch.setenv("HEALTH_REQUIRE_REDIS", "true")
    monkeypatch.setenv("REDIS_URL", "")
    clear_settings_cache()
    degraded = await client.get("/health/ready")
    assert degraded.status_code == 503
    assert degraded.json()["status"] == "degraded"

    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert "eaop_assetx_" in metrics.text


@pytest.mark.asyncio
async def test_redis_coordinator_prefix_and_fail_closed_unit():
    # Invalid prefix rejected immediately
    with pytest.raises(ValueError, match="eaop:assetx:"):
        AssetXRedisCoordinator(redis_url="", key_prefix="wrong:prefix:")

    # Unreachable Redis MUST fail-closed with 503 ServiceUnavailableError by default
    bad_coord = AssetXRedisCoordinator(
        redis_url="redis://127.0.0.1:1/9",
        key_prefix="eaop:assetx:",
        fail_closed_on_redis_error=True,
    )
    try:
        with pytest.raises(ServiceUnavailableError):
            await bad_coord.acquire_resource_lock(tenant_id=uuid4(), scope="dep", resource_id="2026-12")
    finally:
        await bad_coord.reset_connection()


@pytest.mark.asyncio
async def test_live_pg16_force_rls_hq_scope_and_append_only():
    if not LIVE_PG16_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but ASSETX_PG16_TEST_APP_URL is unset")
        pytest.skip("Live PG16 not configured (set ASSETX_PG16_TEST_APP_URL to run)")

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

            # 2. Verify Alembic version in eaop_assetx
            ver = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            assert ver == "0001_init_assetx"

            # 3. Verify all 9 tables enforce FORCE ROW LEVEL SECURITY
            rls_rows = (
                await session.execute(
                    text(
                        """
                        SELECT relname, relrowsecurity, relforcerowsecurity
                        FROM pg_class
                        WHERE relname IN (
                            'assetx_assets', 'assetx_asset_assignments', 'assetx_depreciation_runs',
                            'assetx_depreciation_entries', 'assetx_transfers', 'assetx_disposals',
                            'assetx_inventory_counts', 'assetx_ai_insights', 'assetx_audit_events'
                        )
                        """
                    )
                )
            ).all()
            assert len(rls_rows) == 9
            for name, rls_on, force_on in rls_rows:
                assert rls_on is True, f"{name} missing ENABLE ROW LEVEL SECURITY"
                assert force_on is True, f"{name} missing FORCE ROW LEVEL SECURITY"

        tenant_a = uuid4()
        tenant_b = uuid4()
        tenant_hq = uuid4()
        user_a = uuid4()
        asset_code_a = f"FA_PG16_{tenant_a.hex[:8]}"

        # 4. Tenant A inserts + Session.after_begin persistence across commit/refresh
        async with session_factory() as sess_a:
            await bind_rls_context(sess_a, tenant_a, is_hq_supervisory=False)
            asset = EnterpriseAsset(
                tenant_id=tenant_a,
                asset_code=asset_code_a,
                barcode=f"BC_{tenant_a.hex[:8]}",
                asset_name="PG16 Tenant A Asset",
                currency="CNY",
                acquisition_cost=Decimal("10000.000000"),
                salvage_rate=Decimal("0.050000"),
                salvage_value=Decimal("500.000000"),
                net_book_value=Decimal("10000.000000"),
                created_by=user_a,
                updated_by=user_a,
            )
            sess_a.add(asset)
            await sess_a.flush()

            dep_run = DepreciationRun(
                tenant_id=tenant_a,
                fiscal_period="2026-12",
                idempotency_key=f"pg16-idem-{tenant_a.hex[:8]}",
                payload_sha256="a" * 64,
                assets_processed=1,
                currency_totals_json={"CNY": "158.333333"},
                created_by=user_a,
                trace_id="pg16-trace",
            )
            sess_a.add(dep_run)
            await sess_a.flush()

            dep_entry = DepreciationEntry(
                tenant_id=tenant_a,
                run_id=dep_run.id,
                asset_id=asset.id,
                asset_code=asset_code_a,
                fiscal_period="2026-12",
                depreciation_method="STRAIGHT_LINE",
                currency="CNY",
                opening_nbv=Decimal("10000.000000"),
                depreciation_amount=Decimal("158.333333"),
                accumulated_depreciation=Decimal("158.333333"),
                closing_nbv=Decimal("9841.666667"),
                idempotency_key=dep_run.idempotency_key,
                created_by=user_a,
                trace_id="pg16-trace",
            )
            audit = AssetAuditEvent(
                tenant_id=tenant_a,
                event_type="PG16_TEST",
                resource_type="asset",
                resource_id=asset_code_a,
                actor_id=user_a,
                decision="RECORDED",
                details_redacted_json={},
                trace_id="pg16-trace",
            )
            sess_a.add_all([dep_entry, audit])
            await sess_a.commit()
            await sess_a.refresh(asset)
            assert asset.asset_code == asset_code_a

        # 5. Tenant B sees 0 rows of Tenant A
        async with session_factory() as sess_b:
            await bind_rls_context(sess_b, tenant_b, is_hq_supervisory=False)
            cnt = (
                await sess_b.execute(
                    text("SELECT COUNT(*) FROM assetx_assets WHERE asset_code = :code"),
                    {"code": asset_code_a},
                )
            ).scalar_one()
            assert cnt == 0

        # 6. HQ Read-Only Supervisory Scope sees Tenant A's rows, but INSERT is rejected by FORCE RLS
        async with session_factory() as sess_hq:
            await bind_rls_context(sess_hq, tenant_hq, is_hq_supervisory=True)
            hq_cnt = (
                await sess_hq.execute(
                    text("SELECT COUNT(*) FROM assetx_assets WHERE asset_code = :code"),
                    {"code": asset_code_a},
                )
            ).scalar_one()
            assert hq_cnt == 1

            with pytest.raises(DBAPIError):
                sess_hq.add(
                    EnterpriseAsset(
                        tenant_id=tenant_hq,
                        asset_code=f"FA_HQ_BAD_{tenant_hq.hex[:8]}",
                        barcode=f"BC_HQ_BAD_{tenant_hq.hex[:8]}",
                        asset_name="Forbidden HQ Write",
                        currency="CNY",
                        acquisition_cost=Decimal("1000.000000"),
                        salvage_rate=Decimal("0.050000"),
                        salvage_value=Decimal("50.000000"),
                        net_book_value=Decimal("1000.000000"),
                        created_by=user_a,
                        updated_by=user_a,
                    )
                )
                await sess_hq.commit()
            await sess_hq.rollback()

        # 7. Append-Only triggers reject UPDATE/DELETE on assetx_depreciation_entries & assetx_audit_events
        async with session_factory() as sess_ao:
            await bind_rls_context(sess_ao, tenant_a, is_hq_supervisory=False)
            with pytest.raises(DBAPIError):
                await sess_ao.execute(
                    text("UPDATE assetx_depreciation_entries SET depreciation_amount = 999 WHERE asset_code = :code"),
                    {"code": asset_code_a},
                )
            await sess_ao.rollback()

            await bind_rls_context(sess_ao, tenant_a, is_hq_supervisory=False)
            with pytest.raises(DBAPIError):
                await sess_ao.execute(
                    text("DELETE FROM assetx_audit_events WHERE resource_id = :rid"),
                    {"rid": asset_code_a},
                )
            await sess_ao.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_redis7_lock_and_prefix_isolation():
    if not LIVE_REDIS7_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but ASSETX_REDIS7_TEST_URL is unset")
        pytest.skip("Live Redis 7 not configured (set ASSETX_REDIS7_TEST_URL to run)")

    coord = AssetXRedisCoordinator(redis_url=LIVE_REDIS7_URL, key_prefix="eaop:assetx:", fail_closed_on_redis_error=True)
    tid = uuid4()
    try:
        status, reason = await coord.probe_health()
        assert status == "ok" and reason is None

        lease = await coord.acquire_resource_lock(tenant_id=tid, scope="dep", resource_id="2026-12", ttl_seconds=15)
        assert lease.lock_key.startswith("eaop:assetx:dep:lock:")
        assert coord.last_backend == "redis"

        with pytest.raises(ConflictError):
            await coord.acquire_resource_lock(tenant_id=tid, scope="dep", resource_id="2026-12", ttl_seconds=15)

        released = await coord.release_lease(lease)
        assert released is True
    finally:
        await coord.reset_connection()
