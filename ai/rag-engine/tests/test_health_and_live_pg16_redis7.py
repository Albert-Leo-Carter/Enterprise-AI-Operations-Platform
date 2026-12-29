"""Health readiness tests & Live PG16 (NOBYPASSRLS FORCE RLS + Append-Only + Coexistence) + Live Redis 7 gates."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import clear_settings_cache
from app.core.redis_client import M6RedisStore
from app.core.rls import bind_rls_tenant
from app.models.rag_memory import AIKnowledgeBase, AIRagQueryAudit
from eaop_memory import build_short_term_redis_key
from eaop_tool_registry import RateLimiterUnavailableError, ToolRateLimiter

LIVE_PG16_URL = os.environ.get("AI_PG16_TEST_APP_URL", "").strip()
LIVE_REDIS7_URL = os.environ.get("AI_REDIS7_TEST_URL", "").strip()
REQUIRE_LIVE_PG16 = os.environ.get("EAOP_REQUIRE_LIVE_PG16", "0") == "1"


@pytest.mark.asyncio
async def test_health_live_and_ready_endpoints(m6_env, monkeypatch):
    client = m6_env["client"]

    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"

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
    assert "eaop_m6_" in metrics.text


@pytest.mark.asyncio
async def test_live_pg16_force_rls_append_only_and_coexistence():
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

            # 2. Verify coexistence of M3, M4, and M6 independent Alembic version tables in eaop_ai
            ver_m3 = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            ver_m4 = (await session.execute(text("SELECT version_num FROM alembic_version_agent"))).scalar_one()
            ver_m6 = (await session.execute(text("SELECT version_num FROM alembic_version_rag_memory"))).scalar_one()
            assert ver_m3 == "0001_init_model_gateway"
            assert ver_m4 == "0002_init_agent_engine"
            assert ver_m6 == "0001_init_rag_memory"

            # 3. Verify all 9 M6 tables enforce FORCE ROW LEVEL SECURITY
            rls_rows = (
                await session.execute(
                    text(
                        """
                        SELECT relname, relrowsecurity, relforcerowsecurity
                        FROM pg_class
                        WHERE relname IN (
                            'ai_knowledge_bases', 'ai_kb_documents', 'ai_kb_chunks',
                            'ai_memories', 'ai_tool_registry', 'ai_tool_tenant_grants',
                            'ai_rag_query_audits', 'ai_memory_audits', 'ai_tool_invoke_audits'
                        )
                        """
                    )
                )
            ).all()
            assert len(rls_rows) == 9
            for name, rls_on, force_on in rls_rows:
                assert rls_on is True, f"{name} missing ENABLE ROW LEVEL SECURITY"
                assert force_on is True, f"{name} missing FORCE ROW LEVEL SECURITY"

        # 4. Verify FORCE RLS tenant isolation + Session.after_begin persistence across commit()
        tenant_a = uuid4()
        tenant_b = uuid4()
        kb_code_a = f"pg16-rls-{tenant_a.hex[:8]}"
        user_a = uuid4()

        async with session_factory() as sess_a:
            await bind_rls_tenant(sess_a, tenant_a)
            kb = AIKnowledgeBase(
                tenant_id=tenant_a,
                code=kb_code_a,
                name="PG16 RLS Tenant A KB",
                created_by=user_a,
            )
            sess_a.add(kb)
            await sess_a.commit()
            # Post-commit refresh MUST succeed because Session.after_begin re-applies app.current_tenant_id
            await sess_a.refresh(kb)
            assert kb.code == kb_code_a

            # Insert Append-Only audit row
            audit = AIRagQueryAudit(
                tenant_id=tenant_a,
                user_id=user_a,
                trace_id="trc_pg16_test",
                query_hash="abc123",
                query_redacted="pg16 append only check",
                authorized_kb_count=1,
                result_count=1,
            )
            sess_a.add(audit)
            await sess_a.commit()
            audit_id = audit.id

        # Unbound session sees 0 rows
        async with session_factory() as sess_unbound:
            cnt = (
                await sess_unbound.execute(
                    text("SELECT count(*) FROM ai_knowledge_bases WHERE code = :c"), {"c": kb_code_a}
                )
            ).scalar_one()
            assert cnt == 0

        # Tenant B sees 0 rows of Tenant A
        async with session_factory() as sess_b:
            await bind_rls_tenant(sess_b, tenant_b)
            cnt_b = (
                await sess_b.execute(
                    text("SELECT count(*) FROM ai_knowledge_bases WHERE code = :c"), {"c": kb_code_a}
                )
            ).scalar_one()
            assert cnt_b == 0

        # 5. Verify Append-Only immutability (UPDATE & DELETE blocked on ai_rag_query_audits)
        async with session_factory() as sess_mut:
            await bind_rls_tenant(sess_mut, tenant_a)
            with pytest.raises(DBAPIError):
                await sess_mut.execute(
                    text("UPDATE ai_rag_query_audits SET query_redacted = 'tampered' WHERE id = :id"),
                    {"id": audit_id},
                )
                await sess_mut.commit()
            await sess_mut.rollback()

            await bind_rls_tenant(sess_mut, tenant_a)
            with pytest.raises(DBAPIError):
                await sess_mut.execute(
                    text("DELETE FROM ai_rag_query_audits WHERE id = :id"),
                    {"id": audit_id},
                )
                await sess_mut.commit()
            await sess_mut.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_redis7_short_term_memory_and_fail_closed_rate_limit():
    if not LIVE_REDIS7_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but AI_REDIS7_TEST_URL is unset")
        pytest.skip("Live Redis 7 not configured (set AI_REDIS7_TEST_URL to run)")

    store = M6RedisStore(redis_url=LIVE_REDIS7_URL)
    try:
        status, reason = await store.probe_health(timeout_seconds=2.0)
        assert status == "ok", f"Redis 7 health failed: {reason}"

        tid = uuid4()
        uid = uuid4()
        key = build_short_term_redis_key(tid, uid, "live-sess")
        assert key.startswith("eaop:ai:m6:mem:short:")

        await store.append_session_item(key, {"id": "1", "content_redacted": "hello redis7"}, ttl_seconds=120)
        items = await store.list_session_items(key, ttl_seconds=120)
        assert len(items) == 1
        assert items[0]["content_redacted"] == "hello redis7"

        ttl_left = await store.get_client().ttl(key)
        assert ttl_left > 0

        deleted = await store.delete_by_prefix(f"eaop:ai:m6:mem:short:{tid}:{uid}:")
        assert deleted >= 1

        # Atomic Lua sliding-window rate limiter on real Redis 7
        limiter = ToolRateLimiter(redis_client_getter=store.get_client, fail_closed=True, allow_in_memory=False)
        tool_id = str(uuid4())
        r1 = await limiter.check_and_consume(tenant_id=str(tid), tool_id=tool_id, user_id=str(uid), limit_rpm=2)
        r2 = await limiter.check_and_consume(tenant_id=str(tid), tool_id=tool_id, user_id=str(uid), limit_rpm=2)
        r3 = await limiter.check_and_consume(tenant_id=str(tid), tool_id=tool_id, user_id=str(uid), limit_rpm=2)
        assert r1.allowed is True
        assert r2.allowed is True
        assert r3.allowed is False

        # Broken Redis URL MUST Fail-Closed
        bad_store = M6RedisStore(redis_url="redis://127.0.0.1:1/1")
        bad_limiter = ToolRateLimiter(redis_client_getter=bad_store.get_client, fail_closed=True, allow_in_memory=False)
        with pytest.raises(RateLimiterUnavailableError):
            await bad_limiter.check_and_consume(tenant_id=str(tid), tool_id=tool_id, user_id=str(uid), limit_rpm=5)
        await bad_store.close()
    finally:
        await store.close()
