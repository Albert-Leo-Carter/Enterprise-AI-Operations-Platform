"""Live PostgreSQL 16 (NOBYPASSRLS FORCE RLS + Append-Only) & Redis 7 Lua Lease integration tests.

Automatically enforced in CI when `EAOP_REQUIRE_LIVE_PG16=1`.
"""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.ids import new_uuid, utcnow
from app.core.rls import apply_async_orch_rls_context
from app.models.orchestration import (
    OrchA2AMessage,
    OrchCheckpoint,
    OrchRun,
    OrchRunEvent,
    OrchSubtaskLink,
    OrchWorkflowDefinition,
)
from app.runtime.coordinator import OrchCoordinator


def _require_live_env() -> tuple[str, str]:
    pg_url = os.environ.get("AI_PG16_TEST_APP_URL", "").strip()
    redis_url = os.environ.get("AI_REDIS7_TEST_URL", "").strip()
    require = os.environ.get("EAOP_REQUIRE_LIVE_PG16", "") == "1"
    if not pg_url or not redis_url:
        if require:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 requires AI_PG16_TEST_APP_URL and AI_REDIS7_TEST_URL")
        pytest.skip("Live PG16/Redis7 env vars not set (run in CI or set AI_PG16_TEST_APP_URL & AI_REDIS7_TEST_URL)")
    return pg_url, redis_url


@pytest.mark.asyncio
async def test_live_pg16_force_rls_and_append_only_triggers():
    pg_url, _ = _require_live_env()
    engine = create_async_engine(pg_url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    tenant_a = uuid4()
    tenant_b = uuid4()
    user_a = uuid4()
    wf_id = new_uuid()
    run_id = new_uuid()
    msg_id = new_uuid()
    evt_id = new_uuid()
    now = utcnow()

    try:
        # 1. Insert rows under Tenant A via NOBYPASSRLS role `eaop_ai_app`
        async with factory() as s:
            await apply_async_orch_rls_context(s, tenant_a)
            s.add(
                OrchWorkflowDefinition(
                    id=wf_id,
                    tenant_id=tenant_a,
                    workflow_code=f"rls_wf_{wf_id.hex[:8]}",
                    workflow_name="PG16 RLS Test WF",
                    pattern="DAG_PIPELINE",
                    graph_spec={"nodes": []},
                    model_policy={},
                    policy_permissions=[],
                    created_by=user_a,
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.flush()
            s.add(
                OrchRun(
                    id=run_id,
                    tenant_id=tenant_a,
                    workflow_id=wf_id,
                    workflow_code=f"rls_wf_{wf_id.hex[:8]}",
                    workflow_version=1,
                    pattern="DAG_PIPELINE",
                    user_id=user_a,
                    trace_id="agtr-pg16-test",
                    status="RUNNING",
                    goal="RLS test",
                    input_payload={},
                    plan_steps=[],
                    completed_node_ids=[],
                    node_outputs={},
                    cost_by_currency={},
                    created_at=now,
                    updated_at=now,
                )
            )
            await s.flush()
            s.add(
                OrchSubtaskLink(
                    id=new_uuid(),
                    tenant_id=tenant_a,
                    orch_run_id=run_id,
                    node_id="n1",
                    node_label="N1",
                    target_agent_code="reconcile_analyst",
                    idempotency_key=f"orch:{run_id}:n1:attempt1",
                    effective_permissions=[],
                    input_summary={},
                    created_at=now,
                    updated_at=now,
                )
            )
            s.add(
                OrchCheckpoint(
                    id=new_uuid(),
                    tenant_id=tenant_a,
                    orch_run_id=run_id,
                    thread_id=str(run_id),
                    checkpoint_ns="",
                    checkpoint_id="chk-pg16-1",
                    checkpoint_blob={},
                    metadata_blob={},
                    state_summary={},
                    pending_writes=[],
                    created_at=now,
                )
            )
            s.add(
                OrchA2AMessage(
                    id=msg_id,
                    tenant_id=tenant_a,
                    orch_run_id=run_id,
                    trace_id="agtr-pg16-test",
                    from_node_id="supervisor",
                    to_node_id="n1",
                    message_type="TASK_DISPATCH",
                    payload={"ok": True},
                    artifact_refs=[],
                    created_at=now,
                )
            )
            s.add(
                OrchRunEvent(
                    id=evt_id,
                    tenant_id=tenant_a,
                    orch_run_id=run_id,
                    workflow_id=wf_id,
                    user_id=user_a,
                    trace_id="agtr-pg16-test",
                    event_type="RUN_CREATED",
                    payload={},
                    created_at=now,
                )
            )
            await s.commit()

            # Verify Session.after_begin automatically re-applies RLS on subsequent transaction!
            visible_after_commit = await s.scalar(select(OrchRun).where(OrchRun.id == run_id))
            assert visible_after_commit is not None

        # 2. Tenant B MUST see 0 rows across all 6 FORCE RLS tables
        async with factory() as s:
            await apply_async_orch_rls_context(s, tenant_b)
            assert await s.scalar(select(OrchWorkflowDefinition).where(OrchWorkflowDefinition.id == wf_id)) is None
            assert await s.scalar(select(OrchRun).where(OrchRun.id == run_id)) is None
            assert await s.scalar(select(OrchSubtaskLink).where(OrchSubtaskLink.orch_run_id == run_id)) is None
            assert await s.scalar(select(OrchCheckpoint).where(OrchCheckpoint.orch_run_id == run_id)) is None
            assert await s.scalar(select(OrchA2AMessage).where(OrchA2AMessage.id == msg_id)) is None
            assert await s.scalar(select(OrchRunEvent).where(OrchRunEvent.id == evt_id)) is None

        # 3. Unbound session (no app.current_tenant_id) MUST see 0 rows
        async with factory() as s:
            assert await s.scalar(select(OrchRun).where(OrchRun.id == run_id)) is None

        # 4. Append-Only triggers MUST reject UPDATE and DELETE on orch_a2a_messages & orch_run_events
        async with factory() as s:
            await apply_async_orch_rls_context(s, tenant_a)
            with pytest.raises(DBAPIError):
                await s.execute(text("UPDATE orch_a2a_messages SET from_node_id = 'tampered' WHERE id = :id"), {"id": msg_id})
            await s.rollback()

            await apply_async_orch_rls_context(s, tenant_a)
            with pytest.raises(DBAPIError):
                await s.execute(text("DELETE FROM orch_run_events WHERE id = :id"), {"id": evt_id})
            await s.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_redis7_lua_lease_and_monotonic_fencing():
    _, redis_url = _require_live_env()
    coord = OrchCoordinator(redis_url=redis_url, key_prefix="eaop:ai:orch:", fail_closed_on_redis_error=True)

    health_status, reason = await coord.probe_health(timeout_seconds=3.0)
    assert health_status == "ok", f"Redis health failed: {reason}"

    tid, wfid, rid = uuid4(), uuid4(), uuid4()
    lease1 = await coord.acquire_lease(
        tenant_id=tid,
        workflow_id=wfid,
        orch_run_id=rid,
        worker_id="worker-1",
        ttl_seconds=30,
        min_fencing_token=10,
    )
    assert coord.last_backend == "redis"
    assert lease1.lock_key.startswith("eaop:ai:orch:lock:")
    assert lease1.fencing_token == 11

    # Wrong owner_token CANNOT release or renew
    from app.runtime.coordinator import OrchLease
    forged = OrchLease(
        orch_run_id=lease1.orch_run_id,
        lock_key=lease1.lock_key,
        owner_token="forged-owner",
        fencing_token=lease1.fencing_token,
        ttl_seconds=30,
        concurrency_keys=lease1.concurrency_keys,
    )
    assert await coord.release_lease(forged) is False
    assert await coord.heartbeat_lease(forged) is False

    # Valid owner renews and releases cleanly
    assert await coord.heartbeat_lease(lease1) is True
    assert await coord.release_lease(lease1) is True

    # Next acquire gets strictly higher monotonic fencing_token
    lease2 = await coord.acquire_lease(
        tenant_id=tid,
        workflow_id=wfid,
        orch_run_id=rid,
        worker_id="worker-2",
        ttl_seconds=30,
        min_fencing_token=11,
    )
    assert lease2.fencing_token == 12
    assert await coord.release_lease(lease2) is True
    await coord.reset_connection()
