"""Health readiness tests & Live PG16 (NOBYPASSRLS FORCE RLS + HQ Read-Only + Append-Only + M3..M7 Coexistence) + Live Redis 7 gates."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import clear_settings_cache
from app.core.errors import ServiceUnavailableError
from app.core.redis_client import ObsRedisStore
from app.core.rls import bind_rls_context
from app.models.observability import AIObsAlertEvent, AIObsAlertRule, AIObsCostLedger, AIObsTraceSpan

LIVE_PG16_URL = os.environ.get("AI_PG16_TEST_APP_URL", "").strip()
LIVE_REDIS7_URL = os.environ.get("AI_REDIS7_TEST_URL", "").strip()
REQUIRE_LIVE_PG16 = os.environ.get("EAOP_REQUIRE_LIVE_PG16", "0") == "1"


@pytest.mark.asyncio
async def test_health_live_ready_and_prometheus_metrics(obs_env, monkeypatch):
    client = obs_env["client"]

    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.json()["service"] == "eaop-observability-api"

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
    assert ready.json()["database"] == "ok"

    # When HEALTH_REQUIRE_REDIS=true and Redis is not configured -> must return 503
    monkeypatch.setenv("HEALTH_REQUIRE_REDIS", "true")
    monkeypatch.setenv("REDIS_URL", "")
    clear_settings_cache()
    degraded = await client.get("/health/ready")
    assert degraded.status_code == 503
    assert degraded.json()["status"] == "degraded"

    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert "eaop_obs_" in metrics.text


@pytest.mark.asyncio
async def test_live_pg16_force_rls_hq_scope_append_only_and_m3_m7_coexistence():
    if not LIVE_PG16_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but AI_PG16_TEST_APP_URL is unset")
        pytest.skip("Live PG16 not configured (set AI_PG16_TEST_APP_URL to run)")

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

            # 2. Verify M3 + M4 + M5 + M6 + M7 independent Alembic version tables coexist in eaop_ai
            ver_m3 = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            ver_m4 = (await session.execute(text("SELECT version_num FROM alembic_version_agent"))).scalar_one()
            ver_m5 = (await session.execute(text("SELECT version_num FROM alembic_version_orch"))).scalar_one()
            ver_m6 = (await session.execute(text("SELECT version_num FROM alembic_version_rag_memory"))).scalar_one()
            ver_m7 = (await session.execute(text("SELECT version_num FROM alembic_version_obs"))).scalar_one()
            assert ver_m3 == "0001_init_model_gateway"
            assert ver_m4 == "0002_init_agent_engine"
            assert ver_m5 == "0003_init_orchestration"
            assert ver_m6 == "0001_init_rag_memory"
            assert ver_m7 == "0001_init_observability"

            # 3. Verify all 7 M7 tables enforce FORCE ROW LEVEL SECURITY
            rls_rows = (
                await session.execute(
                    text(
                        """
                        SELECT relname, relrowsecurity, relforcerowsecurity
                        FROM pg_class
                        WHERE relname IN (
                            'ai_obs_trace_spans', 'ai_obs_cost_ledger',
                            'ai_obs_alert_rules', 'ai_obs_alert_events',
                            'ai_obs_eval_datasets', 'ai_obs_eval_runs', 'ai_obs_eval_case_results'
                        )
                        """
                    )
                )
            ).all()
            assert len(rls_rows) == 7
            for name, rls_on, force_on in rls_rows:
                assert rls_on is True, f"{name} missing ENABLE ROW LEVEL SECURITY"
                assert force_on is True, f"{name} missing FORCE ROW LEVEL SECURITY"

        tenant_a = uuid4()
        tenant_b = uuid4()
        tenant_hq = uuid4()
        user_a = uuid4()
        trace_a = f"pg16_obs_{tenant_a.hex[:10]}"

        # 4. Tenant A insert + Session.after_begin persistence across commit/refresh
        async with session_factory() as sess_a:
            await bind_rls_context(sess_a, tenant_a, is_hq_supervisory=False)
            span = AIObsTraceSpan(
                tenant_id=tenant_a,
                trace_id=trace_a,
                span_id="spn_pg16_1",
                source_module="model_gateway",
                operation_name="chat",
                status="OK",
                latency_ms=123,
                total_tokens=100,
                cost_decimal=Decimal("0.001200"),
                currency="USD",
                attributes_redacted={},
            )
            ledger = AIObsCostLedger(
                tenant_id=tenant_a,
                trace_id=trace_a,
                span_id="spn_pg16_1",
                source_module="model_gateway",
                model_code="gpt-4o",
                provider_code="openai",
                total_tokens=100,
                total_cost=Decimal("0.001200"),
                currency="USD",
                billing_date=date.today(),
            )
            alert_ev = AIObsAlertEvent(
                tenant_id=tenant_a,
                rule_code="pg16-rule",
                trace_id=trace_a,
                severity="WARNING",
                metric_type="LATENCY_P95_MS",
                observed_value=Decimal("123.000000"),
                threshold_value=Decimal("100.000000"),
                summary_redacted="PG16 append-only test",
                details_redacted={},
            )
            sess_a.add_all([span, ledger, alert_ev])
            await sess_a.commit()
            # Post-commit refresh MUST succeed via Session.after_begin
            await sess_a.refresh(span)
            assert span.trace_id == trace_a

        # 5. Unbound session returns 0 rows
        async with session_factory() as sess_unbound:
            cnt = (
                await sess_unbound.execute(
                    text("SELECT COUNT(*) FROM ai_obs_trace_spans WHERE trace_id = :t"), {"t": trace_a}
                )
            ).scalar_one()
            assert cnt == 0

        # 6. Tenant B cannot see Tenant A rows & cannot insert for Tenant A
        async with session_factory() as sess_b:
            await bind_rls_context(sess_b, tenant_b, is_hq_supervisory=False)
            cnt_b = (
                await sess_b.execute(
                    text("SELECT COUNT(*) FROM ai_obs_trace_spans WHERE trace_id = :t"), {"t": trace_a}
                )
            ).scalar_one()
            assert cnt_b == 0

            with pytest.raises(DBAPIError):
                sess_b.add(
                    AIObsAlertRule(
                        tenant_id=tenant_a,
                        rule_code="forged-cross-tenant",
                        name="Forged",
                        metric_type="ERROR_RATE_PCT",
                        threshold_value=Decimal("5.000000"),
                        created_by=user_a,
                    )
                )
                await sess_b.commit()
            await sess_b.rollback()

        # 7. HQ Supervisory Read-Only Scope: CAN read Tenant A across subsidiaries, CANNOT insert
        async with session_factory() as sess_hq:
            await bind_rls_context(sess_hq, tenant_hq, is_hq_supervisory=True)
            cnt_hq = (
                await sess_hq.execute(
                    text("SELECT COUNT(*) FROM ai_obs_trace_spans WHERE trace_id = :t"), {"t": trace_a}
                )
            ).scalar_one()
            assert cnt_hq == 1

            with pytest.raises(DBAPIError):
                sess_hq.add(
                    AIObsAlertRule(
                        tenant_id=tenant_hq,
                        rule_code="hq-readonly-blocked",
                        name="Blocked",
                        metric_type="ERROR_RATE_PCT",
                        threshold_value=Decimal("5.000000"),
                        created_by=user_a,
                    )
                )
                await sess_hq.commit()
            await sess_hq.rollback()

        # 8. Append-Only enforcement on all 3 audit/telemetry tables
        for tbl in ("ai_obs_trace_spans", "ai_obs_cost_ledger", "ai_obs_alert_events"):
            async with session_factory() as sess_ao:
                await bind_rls_context(sess_ao, tenant_a, is_hq_supervisory=False)
                with pytest.raises(DBAPIError):
                    await sess_ao.execute(text(f"DELETE FROM {tbl} WHERE trace_id = :t"), {"t": trace_a})
                    await sess_ao.commit()
                await sess_ao.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_redis7_prefix_cooldown_and_fail_closed():
    if not LIVE_REDIS7_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but AI_REDIS7_TEST_URL is unset")
        pytest.skip("Live Redis 7 not configured (set AI_REDIS7_TEST_URL to run)")

    store = ObsRedisStore(redis_url=LIVE_REDIS7_URL)
    try:
        status, reason = await store.probe_health(timeout_seconds=2.0)
        assert status == "ok", f"Redis health failed: {reason}"

        # Prefix enforcement
        with pytest.raises(ValueError, match="eaop:ai:obs:"):
            await store.acquire_alert_cooldown("invalid:prefix:key", ttl_seconds=10)

        cd_key = f"eaop:ai:obs:test:cooldown:{uuid4().hex}"
        assert await store.acquire_alert_cooldown(cd_key, ttl_seconds=30) is True
        assert await store.acquire_alert_cooldown(cd_key, ttl_seconds=30) is False

        cnt_key = f"eaop:ai:obs:test:counter:{uuid4().hex}"
        assert await store.increment_window_counter(cnt_key, amount=2, ttl_seconds=30) == 2
        assert await store.increment_window_counter(cnt_key, amount=3, ttl_seconds=30) == 5
    finally:
        await store.close()

    # Fail-Closed check against unreachable Redis
    bad_store = ObsRedisStore(redis_url="redis://127.0.0.1:1/1")
    try:
        with pytest.raises(ServiceUnavailableError):
            await bad_store.acquire_alert_cooldown(f"eaop:ai:obs:test:fail:{uuid4().hex}", ttl_seconds=10)
    finally:
        await bad_store.close()
