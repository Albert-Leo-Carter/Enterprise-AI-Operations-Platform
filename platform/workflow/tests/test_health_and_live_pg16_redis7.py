"""Health readiness tests & Live PG16 (NOBYPASSRLS FORCE RLS + HQ Read-Only + Append-Only) + Live Redis 7 gates."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import clear_settings_cache
from app.core.errors import ConflictError, ServiceUnavailableError
from app.core.rls import bind_rls_context
from app.models.workflow import WFDefinition, WFInstance, WFStateEvent
from app.runtime.coordinator import WFCoordinator
from approval_engine.models import ApprDecision, ApprRequest, ApprTask, ApprTemplate

LIVE_PG16_URL = os.environ.get("WF_PG16_TEST_APP_URL", "").strip()
LIVE_REDIS7_URL = os.environ.get("WF_REDIS7_TEST_URL", "").strip()
REQUIRE_LIVE_PG16 = os.environ.get("EAOP_REQUIRE_LIVE_PG16", "0") == "1"


@pytest.mark.asyncio
async def test_health_live_ready_and_prometheus_metrics(wf_env, monkeypatch):
    client = wf_env["client"]

    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert live.json()["service"] == "eaop-workflow-approval-api"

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
    assert "eaop_wf_" in metrics.text
    assert "eaop_appr_" in metrics.text


@pytest.mark.asyncio
async def test_redis_coordinator_prefix_and_fail_closed_unit():
    # Invalid prefix rejected immediately
    with pytest.raises(ValueError, match="eaop:wf:"):
        WFCoordinator(redis_url="", key_prefix="invalid:prefix:")

    # Unreachable Redis MUST fail-closed with 503 ServiceUnavailableError by default
    bad_coord = WFCoordinator(
        redis_url="redis://127.0.0.1:1/4",
        key_prefix="eaop:wf:",
        fail_closed_on_redis_error=True,
    )
    try:
        with pytest.raises(ServiceUnavailableError):
            await bad_coord.acquire_lease(
                tenant_id=uuid4(),
                definition_id=uuid4(),
                instance_id=uuid4(),
                worker_id="unit-fail-closed",
            )
    finally:
        await bad_coord.reset_connection()


@pytest.mark.asyncio
async def test_live_pg16_force_rls_hq_scope_and_append_only():
    if not LIVE_PG16_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but WF_PG16_TEST_APP_URL is unset")
        pytest.skip("Live PG16 not configured (set WF_PG16_TEST_APP_URL to run)")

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

            # 2. Verify Alembic version in eaop_workflow
            ver = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
            assert ver == "0001_init_workflow_approval"

            # 3. Verify all 8 tables enforce FORCE ROW LEVEL SECURITY
            rls_rows = (
                await session.execute(
                    text(
                        """
                        SELECT relname, relrowsecurity, relforcerowsecurity
                        FROM pg_class
                        WHERE relname IN (
                            'wf_definitions', 'wf_instances', 'wf_checkpoints', 'wf_state_events',
                            'appr_templates', 'appr_requests', 'appr_tasks', 'appr_decisions'
                        )
                        """
                    )
                )
            ).all()
            assert len(rls_rows) == 8
            for name, rls_on, force_on in rls_rows:
                assert rls_on is True, f"{name} missing ENABLE ROW LEVEL SECURITY"
                assert force_on is True, f"{name} missing FORCE ROW LEVEL SECURITY"

        tenant_a = uuid4()
        tenant_b = uuid4()
        tenant_hq = uuid4()
        user_a = uuid4()
        reviewer_a = uuid4()
        code_a = f"pg16_wf_{tenant_a.hex[:8]}"

        # 4. Tenant A inserts + Session.after_begin persistence across commit/refresh
        async with session_factory() as sess_a:
            await bind_rls_context(sess_a, tenant_a, is_hq_supervisory=False)
            defn = WFDefinition(
                tenant_id=tenant_a,
                workflow_code=code_a,
                version=1,
                name="PG16 Test Flow",
                nodes_json=[{"node_id": "s", "node_type": "START", "name": "Start"}],
                edges_json=[],
                created_by=user_a,
            )
            sess_a.add(defn)
            await sess_a.flush()

            inst = WFInstance(
                tenant_id=tenant_a,
                definition_id=defn.id,
                workflow_code=code_a,
                workflow_version=1,
                idempotency_key=f"idemp-{code_a}",
                business_key=f"biz-{code_a}",
                status="RUNNING",
                started_by=user_a,
            )
            sess_a.add(inst)
            await sess_a.flush()

            ev = WFStateEvent(
                tenant_id=tenant_a,
                instance_id=inst.id,
                from_status="PENDING",
                to_status="RUNNING",
                event_type="STARTED",
                actor_id=user_a,
                trace_id=f"tr-{code_a}",
                payload_redacted={},
            )
            tpl = ApprTemplate(
                tenant_id=tenant_a,
                template_code=code_a,
                name="PG16 Appr Tpl",
                default_stages_json=[
                    {"stage_order": 1, "name": "L1", "mode": "SERIAL", "required_approvals": 1, "approver_roles": ["APPROVER"]}
                ],
                created_by=user_a,
            )
            sess_a.add_all([ev, tpl])
            await sess_a.flush()

            req = ApprRequest(
                tenant_id=tenant_a,
                template_id=tpl.id,
                template_code=code_a,
                business_key=f"biz-{code_a}",
                idempotency_key=f"appr-idemp-{code_a}",
                title="PG16 Appr",
                snapshot_payload_json={"k": "v"},
                snapshot_sha256="a" * 64,
                requested_by=user_a,
            )
            sess_a.add(req)
            await sess_a.flush()

            task = ApprTask(
                tenant_id=tenant_a,
                request_id=req.id,
                stage_order=1,
                stage_name="L1",
                stage_mode="SERIAL",
                required_approvals=1,
                approver_roles_json=["APPROVER"],
                status="PENDING",
            )
            sess_a.add(task)
            await sess_a.flush()

            dec = ApprDecision(
                tenant_id=tenant_a,
                request_id=req.id,
                task_id=task.id,
                stage_order=1,
                action="APPROVE",
                requested_by=user_a,
                reviewed_by=reviewer_a,
                reviewed_by_roles_json=["APPROVER"],
                snapshot_sha256_verified="a" * 64,
                trace_id=f"tr-{code_a}",
            )
            sess_a.add(dec)
            await sess_a.commit()
            # Post-commit refresh MUST succeed via Session.after_begin
            await sess_a.refresh(inst)
            assert inst.workflow_code == code_a

        # 5. Unbound session returns 0 rows
        async with session_factory() as sess_unbound:
            cnt = (
                await sess_unbound.execute(
                    text("SELECT COUNT(*) FROM wf_instances WHERE workflow_code = :c"), {"c": code_a}
                )
            ).scalar_one()
            assert cnt == 0

        # 6. Tenant B cannot see Tenant A rows & cannot insert for Tenant A
        async with session_factory() as sess_b:
            await bind_rls_context(sess_b, tenant_b, is_hq_supervisory=False)
            cnt_b = (
                await sess_b.execute(
                    text("SELECT COUNT(*) FROM wf_instances WHERE workflow_code = :c"), {"c": code_a}
                )
            ).scalar_one()
            assert cnt_b == 0

            with pytest.raises(DBAPIError):
                sess_b.add(
                    WFDefinition(
                        tenant_id=tenant_a,
                        workflow_code="forged-cross-tenant",
                        version=1,
                        name="Forged",
                        nodes_json=[],
                        edges_json=[],
                        created_by=user_a,
                    )
                )
                await sess_b.commit()
            await sess_b.rollback()

        # 7. HQ Supervisory Read-Only: CAN read Tenant A across subsidiaries, CANNOT write
        async with session_factory() as sess_hq:
            await bind_rls_context(sess_hq, tenant_hq, is_hq_supervisory=True)
            cnt_hq = (
                await sess_hq.execute(
                    text("SELECT COUNT(*) FROM wf_instances WHERE workflow_code = :c"), {"c": code_a}
                )
            ).scalar_one()
            assert cnt_hq == 1

            with pytest.raises(DBAPIError):
                sess_hq.add(
                    WFDefinition(
                        tenant_id=tenant_hq,
                        workflow_code="hq-readonly-blocked",
                        version=1,
                        name="Blocked",
                        nodes_json=[],
                        edges_json=[],
                        created_by=user_a,
                    )
                )
                await sess_hq.commit()
            await sess_hq.rollback()

        # 8. Append-Only enforcement on wf_state_events & appr_decisions
        for tbl in ("wf_state_events", "appr_decisions"):
            async with session_factory() as sess_ao:
                await bind_rls_context(sess_ao, tenant_a, is_hq_supervisory=False)
                with pytest.raises(DBAPIError):
                    await sess_ao.execute(text(f"DELETE FROM {tbl} WHERE trace_id = :t"), {"t": f"tr-{code_a}"})
                    await sess_ao.commit()
                await sess_ao.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_redis7_lua_lease_fencing_and_fail_closed():
    if not LIVE_REDIS7_URL:
        if REQUIRE_LIVE_PG16:
            pytest.fail("EAOP_REQUIRE_LIVE_PG16=1 but WF_REDIS7_TEST_URL is unset")
        pytest.skip("Live Redis 7 not configured (set WF_REDIS7_TEST_URL to run)")

    coord = WFCoordinator(redis_url=LIVE_REDIS7_URL, key_prefix="eaop:wf:", fail_closed_on_redis_error=True)
    tid = uuid4()
    did = uuid4()
    iid = uuid4()
    try:
        status, reason = await coord.probe_health(timeout_seconds=2.0)
        assert status == "ok", f"Redis health failed: {reason}"

        lease1 = await coord.acquire_lease(
            tenant_id=tid, definition_id=did, instance_id=iid, worker_id="w1", ttl_seconds=30, min_fencing_token=10
        )
        assert lease1.lock_key.startswith("eaop:wf:lock:")
        assert lease1.fencing_token == 11

        # Second worker cannot steal active lease
        with pytest.raises(ConflictError):
            await coord.acquire_lease(
                tenant_id=tid, definition_id=did, instance_id=iid, worker_id="w2", ttl_seconds=30
            )

        assert await coord.heartbeat_lease(lease1) is True
        assert await coord.release_lease(lease1) is True

        # Next lease gets strictly higher fencing_token
        lease2 = await coord.acquire_lease(
            tenant_id=tid, definition_id=did, instance_id=iid, worker_id="w2", ttl_seconds=30, min_fencing_token=11
        )
        assert lease2.fencing_token == 12
        assert await coord.release_lease(lease2) is True
    finally:
        await coord.reset_connection()
