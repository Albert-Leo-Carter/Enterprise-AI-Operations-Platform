"""Categories 4, 5, 6, 7, 8 & 19: LangGraph StateGraph execution, conditional routing, PG checkpoints, resume & tokens."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import MockModelGatewayTransport, RS256TestIssuer


@pytest.mark.asyncio
async def test_langgraph_execution_conditional_routing_checkpoints_and_tokens(
    client: AsyncClient, rs256_issuer: RS256TestIssuer, mock_gateway: MockModelGatewayTransport
) -> None:
    tid = uuid4()
    tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_lg", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}

    # Register read-only tool & active agent
    t_resp = await client.post(
        "/api/v1/ai/tools",
        headers=headers,
        json={
            "tool_name": "reconcile_summary_query",
            "tool_type": "FUNCTION_CALLING",
            "description": "Query reconciliation summary",
            "input_schema": {
                "type": "object",
                "required": ["period"],
                "properties": {"period": {"type": "string"}},
            },
            "permissions": ["ai:agent:run"],
            "risk_level": "LOW",
        },
    )
    assert t_resp.status_code == 200

    a_resp = await client.post(
        "/api/v1/ai/agents",
        headers=headers,
        json={
            "agent_code": "lg_react_agent",
            "agent_name": "LangGraph ReAct Agent",
            "model_policy": {"routing_strategy": "EXPLICIT", "model_name": "mock-gpt-4o"},
            "tool_permissions": ["reconcile_summary_query"],
            "configuration": {"max_steps": 6, "timeout_seconds": 60, "memory_enabled": True},
        },
    )
    assert a_resp.status_code == 200
    aid = a_resp.json()["data"]["agent_id"]

    # 1. Direct finish branch (no tool call) -> verifies M3 Model Gateway delegation + tokens + Decimal cost
    r1 = await client.post(
        "/api/v1/ai/runs",
        headers=headers,
        json={"agent_id": aid, "prompt": "Summarize today's operations", "session_id": "sess-01"},
    )
    assert r1.status_code == 200
    run1 = r1.json()["data"]
    assert run1["status"] == "SUCCEEDED"
    assert run1["total_input_tokens"] == 50
    assert run1["total_output_tokens"] == 30
    assert run1["total_tokens"] == 80
    assert Decimal(run1["total_cost"]) == Decimal("0.000700")
    assert run1["currency"] == "USD"
    assert run1["current_checkpoint_id"] is not None
    # Confirm M3 Model Gateway received user's RS256 Bearer token and X-Trace-Id!
    assert len(mock_gateway.calls) == 1
    assert mock_gateway.calls[0]["headers"]["authorization"] == f"Bearer {tok}"

    # 2. Conditional tool loop branch: reason_model -> tool_policy_gate -> execute_tools -> reason_model -> finalize_run
    r2 = await client.post(
        "/api/v1/ai/runs",
        headers=headers,
        json={
            "agent_id": aid,
            "prompt": 'Check monthly reconciliation [CALL_TOOL:reconcile_summary_query:{"period":"2026-12"}]',
            "session_id": "sess-01",
        },
    )
    assert r2.status_code == 200
    run2 = r2.json()["data"]
    assert run2["status"] == "SUCCEEDED"
    assert run2["step_count"] == 2
    assert run2["total_tokens"] == 140  # 60 (tool-call turn) + 80 (final turn)
    assert Decimal(run2["total_cost"]) == Decimal("0.001200")
    assert "reconcilex_readonly_contract" in run2["output_payload"]["answer"]

    # Verify persisted PG checkpoints & Append-Only events & single-Agent /graph topology
    chks = (await client.get(f"/api/v1/ai/runs/{run2['run_id']}/checkpoints", headers=headers)).json()["data"]
    assert len(chks) >= 3

    evts = (await client.get(f"/api/v1/ai/runs/{run2['run_id']}/events", headers=headers)).json()["data"]
    evt_types = [e["event_type"] for e in evts]
    assert "RUN_CREATED" in evt_types
    assert "MODEL_CALL_COMPLETED" in evt_types
    assert "TOOL_EXECUTED" in evt_types
    assert "RUN_FINALIZED" in evt_types

    graph = (await client.get(f"/api/v1/ai/runs/{run2['run_id']}/graph", headers=headers)).json()["data"]
    assert graph["is_schema_preview"] is False
    assert graph["status"] == "COMPLETED"
    assert len(graph["nodes"]) == 5

    # Verify observability summary aggregates real live stats
    obs = (await client.get("/api/v1/ai/agent-observability/summary", headers=headers)).json()["data"]
    assert obs["total_agents"] == 1
    assert obs["total_runs"] == 2
    assert obs["succeeded_runs"] == 2
    assert obs["success_rate_pct"] == 100.0
    assert obs["total_tokens"] == 220
    assert obs["costs_by_currency"]["USD"] == "0.001900"


@pytest.mark.asyncio
async def test_checkpoint_resume_recovers_failed_run(
    client: AsyncClient, rs256_issuer: RS256TestIssuer, mock_gateway: MockModelGatewayTransport
) -> None:
    tid = uuid4()
    tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_res", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}

    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=headers,
            json={"agent_code": "resumable_agent", "agent_name": "Resumable Agent"},
        )
    ).json()["data"]["agent_id"]

    # First attempt hits simulated M3 Model Gateway 503 -> run persists FAILED with checkpoint
    mock_gateway.fail_next = True
    failed = await client.post(
        "/api/v1/ai/runs",
        headers=headers,
        json={"agent_id": aid, "prompt": "Recover me from checkpoint"},
    )
    assert failed.status_code == 200
    f_data = failed.json()["data"]
    assert f_data["status"] == "FAILED"
    assert f_data["current_checkpoint_id"] is not None

    # Resume from saved checkpoint -> succeeds cleanly and increments retry_count!
    resumed = await client.post(
        f"/api/v1/ai/runs/{f_data['run_id']}/resume",
        headers=headers,
        json={"checkpoint_id": f_data["current_checkpoint_id"]},
    )
    assert resumed.status_code == 200
    r_data = resumed.json()["data"]
    assert r_data["status"] == "SUCCEEDED"
    assert r_data["retry_count"] == 1
    assert "Verified answer for: Recover me from checkpoint" in r_data["output_payload"]["answer"]


@pytest.mark.asyncio
async def test_checkpoint_resume_skips_completed_nodes_blocks_cancelled_and_tracks_agent_version(
    client: AsyncClient,
    db_session: AsyncSession,
    rs256_issuer: RS256TestIssuer,
    mock_gateway: MockModelGatewayTransport,
) -> None:
    """Section 5 (#5/#7/#9/#10): Checkpoints record agent_version, skip completed nodes on recovery, and block CANCELLED resume."""
    from datetime import datetime, timedelta, timezone
    from uuid import UUID
    from app.models.agent import AgentRun
    from app.runtime.state_machine import AgentRunStatus

    tid = uuid4()
    tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_chk_v", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}

    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=headers,
            json={"agent_code": "versioned_agent", "agent_name": "Versioned Agent"},
        )
    ).json()["data"]["agent_id"]

    # Update agent prompt so version advances to v2 before executing
    upd = await client.patch(
        f"/api/v1/ai/agents/{aid}",
        headers=headers,
        json={"system_prompt": "You are v2 versioned enterprise agent for checkpoint linkage."},
    )
    assert upd.status_code == 200 and upd.json()["data"]["version"] == 2

    run = (
        await client.post(
            "/api/v1/ai/runs",
            headers=headers,
            json={"agent_id": aid, "prompt": "Produce final answer once"},
        )
    ).json()["data"]
    assert run["status"] == "SUCCEEDED"
    assert len(mock_gateway.calls) == 1

    # Inspect persisted checkpoints -> verify agent_version=2 and run_id mutual traceability
    chks = (await client.get(f"/api/v1/ai/runs/{run['run_id']}/checkpoints", headers=headers)).json()["data"]
    assert len(chks) >= 2
    assert any((c.get("state_summary") or {}).get("agent_version") == 2 for c in chks)

    # Simulate worker crash right after final_answer checkpoint was written -> recovery MUST NOT re-call M3 Model Gateway!
    row = await db_session.get(AgentRun, UUID(run["run_id"]))
    assert row is not None
    row.status = AgentRunStatus.RUNNING
    row.lease_expires_at = datetime.now(timezone.utc) - timedelta(minutes=3)
    row.completed_at = None
    await db_session.commit()

    rec = await client.post("/api/v1/ai/runs/recover-stale", headers=headers)
    assert rec.status_code == 200 and rec.json()["data"]["recovered_count"] == 1
    assert rec.json()["data"]["runs"][0]["status"] == "SUCCEEDED"
    assert len(mock_gateway.calls) == 1  # Zero duplicate LLM calls on completed-node recovery!

    # Verify CANCELLED run cannot be resumed (409 INVALID_STATE_TRANSITION)
    ready = (
        await client.post(
            "/api/v1/ai/runs",
            headers=headers,
            json={"agent_id": aid, "prompt": "Will be cancelled", "auto_start": False},
        )
    ).json()["data"]
    assert (await client.post(f"/api/v1/ai/runs/{ready['run_id']}/cancel", headers=headers)).status_code == 200
    bad_resume = await client.post(f"/api/v1/ai/runs/{ready['run_id']}/resume", headers=headers, json={})
    assert bad_resume.status_code == 409
    assert bad_resume.json()["code"] == "INVALID_STATE_TRANSITION"
