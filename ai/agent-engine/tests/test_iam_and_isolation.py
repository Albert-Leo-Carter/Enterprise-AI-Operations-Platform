"""Categories 7, 11, 12, 20 & 21: IAM RS256 auth, cross-tenant isolation, PG16 FORCE RLS, Append-Only & PII redaction."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.security import redact_sensitive_structure, redact_sensitive_text
from tests.conftest import AGENT_ROOT, RS256TestIssuer


@pytest.mark.asyncio
async def test_iam_auth_rbac_supervisory_readonly_and_cross_tenant_isolation(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    tid_a = uuid4()
    tid_b = uuid4()

    # 1. Missing, invalid, expired, revoked tokens -> 401
    assert (await client.get("/api/v1/ai/agents")).status_code == 401
    assert (await client.get("/api/v1/ai/agents", headers={"Authorization": "Bearer invalid.jwt"})).status_code == 401
    exp_tok, _ = rs256_issuer.mint_token(tenant_id=tid_a, tenant_code="sub_a", expired=True)
    assert (await client.get("/api/v1/ai/agents", headers={"Authorization": f"Bearer {exp_tok}"})).status_code == 401

    rev_tok, _ = rs256_issuer.mint_token(tenant_id=tid_a, tenant_code="sub_a")
    rs256_issuer.revoked_tokens.add(rev_tok)
    assert (await client.get("/api/v1/ai/agents", headers={"Authorization": f"Bearer {rev_tok}"})).status_code == 401

    # 2. X-Tenant-Id spoofing -> 403
    tok_a, _ = rs256_issuer.mint_token(tenant_id=tid_a, tenant_code="sub_a", roles=["TENANT_ADMIN"])
    tok_b, _ = rs256_issuer.mint_token(tenant_id=tid_b, tenant_code="sub_b", roles=["TENANT_ADMIN"])
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}
    assert (await client.get("/api/v1/ai/agents", headers={**h_a, "X-Tenant-Id": str(tid_b)})).status_code == 403

    # 3. Group HQ supervisory view is strictly READ-ONLY
    sup_tok, _ = rs256_issuer.mint_token(
        tenant_id=tid_a, tenant_code="sub_a", roles=["GROUP_HQ_SUPERVISORY_VIEW"], is_hq_supervisory=True
    )
    assert (await client.get("/api/v1/ai/agents", headers={"Authorization": f"Bearer {sup_tok}"})).status_code == 200
    assert (
        await client.post(
            "/api/v1/ai/agents",
            headers={"Authorization": f"Bearer {sup_tok}"},
            json={"agent_code": "blocked", "agent_name": "Blocked"},
        )
    ).status_code == 403

    # 4. Ordinary business user CANNOT create or modify platform/tenant Agent definitions (403)
    biz_tok, _ = rs256_issuer.mint_token(tenant_id=tid_a, tenant_code="sub_a", roles=["FINANCE_OPERATOR"])
    assert (
        await client.post(
            "/api/v1/ai/agents",
            headers={"Authorization": f"Bearer {biz_tok}"},
            json={"agent_code": "unauth", "agent_name": "Unauth"},
        )
    ).status_code == 403

    # 5. Tenant A creates agent + runs it -> Tenant B sees ZERO records and gets 404 on direct UUID access!
    aid_a = (
        await client.post(
            "/api/v1/ai/agents",
            headers=h_a,
            json={"agent_code": "alpha_agent", "agent_name": "Alpha Private Agent"},
        )
    ).json()["data"]["agent_id"]
    run_a = (
        await client.post(
            "/api/v1/ai/runs",
            headers=h_a,
            json={"agent_id": aid_a, "prompt": "Confidential Alpha Analysis for 13812345678"},
        )
    ).json()["data"]
    assert "13812345678" not in str(run_a["input_payload"])  # Phone PII automatically redacted!
    assert "138****5678" in str(run_a["input_payload"])

    assert (await client.get("/api/v1/ai/agents", headers=h_b)).json()["data"] == []
    assert (await client.get("/api/v1/ai/runs", headers=h_b)).json()["data"]["items"] == []
    assert (await client.get(f"/api/v1/ai/agents/{aid_a}", headers=h_b)).status_code == 404
    assert (await client.get(f"/api/v1/ai/runs/{run_a['run_id']}", headers=h_b)).status_code == 404
    assert (await client.get(f"/api/v1/ai/runs/{run_a['run_id']}/events", headers=h_b)).json()["data"] == []

    # 6. Append-Only audit HTTP surface has NO DELETE endpoints (405)
    assert (await client.delete(f"/api/v1/ai/runs/{run_a['run_id']}/events", headers=h_a)).status_code == 405
    assert (await client.delete(f"/api/v1/ai/runs/{run_a['run_id']}/tool-calls", headers=h_a)).status_code == 405

    # Health & Prometheus metrics
    assert (await client.get("/health/live")).status_code == 200
    assert (await client.get("/health/ready")).json()["database"] == "ok"
    assert (await client.get("/metrics")).status_code == 200


def test_sensitive_data_redaction_strips_tokens_keys_and_pii() -> None:
    text_in = "Contact 13987654321 using sk-secret-abcdef123456 and Bearer eyJhbGciOiJSUzI1NiJ9.aaaaaa111111.bbbbbb222222"
    red = redact_sensitive_text(text_in)
    assert "13987654321" not in red
    assert "sk-secret-abcdef123456" not in red
    assert "eyJhbGciOiJSUzI1NiJ9" not in red

    struct = redact_sensitive_structure({"api_key": "raw-val", "nested": {"password": "p1", "note": "ok"}})
    assert struct["api_key"] == "[REDACTED]"
    assert struct["nested"]["password"] == "[REDACTED]"
    assert struct["nested"]["note"] == "ok"


def test_alembic_0002_upgrade_downgrade_and_pg16_force_rls_ddl() -> None:
    mig_path = AGENT_ROOT / "migrations" / "versions" / "0002_init_agent_engine.py"
    src = mig_path.read_text(encoding="utf-8")
    for tbl in (
        "agent_definitions",
        "agent_versions",
        "agent_tools",
        "agent_runs",
        "agent_checkpoints",
        "agent_run_events",
        "agent_tool_calls",
        "agent_approvals",
        "agent_session_memories",
    ):
        assert f'"{tbl}"' in src
    assert "ENABLE ROW LEVEL SECURITY" in src
    assert "FORCE ROW LEVEL SECURITY" in src
    assert "BEFORE UPDATE OR DELETE ON" in src
    assert "eaop_agent_prevent_audit_mutation" in src

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "agent_alembic.db"
        cfg = Config(str(AGENT_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(AGENT_ROOT / "migrations"))
        prev = os.environ.get("MIGRATION_DATABASE_URL")
        try:
            os.environ["MIGRATION_DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
            command.upgrade(cfg, "head")
            command.downgrade(cfg, "base")
            command.upgrade(cfg, "head")
        finally:
            if prev is not None:
                os.environ["MIGRATION_DATABASE_URL"] = prev
            else:
                os.environ.pop("MIGRATION_DATABASE_URL", None)


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("AI_PG16_TEST_APP_URL"), reason="Live PG16 FORCE RLS test requires AI_PG16_TEST_APP_URL")
async def test_live_pg16_agent_force_rls_and_append_only_triggers() -> None:
    """Verify real PG16 FORCE RLS, Append-Only UPDATE/DELETE triggers, and LangGraph Checkpoint persistence."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.core.rls import apply_async_agent_rls_context
    from app.models.agent import AgentDefinition, AgentRun
    from app.runtime.checkpointer import EAOPDatabaseCheckpointSaver

    app_url = os.environ["AI_PG16_TEST_APP_URL"]
    engine = create_async_engine(app_url)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    tid_a, tid_b = uuid4(), uuid4()
    ev_id, tc_id, uid = uuid4(), uuid4(), uuid4()
    try:
        # 1. Tenant A creates AgentDefinition + AgentRun + persists a real LangGraph checkpoint under NOBYPASSRLS
        async with session_factory() as session:
            await apply_async_agent_rls_context(session, tid_a)
            agent = AgentDefinition(
                tenant_id=tid_a,
                agent_code=f"pg16_rls_{tid_a.hex[:8]}",
                agent_name="PG16 RLS Verification Agent",
                status="ACTIVE",
                created_by=uid,
            )
            session.add(agent)
            await session.flush()

            run = AgentRun(
                tenant_id=tid_a,
                agent_id=agent.id,
                agent_code=agent.agent_code,
                agent_version=1,
                user_id=uid,
                trace_id=f"agtr-pg16-{tid_a.hex[:8]}",
                status="RUNNING",
                input_payload={"prompt": "PG16 checkpoint isolation check"},
            )
            session.add(run)
            await session.commit()
            # Regression check: post-commit session.refresh MUST re-apply PG16 FORCE RLS via Session.after_begin
            await session.refresh(agent)
            await session.refresh(run)
            agent_id, run_id = agent.id, run.id

        saver_a = EAOPDatabaseCheckpointSaver(session_factory, tenant_id=tid_a, run_id=run_id)
        chk_cfg = {"configurable": {"thread_id": str(run_id), "checkpoint_ns": ""}}
        sample_chk = {
            "v": 1,
            "id": f"chk-pg16-{run_id.hex[:8]}",
            "ts": "2026-12-25T00:00:00+00:00",
            "channel_values": {
                "agent_version": 1,
                "status": "RUNNING",
                "current_node": "reason_model",
                "step_count": 1,
                "messages": [{"role": "user", "content": "PG16 check"}],
            },
            "channel_versions": {"status": 1},
            "versions_seen": {},
        }
        await saver_a.aput(chk_cfg, sample_chk, {"source": "loop", "step": 1}, {"status": 1})
        restored_a = await saver_a.aget_tuple(chk_cfg)
        assert restored_a is not None
        assert restored_a.checkpoint["channel_values"]["agent_version"] == 1
        assert restored_a.checkpoint["channel_values"]["current_node"] == "reason_model"

        # 2. Tenant A inserts Append-Only audit rows & verifies UPDATE + DELETE blocked via SAVEPOINT (outer tx stays intact!)
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(tid_a)})
            await conn.execute(
                text(
                    """
                    INSERT INTO agent_run_events (
                        id, tenant_id, run_id, agent_id, user_id, trace_id, event_type,
                        node_name, step_number, status, latency_ms, tokens, payload, created_at
                    ) VALUES (
                        :id, :tid, :rid, :aid, :uid, 'agtr-rls', 'NODE_COMPLETED',
                        'reason_model', 1, 'SUCCEEDED', 10, 50, '{}'::json, now()
                    )
                    """
                ),
                {"id": str(ev_id), "tid": str(tid_a), "rid": str(run_id), "aid": str(agent_id), "uid": str(uid)},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO agent_tool_calls (
                        id, tenant_id, run_id, agent_id, tool_name, tool_type, user_id, trace_id,
                        step_number, input_args, output_summary, status, duration_ms, created_at
                    ) VALUES (
                        :id, :tid, :rid, :aid, 'reconcile_summary_query', 'FUNCTION_CALLING', :uid, 'agtr-rls',
                        1, '{}'::json, '{}'::json, 'SUCCEEDED', 5, now()
                    )
                    """
                ),
                {"id": str(tc_id), "tid": str(tid_a), "rid": str(run_id), "aid": str(agent_id), "uid": str(uid)},
            )

            # Append-Only triggers MUST reject UPDATE and DELETE on BOTH audit tables without aborting committed rows!
            with pytest.raises(Exception):
                async with conn.begin_nested():
                    await conn.execute(text("UPDATE agent_run_events SET tokens = 0 WHERE id = :id"), {"id": str(ev_id)})
            with pytest.raises(Exception):
                async with conn.begin_nested():
                    await conn.execute(text("DELETE FROM agent_run_events WHERE id = :id"), {"id": str(ev_id)})
            with pytest.raises(Exception):
                async with conn.begin_nested():
                    await conn.execute(text("UPDATE agent_tool_calls SET status = 'FAILED' WHERE id = :id"), {"id": str(tc_id)})
            with pytest.raises(Exception):
                async with conn.begin_nested():
                    await conn.execute(text("DELETE FROM agent_tool_calls WHERE id = :id"), {"id": str(tc_id)})

        # 3. Verify Tenant A sees its committed rows, while Tenant B sees strictly 0 rows & None checkpoint under FORCE RLS!
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(tid_a)})
            assert await conn.scalar(text("SELECT count(*) FROM agent_run_events WHERE id = :id"), {"id": str(ev_id)}) == 1
            assert await conn.scalar(text("SELECT count(*) FROM agent_tool_calls WHERE id = :id"), {"id": str(tc_id)}) == 1

        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": str(tid_b)})
            assert await conn.scalar(text("SELECT count(*) FROM agent_run_events WHERE id = :id"), {"id": str(ev_id)}) == 0
            assert await conn.scalar(text("SELECT count(*) FROM agent_tool_calls WHERE id = :id"), {"id": str(tc_id)}) == 0
            assert await conn.scalar(text("SELECT count(*) FROM agent_runs WHERE id = :id"), {"id": str(run_id)}) == 0
            assert await conn.scalar(text("SELECT count(*) FROM agent_checkpoints WHERE run_id = :rid"), {"rid": str(run_id)}) == 0

        saver_b = EAOPDatabaseCheckpointSaver(session_factory, tenant_id=tid_b, run_id=run_id)
        assert await saver_b.aget_tuple(chk_cfg) is None
    finally:
        await engine.dispose()
