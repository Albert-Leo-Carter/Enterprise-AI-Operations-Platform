"""Tests for Domain 4: Supply Chain Risk Attribution, Outbound PII Redaction, SSRF Guard, and Deterministic Fallback."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import clear_settings_cache
from app.services.risk_service import set_model_gateway_transport_for_tests


@pytest.mark.asyncio
async def test_risk_assessment_outbound_pii_redaction_to_model_gateway(scx_env, monkeypatch):
    client = scx_env["client"]
    tok, _, _ = scx_env["make_token"](roles=("TENANT_ADMIN",))
    h = {"Authorization": f"Bearer {tok}"}

    # Create supplier containing sensitive PII (phone, email, bank_account)
    sup_r = await client.post(
        "/api/v1/scx/suppliers",
        headers=h,
        json={
            "supplier_code": "SUP-PII",
            "name": "Delta Logistics",
            "contact_name": "Zhang San",
            "contact_email": "secret.boss@delta-vendor.com",
            "contact_phone": "13912345678",
            "bank_account": "6222021234567890123",
        },
    )
    assert sup_r.status_code == 201
    sup_id = sup_r.json()["data"]["id"]

    captured_payloads: list[dict] = []

    async def _mock_gateway(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read().decode("utf-8"))
        captured_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "model": "qwen-max-eaop",
                "choices": [
                    {
                        "message": {
                            "content": "Root cause: port congestion + single-source dependency. Mitigation: dual-source."
                        }
                    }
                ],
            },
        )

    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://127.0.0.1:8095")
    clear_settings_cache()
    set_model_gateway_transport_for_tests(httpx.MockTransport(_mock_gateway))

    r = await client.post(
        "/api/v1/scx/risk-assessments",
        headers=h,
        json={
            "target_type": "SUPPLIER",
            "target_id": sup_id,
            "event_category": "DELIVERY_DELAY",
            "delay_days": 12,
            "context_notes": "Driver mobile 13887654321 emailed ops@vendor.org with api_key sk-secret1234567890abcdef",
            "extra_signals": {"contact_phone": "13700001111", "port": "SHANGHAI"},
            "use_model_gateway": True,
        },
    )
    assert r.status_code == 201
    data = r.json()["data"]
    assert data["source_mode"] == "MODEL_GATEWAY"
    assert data["model_used"] == "qwen-max-eaop"
    assert len(captured_payloads) == 1

    # Verify ZERO PII leaked in outbound prompt sent to M3 Model Gateway
    outbound_text = json.dumps(captured_payloads[0], ensure_ascii=False)
    for leaked_secret in (
        "secret.boss@delta-vendor.com",
        "13912345678",
        "6222021234567890123",
        "13887654321",
        "ops@vendor.org",
        "sk-secret1234567890abcdef",
        "13700001111",
    ):
        assert leaked_secret not in outbound_text, f"PII/secret leaked to Model Gateway: {leaked_secret}"
    assert "[REDACTED" in outbound_text


@pytest.mark.asyncio
async def test_risk_assessment_deterministic_fallback_and_ssrf_block(scx_env, monkeypatch):
    client = scx_env["client"]
    tok, _, _ = scx_env["make_token"](roles=("TENANT_ADMIN",))
    h = {"Authorization": f"Bearer {tok}"}

    # 1. Gateway returns HTTP 503 -> clean deterministic fallback (no crash, 201 returned)
    async def _failing_gateway(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"message": "upstream overloaded"})

    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://127.0.0.1:8095")
    clear_settings_cache()
    set_model_gateway_transport_for_tests(httpx.MockTransport(_failing_gateway))

    r_fb = await client.post(
        "/api/v1/scx/risk-assessments",
        headers=h,
        json={
            "target_type": "WAREHOUSE_SKU",
            "target_id": "WH-SH-01:CHIP-01",
            "event_category": "SUPPLY_DISRUPTION",
            "delay_days": 10,
            "defect_rate_pct": 12.5,
            "use_model_gateway": True,
        },
    )
    assert r_fb.status_code == 201
    fb = r_fb.json()["data"]
    assert fb["source_mode"] == "DETERMINISTIC_FALLBACK"
    assert fb["severity"] == "CRITICAL"
    assert len(fb["recommendations"]) >= 2

    # 2. SSRF block on cloud metadata endpoint
    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://169.254.169.254/latest/meta-data")
    clear_settings_cache()
    r_ssrf = await client.post(
        "/api/v1/scx/risk-assessments",
        headers=h,
        json={
            "target_type": "WAREHOUSE_SKU",
            "target_id": "WH-SH-01:CHIP-01",
            "event_category": "DELIVERY_DELAY",
            "use_model_gateway": True,
        },
    )
    assert r_ssrf.status_code == 400
    assert r_ssrf.json()["code"] == "SCX_SSRF_BLOCKED"
