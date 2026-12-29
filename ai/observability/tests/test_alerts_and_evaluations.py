"""Tests for Alert Rules (latency/error/cost/hallucination + SSRF + Redis cooldown/Fail-Closed) & Golden Dataset Evaluations."""

from __future__ import annotations

import pytest

from app.core.config import clear_settings_cache
from app.core.redis_client import ObsRedisStore, set_redis_store_for_tests


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_alert_rules_ssrf_evaluation_and_redis_cooldown(obs_env, monkeypatch):
    client = obs_env["client"]
    tok_a = obs_env["tokens"]["a_admin"]
    tok_hq = obs_env["tokens"]["hq_sup"]

    # 1. SSRF guard blocks internal metadata/loopback webhook URLs
    ssrf_resp = await client.post(
        "/api/v1/ai/observability/alerts/rules",
        json={
            "rule_code": "ssrf-rule",
            "name": "SSRF Test",
            "metric_type": "LATENCY_P95_MS",
            "threshold_value": "500.000000",
            "webhook_url": "http://169.254.169.254/latest/meta-data/",
        },
        headers=_auth(tok_a),
    )
    assert ssrf_resp.status_code == 422
    assert ssrf_resp.json()["code"] == "EAOP_OBS_SSRF_BLOCKED"

    # 2. HQ supervisory session cannot create alert rules
    hq_rule = await client.post(
        "/api/v1/ai/observability/alerts/rules",
        json={
            "rule_code": "hq-illegal",
            "name": "HQ Illegal",
            "metric_type": "ERROR_RATE_PCT",
            "threshold_value": "5.000000",
        },
        headers=_auth(tok_hq),
    )
    assert hq_rule.status_code == 403

    # 3. Create valid latency, cost, and hallucination alert rules
    r_lat = await client.post(
        "/api/v1/ai/observability/alerts/rules",
        json={
            "rule_code": "p95-latency-high",
            "name": "High P95 Latency",
            "metric_type": "LATENCY_P95_MS",
            "threshold_value": "400.000000",
            "severity": "CRITICAL",
            "cooldown_seconds": 300,
            "webhook_url": "https://alerts.example.com/hook",
        },
        headers=_auth(tok_a),
    )
    assert r_lat.status_code == 201, r_lat.text
    lat_rule_id = r_lat.json()["data"]["id"]

    r_cost = await client.post(
        "/api/v1/ai/observability/alerts/rules",
        json={
            "rule_code": "daily-usd-cap",
            "name": "Daily USD Cap",
            "metric_type": "DAILY_COST_DECIMAL",
            "threshold_value": "0.050000",
            "currency": "USD",
            "severity": "WARNING",
            "cooldown_seconds": 300,
        },
        headers=_auth(tok_a),
    )
    assert r_cost.status_code == 201

    r_hall = await client.post(
        "/api/v1/ai/observability/alerts/rules",
        json={
            "rule_code": "hallucination-spike",
            "name": "Hallucination Rate Spike",
            "metric_type": "HALLUCINATION_RATE_PCT",
            "threshold_value": "20.000000",
            "severity": "CRITICAL",
            "cooldown_seconds": 300,
        },
        headers=_auth(tok_a),
    )
    assert r_hall.status_code == 201

    # Ingest spans that breach all 3 thresholds
    for idx in range(3):
        resp = await client.post(
            "/api/v1/ai/observability/traces/ingest",
            json={
                "trace_id": f"trc_breach_{idx}",
                "source_module": "rag_engine",
                "operation_name": "rag_answer",
                "status": "OK",
                "latency_ms": 850,
                "input_tokens": 500,
                "output_tokens": 300,
                "input_cost": "0.020000",
                "output_cost": "0.010000",
                "currency": "USD",
                "hallucination_score": 0.45,
            },
            headers=_auth(tok_a),
        )
        assert resp.status_code == 201

    # First evaluation: all 3 rules fire
    ev1 = await client.post("/api/v1/ai/observability/alerts/evaluate", headers=_auth(tok_a))
    assert ev1.status_code == 200
    assert ev1.json()["data"]["triggered_count"] == 3
    assert ev1.json()["data"]["suppressed_by_cooldown"] == 0

    # Second immediate evaluation: all 3 suppressed by Redis cooldown
    ev2 = await client.post("/api/v1/ai/observability/alerts/evaluate", headers=_auth(tok_a))
    assert ev2.status_code == 200
    assert ev2.json()["data"]["triggered_count"] == 0
    assert ev2.json()["data"]["suppressed_by_cooldown"] == 3

    # Patch rule to disable
    patch = await client.patch(
        f"/api/v1/ai/observability/alerts/rules/{lat_rule_id}",
        json={"enabled": False},
        headers=_auth(tok_a),
    )
    assert patch.status_code == 200
    assert patch.json()["data"]["enabled"] is False

    # List immutable alert events
    events = await client.get("/api/v1/ai/observability/alerts", headers=_auth(tok_a))
    assert events.status_code == 200
    assert events.json()["data"]["total"] == 3

    # Fail-Closed check: when in-memory fallback is disabled & Redis not configured -> 503
    monkeypatch.setenv("ALLOW_IN_MEMORY_REDIS_FOR_TESTS", "false")
    monkeypatch.setenv("REDIS_URL", "")
    clear_settings_cache()
    set_redis_store_for_tests(ObsRedisStore(redis_url=""))
    fc = await client.post("/api/v1/ai/observability/alerts/evaluate", headers=_auth(tok_a))
    assert fc.status_code == 503
    assert fc.json()["code"] == "EAOP_OBS_REDIS_UNAVAILABLE"


@pytest.mark.asyncio
async def test_golden_dataset_and_eval_run_benchmarking(obs_env):
    client = obs_env["client"]
    tok_a = obs_env["tokens"]["a_admin"]
    tok_b = obs_env["tokens"]["b_admin"]

    ds_resp = await client.post(
        "/api/v1/ai/observability/evaluations/datasets",
        json={
            "dataset_code": "finance-reconcile-golden",
            "name": "Finance Reconciliation Golden Set",
            "domain": "finance",
            "version": "v1",
            "cases": [
                {
                    "input": "Reconcile invoice INV-001 for user 13800138000",
                    "expected_output": "Invoice INV-001 matched with ledger balance 1000.00 USD",
                    "reference_context": "Invoice INV-001 ledger balance 1000.00 USD verified",
                    "expected_keywords": ["INV-001", "1000.00", "USD"],
                },
                {
                    "input": "Explain settlement cutoff rule",
                    "expected_output": "Daily settlement cutoff is 17:00 UTC with T+1 clearing",
                    "reference_context": "Daily settlement cutoff is 17:00 UTC T+1 clearing policy",
                    "expected_keywords": ["17:00", "UTC", "T+1"],
                },
            ],
        },
        headers=_auth(tok_a),
    )
    assert ds_resp.status_code == 201, ds_resp.text
    dataset_id = ds_resp.json()["data"]["id"]

    # Execute eval run: Case 0 accurate, Case 1 hallucinated
    run_resp = await client.post(
        "/api/v1/ai/observability/evaluations",
        json={
            "dataset_id": dataset_id,
            "target_module": "rag_engine",
            "model_code": "gpt-4o",
            "currency": "USD",
            "pass_threshold": 0.6,
            "observations": [
                {
                    "case_index": 0,
                    "actual_output": "Invoice INV-001 matched with ledger balance 1000.00 USD",
                    "latency_ms": 180,
                    "tokens": 120,
                    "cost_decimal": "0.000500",
                },
                {
                    "case_index": 1,
                    "actual_output": "Completely unrelated Mars colony launch schedule for sk-1234567890abcdef",
                    "latency_ms": 420,
                    "tokens": 150,
                    "cost_decimal": "0.000750",
                },
            ],
        },
        headers=_auth(tok_a),
    )
    assert run_resp.status_code == 201, run_resp.text
    run_data = run_resp.json()["data"]
    assert run_data["total_cases"] == 2
    assert run_data["passed_cases"] == 1
    assert run_data["accuracy_score"] == 0.5
    assert run_data["total_cost"] == "0.001250"
    assert run_data["hallucination_rate"] > 0.3

    # Verify PII & secrets were redacted from stored case previews
    raw_json = run_resp.text
    assert "13800138000" not in raw_json
    assert "sk-1234567890abcdef" not in raw_json

    # Tenant B cannot inspect Tenant A eval run
    b_get = await client.get(f"/api/v1/ai/observability/evaluations/{run_data['id']}", headers=_auth(tok_b))
    assert b_get.status_code == 404
