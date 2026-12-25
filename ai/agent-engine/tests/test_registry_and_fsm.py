"""Categories 1, 2 & 3: Agent Registry, Versioning, Prompt Secret Blocking, and Strict 9-State Lifecycle FSM."""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.core.errors import ConflictError, InvalidStateTransitionError
from app.models.agent import AgentRun
from app.runtime.state_machine import ALLOWED_TRANSITIONS, AgentRunStatus, transition_run_status, validate_transition
from tests.conftest import RS256TestIssuer


def test_nine_state_lifecycle_fsm_enforces_legal_transitions_and_fencing() -> None:
    expected_states = {
        "DRAFT",
        "READY",
        "QUEUED",
        "RUNNING",
        "WAITING",
        "SUCCEEDED",
        "FAILED",
        "CANCELLED",
        "TIMEOUT",
    }
    assert set(ALLOWED_TRANSITIONS.keys()) == expected_states

    # Legal transitions
    for src, dst in [
        ("DRAFT", "READY"),
        ("READY", "QUEUED"),
        ("QUEUED", "RUNNING"),
        ("RUNNING", "WAITING"),
        ("WAITING", "RUNNING"),
        ("RUNNING", "SUCCEEDED"),
        ("RUNNING", "FAILED"),
        ("FAILED", "RUNNING"),
        ("RUNNING", "TIMEOUT"),
        ("TIMEOUT", "RUNNING"),
        ("WAITING", "CANCELLED"),
    ]:
        validate_transition(src, dst)

    # Illegal jumps MUST raise InvalidStateTransitionError (409)
    for src, dst in [
        ("DRAFT", "SUCCEEDED"),
        ("DRAFT", "RUNNING"),
        ("READY", "SUCCEEDED"),
        ("SUCCEEDED", "RUNNING"),
        ("SUCCEEDED", "CANCELLED"),
        ("CANCELLED", "RUNNING"),
        ("CANCELLED", "SUCCEEDED"),
    ]:
        with pytest.raises(InvalidStateTransitionError):
            validate_transition(src, dst)

    # Fencing token mismatch rejects stale worker commits
    run = AgentRun(
        tenant_id=uuid4(),
        agent_id=uuid4(),
        agent_code="test",
        user_id=uuid4(),
        trace_id="t1",
        status=AgentRunStatus.RUNNING,
        fencing_token=3,
    )
    with pytest.raises(ConflictError) as exc:
        transition_run_status(run, AgentRunStatus.SUCCEEDED, expected_fencing_token=2)
    assert exc.value.code == "STALE_FENCING_TOKEN"


@pytest.mark.asyncio
async def test_agent_registry_versioning_and_prompt_secret_guard(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    tid = uuid4()
    tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_reg", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Prompt containing literal API key MUST be rejected (400)
    bad = await client.post(
        "/api/v1/ai/agents",
        headers=headers,
        json={
            "agent_code": "bad_secret_agent",
            "agent_name": "Bad Agent",
            "system_prompt": "Use sk-live-1234567890abcdef to call OpenAI directly.",
        },
    )
    assert bad.status_code == 400

    # 2. Register valid agent (v1)
    created = await client.post(
        "/api/v1/ai/agents",
        headers=headers,
        json={
            "agent_code": "reconcile_analyst",
            "agent_name": "业财对账分析 Agent",
            "description": "负责异常账单只读取证与摘要分析",
            "agent_type": "SINGLE_REACT",
            "system_prompt": "You are a tenant-isolated reconciliation analysis assistant.",
            "system_prompt_version": "v1.0",
            "model_policy": {"routing_strategy": "EXPLICIT", "model_name": "mock-gpt-4o"},
            "tool_permissions": ["reconcile_summary_query"],
            "configuration": {"max_steps": 8, "timeout_seconds": 60},
            "status": "ACTIVE",
        },
    )
    assert created.status_code == 200
    agent = created.json()["data"]
    aid = agent["agent_id"]
    assert agent["version"] == 1
    assert agent["status"] == "ACTIVE"

    # Duplicate code rejected (409)
    dup = await client.post(
        "/api/v1/ai/agents",
        headers=headers,
        json={"agent_code": "reconcile_analyst", "agent_name": "Dup"},
    )
    assert dup.status_code == 409

    # 3. Update prompt & config -> version bumps to 2 and records immutable AgentVersion snapshot
    upd = await client.patch(
        f"/api/v1/ai/agents/{aid}",
        headers=headers,
        json={
            "system_prompt": "Updated prompt v2 with stricter output structure.",
            "system_prompt_version": "v2.0",
            "change_summary": "Tighten reconciliation evidence rules",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["data"]["version"] == 2

    vers = await client.get(f"/api/v1/ai/agents/{aid}/versions", headers=headers)
    assert vers.status_code == 200
    v_items = vers.json()["data"]
    assert len(v_items) == 2
    assert [v["version"] for v in v_items] == [2, 1]

    # 4. Disable agent -> running a DISABLED agent is rejected (409)
    dis = await client.patch(f"/api/v1/ai/agents/{aid}", headers=headers, json={"status": "DISABLED"})
    assert dis.status_code == 200 and dis.json()["data"]["status"] == "DISABLED"
    blocked_run = await client.post(
        "/api/v1/ai/runs",
        headers=headers,
        json={"agent_id": aid, "prompt": "Should fail while disabled"},
    )
    assert blocked_run.status_code == 409
