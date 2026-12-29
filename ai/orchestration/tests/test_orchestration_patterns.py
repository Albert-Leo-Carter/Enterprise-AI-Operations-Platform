"""Unit & integration tests for all 3 LangGraph Multi-Agent Orchestration patterns (M5)."""

from __future__ import annotations

import json
import pytest


def _hdr(token: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"}
    if extra:
        h.update(extra)
    return h


@pytest.mark.asyncio
async def test_dag_pipeline_fanout_fanin_conditional_graph_and_sse(orch_env):
    client = orch_env["client"]
    tok = orch_env["tokens"]["admin_a"]
    upstreams = orch_env["upstreams"]

    wf_resp = await client.post(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok),
        json={
            "workflow_code": "fin_close_dag",
            "workflow_name": "财务关账并行研判 DAG",
            "pattern": "DAG_PIPELINE",
            "graph_spec": {
                "nodes": [
                    {"node_id": "n_reconcile", "label": "对账异常分析", "agent_code": "reconcile_analyst"},
                    {"node_id": "n_audit", "label": "ERP 审计核验", "agent_code": "erp_audit_agent"},
                    {"node_id": "n_summary", "label": "汇总报告生成", "agent_code": "summary_writer"},
                    {"node_id": "n_skipped", "label": "条件跳过分支", "agent_code": "summary_writer"},
                ],
                "edges": [
                    {"source": "n_reconcile", "target": "n_summary", "condition": "route == audit_needed"},
                    {"source": "n_audit", "target": "n_summary"},
                    {"source": "n_reconcile", "target": "n_skipped", "condition": "route == never_match"},
                ],
            },
        },
    )
    assert wf_resp.status_code == 201, wf_resp.text
    wf_id = wf_resp.json()["data"]["id"]

    # Launch via /api/v1/ai/orchestrations/runs with Idempotency-Key
    run_resp = await client.post(
        "/api/v1/ai/orchestrations/runs",
        headers=_hdr(tok, {"Idempotency-Key": "dag-idem-001"}),
        json={"workflow_id": wf_id, "goal": "执行 2026-12 月末关账异常并行研判"},
    )
    assert run_resp.status_code == 201, run_resp.text
    run = run_resp.json()["data"]
    assert run["status"] == "SUCCEEDED"
    assert set(run["completed_node_ids"]) == {"n_reconcile", "n_audit", "n_summary"}
    assert "n_skipped" in run["final_output"]["skipped_nodes"]
    assert run["total_cost_decimal"] == "0.000600"
    assert run["cost_by_currency"] == {"USD": "0.000600"}

    # Verify deterministic M4 Idempotency-Key format
    assert len(upstreams.m4_dispatches) == 3
    for d in upstreams.m4_dispatches:
        assert d["idempotency_key"].startswith(f"orch:{run['id']}:")
        assert d["idempotency_key"].endswith(":attempt1")

    # Request-level idempotency returns same run without re-dispatching M4
    dup_resp = await client.post(
        "/api/v1/ai/multi-agent-runs",
        headers=_hdr(tok, {"Idempotency-Key": "dag-idem-001"}),
        json={"workflow_id": wf_id, "goal": "重复请求"},
    )
    assert dup_resp.status_code == 201
    assert dup_resp.json()["data"]["id"] == run["id"]
    assert len(upstreams.m4_dispatches) == 3

    # Verify A2A messages persisted with PII redaction (13812345678 -> [REDACTED_PHONE])
    msg_resp = await client.get(f"/api/v1/ai/orchestrations/runs/{run['id']}/messages", headers=_hdr(tok))
    assert msg_resp.status_code == 200
    msgs = msg_resp.json()["data"]
    assert len(msgs) == 6  # 3 TASK_DISPATCH + 3 ARTIFACT_HANDOFF
    raw_msgs = json.dumps(msgs)
    assert "13812345678" not in raw_msgs
    assert "[REDACTED_PHONE]" in raw_msgs

    # Verify graph snapshot is 100% compatible with LangGraphCanvas.vue
    graph_resp = await client.get(f"/api/v1/ai/orchestrations/runs/{run['id']}/graph", headers=_hdr(tok))
    assert graph_resp.status_code == 200
    g = graph_resp.json()["data"]
    assert g["is_schema_preview"] is False
    assert g["status"] == "COMPLETED"
    assert len(g["nodes"]) >= 4
    assert any(n.get("m4_run_id") for n in g["nodes"])

    # Verify checkpoints persisted
    chk_resp = await client.get(f"/api/v1/ai/orchestrations/runs/{run['id']}/checkpoints", headers=_hdr(tok))
    assert chk_resp.status_code == 200
    assert len(chk_resp.json()["data"]) >= 1

    # Verify SSE stream returns events and terminates cleanly with done
    sse_resp = await client.get(f"/api/v1/ai/orchestrations/runs/{run['id']}/stream", headers=_hdr(tok))
    assert sse_resp.status_code == 200
    assert "event: done" in sse_resp.text


@pytest.mark.asyncio
async def test_supervisor_routing_and_max_handoffs_guard(orch_env):
    client = orch_env["client"]
    tok = orch_env["tokens"]["admin_a"]
    upstreams = orch_env["upstreams"]

    wf_resp = await client.post(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok),
        json={
            "workflow_code": "sup_router_wf",
            "workflow_name": "Supervisor 专家路由协作",
            "pattern": "SUPERVISOR",
            "max_handoffs": 4,
            "graph_spec": {
                "nodes": [
                    {"node_id": "reconcile_analyst", "label": "对账专家", "agent_code": "reconcile_analyst"},
                    {"node_id": "erp_audit_agent", "label": "审计专家", "agent_code": "erp_audit_agent"},
                ]
            },
        },
    )
    assert wf_resp.status_code == 201
    wf_id = wf_resp.json()["data"]["id"]

    run_resp = await client.post(
        "/api/v1/ai/orchestrations/runs",
        headers=_hdr(tok),
        json={"workflow_id": wf_id, "goal": "路由对账与审计专家协作"},
    )
    assert run_resp.status_code == 201
    run = run_resp.json()["data"]
    assert run["status"] == "SUCCEEDED"
    assert run["handoff_count"] == 2
    assert run["completed_node_ids"] == ["reconcile_analyst", "erp_audit_agent"]
    # Planner M3 called 3 times (0.000300) + 2 M4 subtasks (0.000400) = 0.000700
    assert run["planner_cost_decimal"] == "0.000300"
    assert run["subtask_cost_decimal"] == "0.000400"
    assert run["total_cost_decimal"] == "0.000700"

    # Now test max_handoffs hard guard (infinite loop protection)
    wf_loop = await client.post(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok),
        json={
            "workflow_code": "sup_loop_guard",
            "workflow_name": "Supervisor 循环熔断测试",
            "pattern": "SUPERVISOR",
            "max_handoffs": 1,
            "graph_spec": {
                "nodes": [
                    {"node_id": "reconcile_analyst", "label": "对账专家", "agent_code": "reconcile_analyst"},
                    {"node_id": "erp_audit_agent", "label": "审计专家", "agent_code": "erp_audit_agent"},
                ]
            },
        },
    )
    upstreams.custom_m3_responses = [
        {
            "request_id": "m3-loop-1",
            "model_name": "mock",
            "provider_type": "mock",
            "content": json.dumps({"done": False, "next_node": "reconcile_analyst", "instruction": "step1"}),
            "usage": {"total_tokens": 20},
            "cost": {"total_cost": "0.000100", "currency": "USD"},
        },
        {
            "request_id": "m3-loop-2",
            "model_name": "mock",
            "provider_type": "mock",
            "content": json.dumps({"done": False, "next_node": "erp_audit_agent", "instruction": "step2"}),
            "usage": {"total_tokens": 20},
            "cost": {"total_cost": "0.000100", "currency": "USD"},
        },
    ]
    loop_run = await client.post(
        "/api/v1/ai/orchestrations/runs",
        headers=_hdr(tok),
        json={"workflow_id": wf_loop.json()["data"]["id"], "goal": "触发 handoff 熔断"},
    )
    assert loop_run.status_code == 201
    assert loop_run.json()["data"]["status"] == "FAILED"
    assert loop_run.json()["data"]["error_code"] == "HANDOFF_LIMIT_EXCEEDED"


@pytest.mark.asyncio
async def test_planner_executor_hitl_sod_and_local_replan(orch_env):
    client = orch_env["client"]
    tok_admin = orch_env["tokens"]["admin_a"]
    tok_approver = orch_env["tokens"]["approver_a"]
    upstreams = orch_env["upstreams"]

    wf_resp = await client.post(
        "/api/v1/ai/orchestrations/workflows",
        headers=_hdr(tok_admin),
        json={
            "workflow_code": "planner_write_wf",
            "workflow_name": "跨系统规划执行（含计划级 HITL SoD）",
            "pattern": "PLANNER_EXECUTOR",
            "require_plan_approval": True,
            "max_replans": 2,
            "graph_spec": {
                "requires_write": True,
                "nodes": [
                    {"node_id": "n1", "label": "差异分析", "agent_code": "reconcile_analyst"},
                    {"node_id": "n2", "label": "ERP 冲销回写", "agent_code": "erp_write_agent", "requires_write": True},
                ],
            },
        },
    )
    assert wf_resp.status_code == 201
    wf_id = wf_resp.json()["data"]["id"]

    # Step 1: Admin launches run -> Planner produces bounded plan -> pauses in WAITING (PLAN_APPROVAL)
    run_resp = await client.post(
        "/api/v1/ai/orchestrations/runs",
        headers=_hdr(tok_admin),
        json={"workflow_id": wf_id, "goal": "生成差异冲销计划并等待人工确认"},
    )
    assert run_resp.status_code == 201
    run = run_resp.json()["data"]
    assert run["status"] == "WAITING"
    assert run["waiting_reason"] == "PLAN_APPROVAL"
    assert len(run["plan_steps"]) == 2
    assert len(upstreams.m4_dispatches) == 0  # Zero sub-agents executed before approval!

    # Step 2: Initiator tries to self-approve -> MUST be rejected with 409 SOD_VIOLATION
    self_appr = await client.post(
        f"/api/v1/ai/orchestrations/runs/{run['id']}/plan-approval",
        headers=_hdr(tok_admin),
        json={"decision": "APPROVED", "comment": "self approve attempt", "auto_resume": True},
    )
    assert self_appr.status_code == 409
    assert self_appr.json()["code"] == "SOD_VIOLATION"

    # Step 3: Inject single-step transient failure on reconcile_analyst to test local replanning
    upstreams.fail_once_nodes.add("reconcile_analyst")

    # Step 4: Secondary approver approves & auto-resumes -> local replan recovers step_1 -> SUCCEEDED!
    ok_appr = await client.post(
        f"/api/v1/ai/orchestrations/runs/{run['id']}/plan-approval",
        headers=_hdr(tok_approver),
        json={"decision": "APPROVED", "comment": "Approved under SoD", "auto_resume": True},
    )
    assert ok_appr.status_code == 200, ok_appr.text
    done = ok_appr.json()["data"]
    assert done["status"] == "SUCCEEDED"
    assert done["plan_approval_status"] == "APPROVED"
    assert done["replan_count"] == 1
    assert done["completed_node_ids"] == ["step_1", "step_2"]
