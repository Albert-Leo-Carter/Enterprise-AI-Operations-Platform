"""Domain 4 tests: AI fault diagnostics PII/secret redaction, M3 Model Gateway call, deterministic fallback, and SSRF guard."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import clear_settings_cache
from app.services.ai_diagnostic_service import set_model_gateway_transport_for_tests


@pytest.mark.asyncio
async def test_ai_diagnostic_outbound_redaction_to_model_gateway(indx_env, monkeypatch):
    client = indx_env["client"]
    tok, _, _ = indx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # Register equipment containing sensitive operator PII & PLC secret
    eq = await client.post(
        "/api/v1/indx/equipment",
        json={
            "equipment_code": "ROBOT-W7",
            "equipment_name": "Welding Robot W7",
            "operator_email": "chief.ops@factory-alpha.com",
            "operator_phone": "13812345678",
            "plc_credentials_ref": "sk-live-secret9876543210abcdef",
        },
        headers=headers,
    )
    assert eq.status_code == 201
    eq_id = eq.json()["data"]["id"]

    captured_prompts: list[str] = []

    async def _gw_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/ai/chat/completions":
            body = json.loads(request.content.decode("utf-8"))
            captured_prompts.append(body["messages"][1]["content"])
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [{"message": {"content": "Root cause: servo encoder thermal drift. Replace cooling fan."}}],
                },
            )
        return httpx.Response(404)

    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://127.0.0.1:8095")
    monkeypatch.setenv("MODEL_GATEWAY_ALLOWED_HOSTS", "127.0.0.1")
    clear_settings_cache()
    set_model_gateway_transport_for_tests(httpx.MockTransport(_gw_handler))

    resp = await client.post(
        "/api/v1/indx/ai-diagnostics",
        json={
            "target_type": "EQUIPMENT",
            "target_id": eq_id,
            "diagnostic_type": "ROOT_CAUSE_ANALYSIS",
            "use_model_gateway": True,
            "context_notes": "Contact chief.ops@factory-alpha.com or 13812345678; key sk-live-secret9876543210abcdef",
        },
        headers=headers,
    )
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["source_mode"] == "MODEL_GATEWAY"
    assert data["model_used"] == "gpt-4o-mini"
    assert len(captured_prompts) == 1

    # Verify ZERO raw PII or secret leaked to M3 Model Gateway
    sent = captured_prompts[0]
    assert "chief.ops@factory-alpha.com" not in sent
    assert "13812345678" not in sent
    assert "sk-live-secret9876543210abcdef" not in sent


@pytest.mark.asyncio
async def test_ai_diagnostic_deterministic_fallback_and_ssrf_block(indx_env, monkeypatch):
    client = indx_env["client"]
    tok, _, _ = indx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    eq = await client.post(
        "/api/v1/indx/equipment",
        json={"equipment_code": "LATHE-12", "equipment_name": "CNC Lathe 12"},
        headers=headers,
    )
    eq_id = eq.json()["data"]["id"]

    # Create vibration + temperature rules and trigger anomalies
    for metric, crit in [("VIBRATION", "8.0"), ("TEMPERATURE", "85.0")]:
        await client.post(
            "/api/v1/indx/telemetry/rules",
            json={
                "rule_code": f"RULE_{metric}",
                "rule_name": f"{metric} Guard",
                "metric_type": metric,
                "equipment_id": eq_id,
                "comparison_op": "GT",
                "critical_threshold": crit,
            },
            headers=headers,
        )
    await client.post(
        "/api/v1/indx/telemetry/ingest",
        json={"equipment_id": eq_id, "metric_type": "VIBRATION", "metric_value": "12.5", "unit": "mm/s"},
        headers={**headers, "Idempotency-Key": "vib-12-1"},
    )
    await client.post(
        "/api/v1/indx/telemetry/ingest",
        json={"equipment_id": eq_id, "metric_type": "TEMPERATURE", "metric_value": "96.0", "unit": "C"},
        headers={**headers, "Idempotency-Key": "temp-12-1"},
    )

    # 1. Upstream returns 503 -> seamless DETERMINISTIC_FALLBACK
    async def _fail_503(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"code": "UPSTREAM_DOWN"})

    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://127.0.0.1:8095")
    monkeypatch.setenv("MODEL_GATEWAY_ALLOWED_HOSTS", "127.0.0.1")
    clear_settings_cache()
    set_model_gateway_transport_for_tests(httpx.MockTransport(_fail_503))

    fb = await client.post(
        "/api/v1/indx/ai-diagnostics",
        json={"target_type": "EQUIPMENT", "target_id": eq_id, "use_model_gateway": True},
        headers=headers,
    )
    assert fb.status_code == 201
    fb_data = fb.json()["data"]
    assert fb_data["source_mode"] == "DETERMINISTIC_FALLBACK"
    assert fb_data["root_cause_category"] == "BEARING_WEAR_AND_OVERHEATING"
    assert fb_data["severity"] == "CRITICAL"

    # 2. Cloud metadata SSRF URL -> 400 INDX_SSRF_BLOCKED
    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://169.254.169.254/latest/meta-data/")
    monkeypatch.setenv("MODEL_GATEWAY_ALLOWED_HOSTS", "127.0.0.1")
    clear_settings_cache()

    ssrf = await client.post(
        "/api/v1/indx/ai-diagnostics",
        json={"target_type": "EQUIPMENT", "target_id": eq_id, "use_model_gateway": True},
        headers=headers,
    )
    assert ssrf.status_code == 400
    assert ssrf.json()["code"] == "INDX_SSRF_BLOCKED"
