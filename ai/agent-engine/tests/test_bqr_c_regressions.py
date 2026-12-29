"""EAOP BQR-C Regression Suite for Agent Engine (AI01, AI03, AI08, AI10)."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.model_gateway import GatewayModelResult, ModelGatewayClient
from app.core.errors import AgentErrorCode, AgentEngineError
from app.core.iam_auth import AgentIdentity
from app.models.agent import AgentApproval, AgentRun, AgentRunEvent
from app.runtime.context_manager import load_short_term_session_context, save_short_term_session_summary
from app.runtime.coordinator import RunCoordinator
from app.runtime.state_machine import AgentRunStatus, transition_run_status
from app.services import run_service
from tests.conftest import RS256TestIssuer


@pytest.mark.asyncio
async def test_ai01_same_tenant_cross_user_short_term_memory_isolation_and_memory_disabled(
    client: AsyncClient, db_session: AsyncSession, rs256_issuer: RS256TestIssuer
) -> None:
    """AI01: Two users in the SAME tenant using the SAME session_id must have zero short-term memory cross-read,
    and memory_enabled=False must forbid reading even the user's own session memory."""
    tid = uuid4()
    tok_a, uid_a = rs256_issuer.mint_token(
        tenant_id=tid, tenant_code="sub_ai01", roles=["TENANT_ADMIN"], email="alice@sub.test"
    )
    tok_b, uid_b = rs256_issuer.mint_token(
        tenant_id=tid, tenant_code="sub_ai01", roles=["TENANT_ADMIN"], email="bob@sub.test"
    )
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}

    # 1. Agent with memory_enabled=True
    ag_on = (
        await client.post(
            "/api/v1/ai/agents",
            headers=h_a,
            json={
                "agent_code": "mem_isolated_agent",
                "agent_name": "Memory Isolated Agent",
                "configuration": {"memory_enabled": True},
            },
        )
    ).json()["data"]
    aid_on = ag_on["agent_id"]

    # User A runs with shared session_id -> persists short-term summary for User A
    r_a1 = await client.post(
        "/api/v1/ai/runs",
        headers=h_a,
        json={"agent_id": aid_on, "prompt": "Alice secret project Alpha-99", "session_id": "shared-sess-01"},
    )
    assert r_a1.status_code == 200
    assert r_a1.json()["data"]["status"] == "SUCCEEDED"

    # Direct context_manager check: User A sees own memory; User B sees empty string; memory_enabled=False sees empty!
    ctx_a = await load_short_term_session_context(
        db_session,
        tenant_id=tid,
        user_id=uid_a,
        agent_id=UUID(aid_on),
        session_id="shared-sess-01",
        memory_enabled=True,
    )
    assert "Alice secret project Alpha-99" in ctx_a

    ctx_b = await load_short_term_session_context(
        db_session,
        tenant_id=tid,
        user_id=uid_b,
        agent_id=UUID(aid_on),
        session_id="shared-sess-01",
        memory_enabled=True,
    )
    assert ctx_b == ""

    ctx_a_disabled = await load_short_term_session_context(
        db_session,
        tenant_id=tid,
        user_id=uid_a,
        agent_id=UUID(aid_on),
        session_id="shared-sess-01",
        memory_enabled=False,
    )
    assert ctx_a_disabled == ""

    # End-to-end run check: User B runs with identical session_id -> prepare_context must have has_session_context=False
    r_b1 = await client.post(
        "/api/v1/ai/runs",
        headers=h_b,
        json={"agent_id": aid_on, "prompt": "Bob independent query", "session_id": "shared-sess-01"},
    )
    assert r_b1.status_code == 200
    ev_b1 = (
        await client.get(f"/api/v1/ai/runs/{r_b1.json()['data']['run_id']}/events", headers=h_b)
    ).json()["data"]
    prep_b1 = next(e for e in ev_b1 if e["node_name"] == "prepare_context" and e["event_type"] == "NODE_COMPLETED")
    assert prep_b1["payload"]["has_session_context"] is False

    # User A running again on same session_id DOES see their own context
    r_a2 = await client.post(
        "/api/v1/ai/runs",
        headers=h_a,
        json={"agent_id": aid_on, "prompt": "Alice follow-up", "session_id": "shared-sess-01"},
    )
    assert r_a2.status_code == 200
    ev_a2 = (
        await client.get(f"/api/v1/ai/runs/{r_a2.json()['data']['run_id']}/events", headers=h_a)
    ).json()["data"]
    prep_a2 = next(e for e in ev_a2 if e["node_name"] == "prepare_context" and e["event_type"] == "NODE_COMPLETED")
    assert prep_a2["payload"]["has_session_context"] is True

    # 2. Agent with memory_enabled=False: even if a memory row exists for User A, prepare_context must NOT read it
    ag_off = (
        await client.post(
            "/api/v1/ai/agents",
            headers=h_a,
            json={
                "agent_code": "mem_disabled_agent",
                "agent_name": "Memory Disabled Agent",
                "configuration": {"memory_enabled": False},
            },
        )
    ).json()["data"]
    aid_off = ag_off["agent_id"]

    await save_short_term_session_summary(
        db_session,
        tenant_id=tid,
        user_id=uid_a,
        agent_id=UUID(aid_off),
        session_id="disabled-sess-01",
        summary_text="Pre-existing summary that must not be read when memory_enabled=False",
    )
    await db_session.commit()

    r_off = await client.post(
        "/api/v1/ai/runs",
        headers=h_a,
        json={"agent_id": aid_off, "prompt": "Should ignore memory", "session_id": "disabled-sess-01"},
    )
    assert r_off.status_code == 200
    ev_off = (
        await client.get(f"/api/v1/ai/runs/{r_off.json()['data']['run_id']}/events", headers=h_a)
    ).json()["data"]
    prep_off = next(e for e in ev_off if e["node_name"] == "prepare_context" and e["event_type"] == "NODE_COMPLETED")
    assert prep_off["payload"]["has_session_context"] is False


@pytest.mark.asyncio
async def test_ai03_cancel_waiting_run_atomically_cancels_pending_approvals(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    """AI03: Cancelling a WAITING run atomically transitions associated PENDING approvals to CANCELLED."""
    tid = uuid4()
    tok_init, _ = rs256_issuer.mint_token(
        tenant_id=tid, tenant_code="sub_ai03", roles=["TENANT_ADMIN"], email="init@sub.test"
    )
    tok_rev, _ = rs256_issuer.mint_token(
        tenant_id=tid, tenant_code="sub_ai03", roles=["TENANT_ADMIN"], email="rev@sub.test"
    )
    h_init = {"Authorization": f"Bearer {tok_init}"}
    h_rev = {"Authorization": f"Bearer {tok_rev}"}

    # Register high-risk tool requiring approval
    assert (
        await client.post(
            "/api/v1/ai/tools",
            headers=h_init,
            json={
                "tool_name": "high_erp_post",
                "tool_type": "FUNCTION_CALLING",
                "description": "High risk ERP post",
                "permissions": ["ai:agent:run"],
                "risk_level": "HIGH",
                "requires_approval": True,
                "execution_config": {"handler": "erp_writeback_action"},
                "enabled": True,
            },
        )
    ).status_code == 200

    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=h_init,
            json={
                "agent_code": "cancel_hitl_agent",
                "agent_name": "Cancel HITL Agent",
                "tool_permissions": ["high_erp_post"],
            },
        )
    ).json()["data"]["agent_id"]

    # Create run that enters WAITING with PENDING approval
    run_resp = await client.post(
        "/api/v1/ai/runs",
        headers=h_init,
        json={
            "agent_id": aid,
            "prompt": '[CALL_TOOL:high_erp_post:{"order_no":"ORD-901","amount":"5000"}]',
        },
    )
    assert run_resp.status_code == 200
    run_data = run_resp.json()["data"]
    assert run_data["status"] == "WAITING"
    run_id = run_data["run_id"]
    ap_id = run_data["output_payload"]["waiting_approval_id"]
    assert ap_id

    # Manual /resume while PENDING must still be rejected with 409 (W4 regression guard)
    res_409 = await client.post(f"/api/v1/ai/runs/{run_id}/resume", headers=h_init, json={})
    assert res_409.status_code == 409

    # Cancel the WAITING run
    cancel_resp = await client.post(f"/api/v1/ai/runs/{run_id}/cancel", headers=h_init)
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["data"]["status"] == "CANCELLED"

    # Associated approval MUST now be CANCELLED (not PENDING)
    approvals = (await client.get("/api/v1/ai/approvals", headers=h_init)).json()["data"]
    ap_row = next(a for a in approvals if a["id"] == ap_id)
    assert ap_row["status"] == "CANCELLED"

    # Observability summary must show 0 pending approvals
    summary = (await client.get("/api/v1/ai/agent-observability/summary", headers=h_init)).json()["data"]
    assert summary["pending_approvals"] == 0

    # Reviewer trying to approve the cancelled approval must receive 409 Conflict
    late_review = await client.post(
        f"/api/v1/ai/approvals/{ap_id}/review",
        headers=h_rev,
        json={"decision": "APPROVED", "comment": "Late attempt", "auto_resume": True},
    )
    assert late_review.status_code == 409


@pytest.mark.asyncio
async def test_ai08_retry_clears_stale_error_fields_and_excludes_from_failure_breakdown(
    db_session: AsyncSession, db_engine
) -> None:
    """AI08: When a FAILED run is retried to RUNNING/SUCCEEDED, error_code/error_message are cleared on AgentRun,
    historical errors stay in AgentRunEvent, and failure_breakdown counts only final FAILED/TIMEOUT runs."""
    session_factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    tid = uuid4()
    uid = uuid4()
    identity = AgentIdentity(
        user_id=uid,
        tenant_id=tid,
        tenant_code="sub_ai08",
        tenant_type="SUBSIDIARY",
        email="ai08@sub.test",
        display_name="AI08 User",
        application_id="eaop_console",
        roles=("TENANT_ADMIN",),
        permissions=frozenset({"ai:agent:read", "ai:agent:manage", "ai:agent:run"}),
        raw_bearer_token="tok",
        trace_id="tr-ai08",
        is_hq_supervisory=False,
    )

    from app.services import registry_service

    agent, _ = await registry_service.register_agent(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        application_id="eaop_console",
        agent_code="retry_clear_agent",
        agent_name="Retry Clear Agent",
        description="Tests AI08",
        agent_type="SINGLE_REACT",
        system_prompt="You are helpful.",
        system_prompt_version="v1",
        model_policy={},
        tool_permissions=[],
        configuration={"max_steps": 6, "timeout_seconds": 60},
        status="ACTIVE",
    )

    class _FlakyModelClient(ModelGatewayClient):
        def __init__(self) -> None:
            super().__init__(base_url="http://mock", allow_mock_fallback=True)
            self.calls = 0

        async def chat_completion(self, **kwargs) -> GatewayModelResult:
            self.calls += 1
            if self.calls == 1:
                raise AgentEngineError("Transient upstream 503", code=AgentErrorCode.MODEL_GATEWAY_ERROR, status_code=502)
            return GatewayModelResult(
                request_id="req-ok-2",
                model_name="mock-gpt-4o",
                provider_type="mock",
                content="Recovered answer after retry",
                finish_reason="stop",
                input_tokens=20,
                output_tokens=10,
                total_tokens=30,
            )

    flaky = _FlakyModelClient()
    coord = RunCoordinator(redis_url="")

    # First attempt fails with MODEL_GATEWAY_ERROR
    run, _ = await run_service.create_run(
        db_session,
        identity=identity,
        agent_id=agent.id,
        prompt="Run flaky task",
        auto_start=True,
        session_factory=session_factory,
        coordinator=coord,
        model_client=flaky,
    )
    assert run.status == AgentRunStatus.FAILED
    assert run.error_code == AgentErrorCode.MODEL_GATEWAY_ERROR
    assert run.error_message is not None

    # Before retry: failure_breakdown has MODEL_GATEWAY_ERROR: 1
    summary_before = await run_service.get_agent_observability_summary(db_session, tenant_id=tid)
    assert summary_before["failed_runs"] == 1
    assert summary_before["failure_breakdown"] == [{"error_code": str(AgentErrorCode.MODEL_GATEWAY_ERROR), "count": 1}]

    # Retry / resume succeeds
    resumed = await run_service.resume_run(
        db_session,
        identity=identity,
        run_id=run.id,
        session_factory=session_factory,
        coordinator=coord,
        model_client=flaky,
    )
    assert resumed.status == AgentRunStatus.SUCCEEDED
    assert resumed.error_code is None
    assert resumed.error_message is None

    # Historical error MUST still be preserved in append-only event log
    events = (
        await db_session.scalars(
            select(AgentRunEvent).where(AgentRunEvent.tenant_id == tid, AgentRunEvent.run_id == run.id)
        )
    ).all()
    assert any(e.event_type == "MODEL_CALL_FAILED" and e.error_message for e in events)

    # After retry succeeds: failure_breakdown must be empty!
    summary_after = await run_service.get_agent_observability_summary(db_session, tenant_id=tid)
    assert summary_after["succeeded_runs"] == 1
    assert summary_after["failed_runs"] == 0
    assert summary_after["failure_breakdown"] == []


@pytest.mark.asyncio
async def test_ai10_list_runs_supports_run_id_search_and_pagination(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    """AI10: GET /api/v1/ai/runs supports server-side pagination and searching by run_id (full or prefix)."""
    tid = uuid4()
    tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_ai10", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}

    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=headers,
            json={"agent_code": "paginated_agent", "agent_name": "Paginated Agent"},
        )
    ).json()["data"]["agent_id"]

    created_ids: list[str] = []
    for i in range(3):
        resp = await client.post(
            "/api/v1/ai/runs",
            headers=headers,
            json={"agent_id": aid, "prompt": f"Run #{i}"},
        )
        assert resp.status_code == 200
        created_ids.append(resp.json()["data"]["run_id"])

    # Pagination: page=1, page_size=2 -> 2 items, total=3
    p1 = (await client.get("/api/v1/ai/runs", headers=headers, params={"page": 1, "page_size": 2})).json()["data"]
    assert p1["total"] == 3
    assert len(p1["items"]) == 2
    p2 = (await client.get("/api/v1/ai/runs", headers=headers, params={"page": 2, "page_size": 2})).json()["data"]
    assert p2["total"] == 3
    assert len(p2["items"]) == 1

    # Search by prefix of run_id
    target_id = created_ids[1]
    prefix = target_id[:12]
    search_res = (
        await client.get("/api/v1/ai/runs", headers=headers, params={"run_id": prefix, "page": 1, "page_size": 20})
    ).json()["data"]
    assert search_res["total"] == 1
    assert len(search_res["items"]) == 1
    assert search_res["items"][0]["run_id"] == target_id
