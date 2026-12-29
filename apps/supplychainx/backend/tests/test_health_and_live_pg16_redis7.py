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
from app.core.redis_coordinator import SCXRedisCoordinator
from app.core.rls import bind_rls_context
from app.models.scx_models import InventoryLedger, SCXAuditEvent, Supplier

LIVE_PG16_URL = os.environ.get("SCX_PG16_TEST_APP_URL", "").strip()
LIVE_REDIS7_URL = os.environ.get("SCX_REDIS7_TEST_URL", "").strip()
REQUIRE_LIVE_PG16 = os.environ.get("EAOP_REQUIRE_LIVE_PG16", "0") == "1"


@pytest.mark.asyncio
async def test_health_live_ready_and_prometheus_metrics(scx_env, monkeypatch):
    client = scx_env["client"]

    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.json()["service"] == "eaop-supplychainx-api"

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
    assert "eaop_scx_" in metrics.text


@pytest.mark.asyncio
async def test_redis_coordinator_prefix_and_fail_closed_unit():
    # Invalid prefix rejected immediately
    with pytest.raises(ValueError, match="eaop:scx:"):
        SCXRedisCoordinator(redis_url="", key_prefix="wrong:prefix:")

    # Unreachable Redis MUST fail-closed with 503 ServiceUnavailableError by default
    bad_coord = SCXRedisCoordinator(
        redis_url="redis://127.0.0.1:1/6",
        key_prefix="eaop:scx:",
        fail_closed_on_redis_error=True,
    )
    try:
        with pytest.raises(ServiceUnavailableError):
            await bad_coord.acquire_inventory_lock(tenant_id=uuid4(), warehouse_code="WH-1", sku_code="SKU-1")
    finally:
        await bad_coord.reset_connection()


@pytest.mark.asyncio
async def test_live_pg16_force_rls_hq_scope_and_append_only():
    if not LIVE_PG16_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but SCX_PG16_TEST_APP_URL is unset")
        pytest.skip("Live PG16 not configured (set SCX_PG16_TEST_APP_URL to run)")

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

            # 2. Verify Alembic version in eaop_supplychainx
            ver = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            assert ver == "0001_init_supplychainx"

            # 3. Verify all 11 tables enforce FORCE ROW LEVEL SECURITY
            rls_rows = (
                await session.execute(
                    text(
                        """
                        SELECT relname, relrowsecurity, relforcerowsecurity
                        FROM pg_class
                        WHERE relname IN (
                            'scx_suppliers', 'scx_purchase_orders', 'scx_purchase_order_lines',
                            'scx_receipts', 'scx_receipt_lines', 'scx_warehouses',
                            'scx_inventory_balances', 'scx_inventory_ledger', 'scx_inventory_alerts',
                            'scx_risk_assessments', 'scx_audit_events'
                        )
                        """
                    )
                )
            ).all()
            assert len(rls_rows) == 11
            for name, rls_on, force_on in rls_rows:
                assert rls_on is True, f"{name} missing ENABLE ROW LEVEL SECURITY"
                assert force_on is True, f"{name} missing FORCE ROW LEVEL SECURITY"

        tenant_a = uuid4()
        tenant_b = uuid4()
        tenant_hq = uuid4()
        user_a = uuid4()
        sup_code_a = f"SUP_PG16_{tenant_a.hex[:8]}"

        # 4. Tenant A inserts + Session.after_begin persistence across commit/refresh
        async with session_factory() as sess_a:
            await bind_rls_context(sess_a, tenant_a, is_hq_supervisory=False)
            sup = Supplier(
                tenant_id=tenant_a,
                supplier_code=sup_code_a,
                name="PG16 Tenant A Vendor",
                created_by=user_a,
                updated_by=user_a,
            )
            ledger = InventoryLedger(
                tenant_id=tenant_a,
                warehouse_code="WH-PG16",
                sku_code="SKU-PG16",
                movement_type="INBOUND_RECEIPT",
                qty_delta=Decimal("10.000000"),
                balance_after=Decimal("10.000000"),
                reference_type="PG16_TEST",
                reference_id=sup_code_a,
                actor_id=user_a,
                trace_id="pg16-trace",
            )
            audit = SCXAuditEvent(
                tenant_id=tenant_a,
                event_type="PG16_TEST",
                resource_type="supplier",
                resource_id=sup_code_a,
                actor_id=user_a,
                decision="RECORDED",
                details_redacted_json={},
                trace_id="pg16-trace",
            )
            sess_a.add_all([sup, ledger, audit])
            await sess_a.commit()
            await sess_a.refresh(sup)
            assert sup.supplier_code == sup_code_a

        # 5. Tenant B sees 0 rows of Tenant A
        async with session_factory() as sess_b:
            await bind_rls_context(sess_b, tenant_b, is_hq_supervisory=False)
            cnt = (
                await sess_b.execute(
                    text("SELECT COUNT(*) FROM scx_suppliers WHERE supplier_code = :code"),
                    {"code": sup_code_a},
                )
            ).scalar_one()
            assert cnt == 0

        # 6. HQ Read-Only Supervisory Scope sees Tenant A's rows, but INSERT is rejected by FORCE RLS
        async with session_factory() as sess_hq:
            await bind_rls_context(sess_hq, tenant_hq, is_hq_supervisory=True)
            hq_cnt = (
                await sess_hq.execute(
                    text("SELECT COUNT(*) FROM scx_suppliers WHERE supplier_code = :code"),
                    {"code": sup_code_a},
                )
            ).scalar_one()
            assert hq_cnt == 1

            with pytest.raises(DBAPIError):
                sess_hq.add(
                    Supplier(
                        tenant_id=tenant_hq,
                        supplier_code=f"SUP_HQ_BAD_{tenant_hq.hex[:8]}",
                        name="Forbidden HQ Write",
                        created_by=user_a,
                        updated_by=user_a,
                    )
                )
                await sess_hq.commit()
            await sess_hq.rollback()

        # 7. Append-Only triggers reject UPDATE/DELETE on scx_inventory_ledger & scx_audit_events
        async with session_factory() as sess_ao:
            await bind_rls_context(sess_ao, tenant_a, is_hq_supervisory=False)
            with pytest.raises(DBAPIError):
                await sess_ao.execute(
                    text("UPDATE scx_inventory_ledger SET qty_delta = 999 WHERE reference_id = :rid"),
                    {"rid": sup_code_a},
                )
            await sess_ao.rollback()

            await bind_rls_context(sess_ao, tenant_a, is_hq_supervisory=False)
            with pytest.raises(DBAPIError):
                await sess_ao.execute(
                    text("DELETE FROM scx_audit_events WHERE resource_id = :rid"),
                    {"rid": sup_code_a},
                )
            await sess_ao.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_redis7_inventory_lock_and_prefix_isolation():
    if not LIVE_REDIS7_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but SCX_REDIS7_TEST_URL is unset")
        pytest.skip("Live Redis 7 not configured (set SCX_REDIS7_TEST_URL to run)")

    coord = SCXRedisCoordinator(redis_url=LIVE_REDIS7_URL, key_prefix="eaop:scx:", fail_closed_on_redis_error=True)
    tid = uuid4()
    try:
        status, reason = await coord.probe_health()
        assert status == "ok" and reason is None

        lease = await coord.acquire_inventory_lock(tenant_id=tid, warehouse_code="WH-R7", sku_code="SKU-R7", ttl_seconds=15)
        assert lease.lock_key.startswith("eaop:scx:inv:lock:")
        assert coord.last_backend == "redis"

        # Second acquire on same SKU must fail with ConflictError
        with pytest.raises(ConflictError):
            await coord.acquire_inventory_lock(tenant_id=tid, warehouse_code="WH-R7", sku_code="SKU-R7", ttl_seconds=15)

        released = await coord.release_lease(lease)
        assert released is True
    finally:
        await coord.reset_connection()
