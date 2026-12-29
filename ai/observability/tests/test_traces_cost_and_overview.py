"""Tests for cross-module Trace correlation, multi-currency Decimal(18,6) Cost Ledger, Overview, Redaction & HQ/Tenant Isolation."""

from __future__ import annotations

import pytest


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_unified_trace_correlation_cost_ledger_and_overview(obs_env):
    client = obs_env["client"]
    tok_a = obs_env["tokens"]["a_admin"]
    tok_b = obs_env["tokens"]["b_admin"]
    tok_hq = obs_env["tokens"]["hq_sup"]
    tid_a = str(obs_env["tenant_ids"]["tenant_a"])
    tid_b = str(obs_env["tenant_ids"]["tenant_b"])

    shared_trace = "trc_cross_m3_m4_m5_m6_001"

    # Ingest 4 correlated spans across M3, M4, M5, M6 for Tenant A (mixed USD & CNY)
    spans_a = [
        {
            "trace_id": shared_trace,
            "span_id": "spn_orch_root",
            "source_module": "orchestration",
            "operation_name": "planner_execute",
            "status": "OK",
            "model_code": "gpt-4o",
            "provider_code": "openai",
            "latency_ms": 100,
            "input_tokens": 500,
            "output_tokens": 200,
            "input_cost": "0.001255",
            "output_cost": "0.002000",
            "currency": "USD",
            "attributes": {
                "prompt": "TOP SECRET USER PROMPT sk-live1234567890abcdef",
                "messages": [{"role": "user", "content": "phone 13800138000 email ceo@corp.com"}],
                "workflow_mode": "PLANNER_EXECUTOR",
            },
        },
        {
            "trace_id": shared_trace,
            "span_id": "spn_agent_step",
            "parent_span_id": "spn_orch_root",
            "source_module": "agent_engine",
            "operation_name": "run_reconcile_agent",
            "status": "OK",
            "agent_code": "fin-reconcile-agent",
            "model_code": "gpt-4o",
            "provider_code": "openai",
            "latency_ms": 200,
            "input_tokens": 300,
            "output_tokens": 100,
            "input_cost": "0.000755",
            "output_cost": "0.001000",
            "currency": "USD",
        },
        {
            "trace_id": shared_trace,
            "span_id": "spn_rag_query",
            "parent_span_id": "spn_agent_step",
            "source_module": "rag_engine",
            "operation_name": "hybrid_rrf_search",
            "status": "OK",
            "model_code": "bge-m3",
            "provider_code": "qwen_cn",
            "latency_ms": 300,
            "input_tokens": 1000,
            "output_tokens": 0,
            "input_cost": "0.015000",
            "output_cost": "0.000000",
            "currency": "CNY",
            "hallucination_score": 0.05,
        },
        {
            "trace_id": shared_trace,
            "span_id": "spn_gw_error",
            "parent_span_id": "spn_agent_step",
            "source_module": "model_gateway",
            "operation_name": "chat_completions",
            "status": "ERROR",
            "model_code": "qwen-max",
            "provider_code": "qwen_cn",
            "latency_ms": 1000,
            "input_tokens": 200,
            "output_tokens": 0,
            "input_cost": "0.005000",
            "output_cost": "0.000000",
            "currency": "CNY",
            "error_message": "Upstream failed with Bearer eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature12345 and sk-secret1234567890abcd",
        },
    ]

    for payload in spans_a:
        resp = await client.post("/api/v1/ai/observability/traces/ingest", json=payload, headers=_auth(tok_a))
        assert resp.status_code == 201, resp.text

    # Ingest 1 span for Tenant B
    resp_b = await client.post(
        "/api/v1/ai/observability/traces/ingest",
        json={
            "trace_id": "trc_tenant_b_isolated_001",
            "source_module": "tool_registry",
            "operation_name": "invoke_erp_api",
            "status": "OK",
            "model_code": "tool-only",
            "latency_ms": 50,
            "input_tokens": 10,
            "output_tokens": 20,
            "input_cost": "0.100000",
            "output_cost": "0.000000",
            "currency": "EUR",
        },
        headers=_auth(tok_b),
    )
    assert resp_b.status_code == 201

    # 1. Trace detail for Tenant A: verify 4 correlated modules + ZERO secret/prompt leak
    detail = await client.get(f"/api/v1/ai/observability/traces/{shared_trace}", headers=_auth(tok_a))
    assert detail.status_code == 200
    d_data = detail.json()["data"]
    assert d_data["span_count"] == 4
    assert d_data["modules"] == ["agent_engine", "model_gateway", "orchestration", "rag_engine"]
    assert d_data["total_latency_ms"] == 1600
    assert d_data["total_tokens"] == 2300
    assert d_data["cost_by_currency"] == {"CNY": "0.020000", "USD": "0.005010"}

    raw_text = detail.text
    assert "TOP SECRET USER PROMPT" not in raw_text
    assert "sk-live1234567890abcdef" not in raw_text
    assert "sk-secret1234567890abcd" not in raw_text
    assert "13800138000" not in raw_text
    assert "ceo@corp.com" not in raw_text
    assert "eyJhbGciOiJSUzI1NiJ9" not in raw_text

    # 2. Overview for Tenant A: verify P50/P95/P99 & error rate (1/4 = 25.0%)
    ov_a = await client.get("/api/v1/ai/observability/overview", headers=_auth(tok_a))
    assert ov_a.status_code == 200
    ov = ov_a.json()["data"]
    assert ov["scope"] == "TENANT_SCOPED"
    assert ov["total_requests"] == 4
    assert ov["error_requests"] == 1
    assert ov["error_rate_pct"] == 25.0
    assert ov["latency_ms"]["p50"] == 250.0
    assert ov["latency_ms"]["p95"] == 895.0
    assert ov["latency_ms"]["p99"] == 979.0
    assert ov["cost_by_currency"] == {"CNY": "0.020000", "USD": "0.005010"}

    # 3. Cost ledger multi-currency Decimal(18,6) + CSV export
    ledger = await client.get("/api/v1/ai/observability/cost-ledger", headers=_auth(tok_a))
    assert ledger.status_code == 200
    totals = {row["currency"]: row for row in ledger.json()["data"]["totals_by_currency"]}
    assert totals["USD"]["total_cost"] == "0.005010"
    assert totals["CNY"]["total_cost"] == "0.020000"
    assert "EUR" not in totals

    csv_resp = await client.get("/api/v1/ai/observability/cost-ledger?export_format=csv", headers=_auth(tok_a))
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    assert "billing_date,currency,source_module,model_code" in csv_resp.text
    assert "0.003255" in csv_resp.text
    assert "0.001755" in csv_resp.text
    assert "0.015000" in csv_resp.text
    assert "TOP SECRET" not in csv_resp.text

    # 4. Strict Tenant Isolation: Tenant B cannot see Tenant A traces or query target_tenant_id=A
    b_detail_a = await client.get(f"/api/v1/ai/observability/traces/{shared_trace}", headers=_auth(tok_b))
    assert b_detail_a.status_code == 404

    b_cross_ov = await client.get(
        f"/api/v1/ai/observability/overview?target_tenant_id={tid_a}", headers=_auth(tok_b)
    )
    assert b_cross_ov.status_code == 403

    spoof_resp = await client.get(
        "/api/v1/ai/observability/overview",
        headers={**_auth(tok_b), "X-Tenant-Id": tid_a},
    )
    assert spoof_resp.status_code == 403

    # 5. HQ Supervisory Read-Only Cross-Subsidiary View
    hq_all = await client.get("/api/v1/ai/observability/overview", headers=_auth(tok_hq))
    assert hq_all.status_code == 200
    hq_data = hq_all.json()["data"]
    assert hq_data["scope"] == "HQ_CROSS_TENANT_READONLY"
    assert hq_data["observed_tenant_count"] == 2
    assert hq_data["total_requests"] == 5
    assert hq_data["cost_by_currency"] == {"CNY": "0.020000", "EUR": "0.100000", "USD": "0.005010"}

    # HQ drill-down to Subsidiary B
    hq_sub_b = await client.get(
        f"/api/v1/ai/observability/overview?target_tenant_id={tid_b}", headers=_auth(tok_hq)
    )
    assert hq_sub_b.status_code == 200
    assert hq_sub_b.json()["data"]["total_requests"] == 1
    assert hq_sub_b.json()["data"]["cost_by_currency"] == {"EUR": "0.100000"}

    # HQ write attempt must be strictly rejected (403)
    hq_write = await client.post(
        "/api/v1/ai/observability/traces/ingest",
        json={
            "trace_id": "trc_hq_illegal",
            "source_module": "model_gateway",
            "operation_name": "illegal",
        },
        headers=_auth(tok_hq),
    )
    assert hq_write.status_code == 403
