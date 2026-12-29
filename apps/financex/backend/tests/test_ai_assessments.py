"""Domain 4 tests: AI outbound PII redaction to M3 Model Gateway, SSRF guard & DETERMINISTIC_FALLBACK."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import clear_settings_cache
from app.services.ai_assessment_service import set_model_gateway_transport_for_tests


@pytest.mark.asyncio
async def test_ai_assessment_outbound_pii_redaction_to_model_gateway(finx_env, monkeypatch):
    client = finx_env["client"]
    tok, _, _ = finx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # Create a credit limit containing sensitive PII fields
    cl_res = await client.post(
        "/api/v1/finx/credit-limits",
        json={
            "customer_code": "CUST-PII-01",
            "customer_name": "PII Redaction Corp",
            "currency": "CNY",
            "credit_limit": "500000.000000",
            "contact_email": "cfo.secret@example.com",
            "contact_phone": "13812345678",
            "bank_account": "6222021234567890123",
        },
        headers=headers,
    )
    assert cl_res.status_code == 201
    limit_id = cl_res.json()["data"]["id"]

    captured_prompts: list[str] = []

    async def _gw_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/ai/chat/completions":
            body = json.loads(request.content.decode("utf-8"))
            captured_prompts.append(json.dumps(body, ensure_ascii=False))
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "AI Compliance Assessment: Credit exposure is within acceptable risk bounds.",
                            }
                        }
                    ],
                },
            )
        return httpx.Response(404)

    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://eaop-ai-api:8095")
    monkeypatch.setenv("MODEL_GATEWAY_ALLOWED_HOSTS", "127.0.0.1,eaop-ai-api")
    clear_settings_cache()
    set_model_gateway_transport_for_tests(httpx.MockTransport(_gw_handler))

    res = await client.post(
        "/api/v1/finx/ai-assessments",
        json={
            "target_type": "CREDIT_LIMIT",
            "target_id": limit_id,
            "assessment_type": "AML_COMPLIANCE",
            "context_notes": "Escalated by 13812345678 with key sk-proj-supersecretkey1234567890",
            "use_model_gateway": True,
        },
        headers=headers,
    )
    assert res.status_code == 201
    data = res.json()["data"]
    assert data["source_mode"] == "MODEL_GATEWAY"
    assert data["model_used"] == "gpt-4o-mini"

    assert len(captured_prompts) == 1
    sent_payload = captured_prompts[0]
    # Zero raw PII or secret leakage to external Model Gateway
    assert "cfo.secret@example.com" not in sent_payload
    assert "13812345678" not in sent_payload
    assert "6222021234567890123" not in sent_payload
    assert "sk-proj-supersecretkey1234567890" not in sent_payload


@pytest.mark.asyncio
async def test_ai_assessment_deterministic_fallback_and_ssrf_block(finx_env, monkeypatch):
    client = finx_env["client"]
    tok, _, _ = finx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Upstream M3 returning 503 -> seamless DETERMINISTIC_FALLBACK
    async def _gw_503(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "upstream down"})

    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://eaop-ai-api:8095")
    monkeypatch.setenv("MODEL_GATEWAY_ALLOWED_HOSTS", "127.0.0.1,eaop-ai-api")
    clear_settings_cache()
    set_model_gateway_transport_for_tests(httpx.MockTransport(_gw_503))

    fb_res = await client.post(
        "/api/v1/finx/ai-assessments",
        json={
            "target_type": "CUSTOMER",
            "target_id": "CUST-FB-01",
            "assessment_type": "ANTI_FRAUD",
            "use_model_gateway": True,
        },
        headers=headers,
    )
    assert fb_res.status_code == 201
    fb_data = fb_res.json()["data"]
    assert fb_data["source_mode"] == "DETERMINISTIC_FALLBACK"
    assert fb_data["model_used"] == "deterministic-finx-rules-v1"
    assert "compliance_report" in fb_data

    # 2. SSRF metadata IP blocked with 400 FINX_SSRF_BLOCKED
    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://169.254.169.254/latest/meta-data")
    clear_settings_cache()
    ssrf_res = await client.post(
        "/api/v1/finx/ai-assessments",
        json={
            "target_type": "CUSTOMER",
            "target_id": "CUST-SSRF",
            "assessment_type": "EXPOSURE_AUDIT",
            "use_model_gateway": True,
        },
        headers=headers,
    )
    assert ssrf_res.status_code == 400
    assert ssrf_res.json()["code"] == "FINX_SSRF_BLOCKED"
