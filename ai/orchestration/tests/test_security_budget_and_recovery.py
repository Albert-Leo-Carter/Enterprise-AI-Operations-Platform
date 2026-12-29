"""Security, zero-privilege-escalation, A2A redaction, budget circuit-breaker, cascade cancel & crash recovery tests."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from app.core.db import get_session_factory
from app.core.errors import OrchError, OrchErrorCode
from app.core.ids import utcnow
from app.core.security import sanitize_a2a_payload
from app.models.orchestration import OrchRun
from app.runtime.budget_guard import MultiCurrencyBudgetGuard
from app.runtime.coordinator import OrchCoordinator, reset_orch_coordinator_for_tests


def _hdr(token: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"}
    if extra:
        h.update(extra)
    return h


@pytest.mark.asyncio
async def test_zero_privilege_escalation_and_hq_readonly_lock(orch_env):
    client = orch_env["client"]
    tok_admin = orch_env["tokens"]["admin_a"]
    tok_op = orch_env["tokens"]["operator_a"]
    tok_hq = orch_env["tokens"]["hq_a"]
    tok_b = orch_env["tokens"]["admin_b"]

    # HQ supervisory session CANNOT create workflow (read-only lock)
    hq_create = await client.post(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok_hq),
        json={"workflow_code": "hq_blocked", "workflow_name": "Blocked", "pattern": "DAG_PIPELINE", "graph_spec": {"nodes": []}},
    )
    assert hq_create.status_code == 403

    # Cross-tenant X-Tenant-Id spoofing rejected with 403
    spoof = await client.get(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok_admin, {"X-Tenant-Id": str(orch_env["tenant_b"])}),
    )
    assert spoof.status_code == 403

    # Admin creates workflow requiring `erp:write` permission on node
    wf_resp = await client.post(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok_admin),
        json={
            "workflow_code": "erp_write_dag",
            "workflow_name": "受控写操作编排",
            "pattern": "DAG_PIPELINE",
            "policy_permissions": ["ai:agent:run", "erp:write"],
            "graph_spec": {
                "nodes": [
                    {
                        "node_id": "n_write",
                        "label": "ERP 写入",
                        "agent_code": "erp_write_agent",
                        "required_permissions": ["erp:write"],
                        "requires_write": True,
                    }
                ]
            },
        },
    )
    assert wf_resp.status_code == 201
    wf_id = wf_resp.json()["data"]["id"]

    # Operator lacks `erp:write` -> zero privilege escalation blocks node execution!
    op_run = await client.post(
        "/api/v1/ai/orchestrations/runs",
        headers=_hdr(tok_op),
        json={"workflow_id": wf_id, "goal": "尝试借由 Agent 提权写入 ERP"},
    )
    assert op_run.status_code == 201
    assert op_run.json()["data"]["status"] == "FAILED"
    assert op_run.json()["data"]["error_code"] == "PERMISSION_DENIED"
    assert len(orch_env["upstreams"].m4_dispatches) == 0

    # Tenant B cannot read Tenant A's workflow
    cross_read = await client.get(f"/api/v1/ai/orchestrations/workflows/{wf_id}", headers=_hdr(tok_b))
    assert cross_read.status_code == 404


def test_a2a_envelope_security_guards():
    # Rejects credential keys
    with pytest.raises(OrchError) as exc1:
        sanitize_a2a_payload({"access_token": "eyJhbGciOiJSUzI1NiJ9.aaa.bbb"})
    assert exc1.value.code == OrchErrorCode.A2A_POLICY_VIOLATION.value

    # Rejects raw database URL with password
    with pytest.raises(OrchError) as exc2:
        sanitize_a2a_payload({"note": "postgresql://eaop_ai_app:secret123@127.0.0.1:5433/eaop_ai"})
    assert exc2.value.code == OrchErrorCode.A2A_POLICY_VIOLATION.value

    # Rejects oversized payload > 64KB
    with pytest.raises(OrchError) as exc3:
        sanitize_a2a_payload({"big": "x" * 70000}, max_bytes=65536)
    assert exc3.value.code == OrchErrorCode.A2A_POLICY_VIOLATION.value

    # Redacts PII cleanly
    clean = sanitize_a2a_payload({"contact": "alice@corp.com", "phone": "13900001111", "ok": "hello"})
    assert clean["contact"] == "[REDACTED_EMAIL]"
    assert clean["phone"] == "[REDACTED]"
    assert clean["ok"] == "hello"


@pytest.mark.asyncio
async def test_decimal_multi_currency_budget_hard_circuit_breaker(orch_env):
    # Unit check: NEVER mixes USD & CNY
    from decimal import Decimal
    guard = MultiCurrencyBudgetGuard(budget_limit=Decimal("1.000000"), budget_currency="USD")
    guard.add_cost(amount=Decimal("0.400000"), currency="USD", source="planner")
    guard.add_cost(amount=Decimal("5.000000"), currency="CNY", source="subtask")
    assert guard.as_currency_dict() == {"CNY": "5.000000", "USD": "0.400000"}
    assert guard.total_in_budget_currency() == Decimal("0.400000")

    # End-to-end hard circuit breaker stops remaining DAG nodes when budget exceeded
    client = orch_env["client"]
    tok = orch_env["tokens"]["admin_a"]
    orch_env["upstreams"].custom_m4_cost["reconcile_analyst"] = ("0.005000", "USD")

    wf_resp = await client.post(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok),
        json={
            "workflow_code": "budget_breaker_dag",
            "workflow_name": "预算硬熔断 DAG",
            "pattern": "DAG_PIPELINE",
            "budget_limit_decimal": "0.001000",
            "budget_currency": "USD",
            "graph_spec": {
                "nodes": [
                    {"node_id": "n1", "label": "高成本节点", "agent_code": "reconcile_analyst"},
                    {"node_id": "n2", "label": "后续节点", "agent_code": "summary_writer", "depends_on": ["n1"]},
                ]
            },
        },
    )
    run_resp = await client.post(
        "/api/v1/ai/orchestrations/runs",
        headers=_hdr(tok),
        json={"workflow_id": wf_resp.json()["data"]["id"], "goal": "测试超预算立即熔断"},
    )
    data = run_resp.json()["data"]
    assert data["status"] == "FAILED"
    assert data["error_code"] == "BUDGET_EXCEEDED"
    # n2 MUST NOT be dispatched!
    assert len(orch_env["upstreams"].m4_dispatches) == 1


@pytest.mark.asyncio
async def test_cascade_cancel_and_stale_lease_crash_recovery(orch_env):
    client = orch_env["client"]
    tok = orch_env["tokens"]["admin_a"]
    upstreams = orch_env["upstreams"]

    wf_resp = await client.post(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok),
        json={
            "workflow_code": "cancel_recover_dag",
            "workflow_name": "取消与恢复测试 DAG",
            "pattern": "DAG_PIPELINE",
            "graph_spec": {
                "nodes": [
                    {"node_id": "n1", "label": "节点1", "agent_code": "reconcile_analyst"},
                    {"node_id": "n2", "label": "节点2", "agent_code": "summary_writer", "depends_on": ["n1"]},
                ]
            },
        },
    )
    wf_id = wf_resp.json()["data"]["id"]

    # 1. Sub-agent HITL WAITING -> Cascade cancel signals M4 cancel & blocks resume (409)
    upstreams.wait_once_nodes.add("reconcile_analyst")
    wait_run = await client.post(
        "/api/v1/ai/orchestrations/runs",
        headers=_hdr(tok),
        json={"workflow_id": wf_id, "goal": "触发 M4 子任务 WAITING 后级联取消"},
    )
    r_wait = wait_run.json()["data"]
    assert r_wait["status"] == "WAITING"
    assert r_wait["waiting_reason"] == "SUBTASK_HITL"

    cancel_resp = await client.post(f"/api/v1/ai/orchestrations/runs/{r_wait['id']}/cancel", headers=_hdr(tok))
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["data"]["status"] == "CANCELLED"
    assert len(upstreams.m4_cancellations) == 1

    # Resuming a CANCELLED run MUST fail with 409
    resume_cancelled = await client.post(f"/api/v1/ai/orchestrations/runs/{r_wait['id']}/resume", headers=_hdr(tok))
    assert resume_cancelled.status_code == 409

    # 2. Stale lease crash recovery: simulate a crashed worker after n1 completed
    upstreams.m4_dispatches.clear()
    draft_run = await client.post(
        "/api/v1/ai/orchestrations/runs",
        headers=_hdr(tok),
        json={"workflow_id": wf_id, "goal": "崩溃恢复跳过已完成节点", "auto_start": False},
    )
    rid = draft_run.json()["data"]["id"]
    async with get_session_factory()() as s:
        row = await s.scalar(select(OrchRun).where(OrchRun.id == UUID(rid)))
        assert row is not None
        row.status = "RUNNING"
        row.fencing_token = 5
        row.completed_node_ids = ["n1"]
        row.node_outputs = {"n1": {"answer": "cached from before crash"}}
        row.lease_expires_at = utcnow() - timedelta(minutes=5)
        await s.commit()

    rec_resp = await client.post("/api/v1/ai/orchestrations/runs/recover-stale", headers=_hdr(tok))
    assert rec_resp.status_code == 200
    rec_data = rec_resp.json()["data"]
    assert rec_data["recovered_count"] == 1
    recovered_run = rec_data["runs"][0]
    assert recovered_run["status"] == "SUCCEEDED"
    assert recovered_run["fencing_token"] > 5
    # ONLY n2 was dispatched; n1 was skipped!
    assert [d["agent_code"] for d in upstreams.m4_dispatches] == ["summary_writer"]


@pytest.mark.asyncio
async def test_redis_fail_closed_and_health_endpoints(orch_env):
    client = orch_env["client"]
    live = await client.get("/health/live")
    assert live.status_code == 200
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"

    # Configure unreachable Redis URL -> coordinator MUST fail-closed (503), never fall back silently
    bad_coord = OrchCoordinator(
        redis_url="redis://127.0.0.1:1/0",
        key_prefix="eaop:ai:orch:",
        fail_closed_on_redis_error=True,
    )
    reset_orch_coordinator_for_tests(bad_coord)
    with pytest.raises(OrchError) as exc:
        await bad_coord.acquire_lease(
            tenant_id=orch_env["tenant_a"],
            workflow_id=orch_env["tenant_b"],
            orch_run_id=orch_env["tenant_a"],
            worker_id="w1",
        )
    assert exc.value.status_code == 503
    assert exc.value.code == OrchErrorCode.UPSTREAM_UNAVAILABLE.value
