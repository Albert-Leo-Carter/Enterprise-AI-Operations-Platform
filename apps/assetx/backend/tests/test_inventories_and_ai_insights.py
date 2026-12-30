"""Tests for Domain 4: Physical Inventory Discrepancies & AI Utilization/Residual Insights (Redaction + Fallback + SSRF)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import clear_settings_cache
from app.services.ai_insight_service import set_model_gateway_transport_for_tests


@pytest.mark.asyncio
async def test_inventory_discrepancies_and_ai_outbound_redaction_to_model_gateway(assetx_env, monkeypatch):
    client = assetx_env["client"]
    tok, _, _ = assetx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Create asset with custodian PII (email + phone)
    asset = (
        await client.post(
            "/api/v1/assetx/assets",
            headers=headers,
            json={
                "asset_code": "FA-IDLE-777",
                "barcode": "BC-IDLE-777",
                "asset_name": "Idle Precision Press",
                "department_code": "PLANT-C",
                "custodian_name": "Wang Lei",
                "custodian_email": "wang.lei@secret-corp.example",
                "custodian_phone": "13812345678",
                "currency": "CNY",
                "acquisition_cost": "100000.000000",
                "salvage_rate": "0.05",
                "useful_life_months": 60,
                "status": "IDLE",
            },
        )
    ).json()["data"]

    # 2. Record physical inventory discrepancy (SHORTAGE) & reconcile
    inv = await client.post(
        "/api/v1/assetx/inventories",
        headers=headers,
        json={
            "count_number": "INV-202612-001",
            "fiscal_period": "2026-12",
            "location": "Warehouse-C",
            "asset_id": asset["id"],
            "observed_status": "MISSING",
            "discrepancy_type": "SHORTAGE",
            "notes": "Not found at assigned bay",
        },
    )
    assert inv.status_code == 201
    inv_data = inv.json()["data"]
    assert inv_data["discrepancy_type"] == "SHORTAGE"
    assert inv_data["reconciled"] is False

    # 3. Mock M3 Model Gateway and capture outbound prompt to verify zero PII/secret leakage
    captured_bodies: list[dict] = []

    async def _gw_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/ai/chat/completions":
            captured_bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [
                        {
                            "message": {
                                "content": "Asset FA-IDLE-777 is idle with an open shortage discrepancy; reallocate or liquidate."
                            }
                        }
                    ],
                },
            )
        return httpx.Response(404)

    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://127.0.0.1:8095")
    clear_settings_cache()
    set_model_gateway_transport_for_tests(httpx.MockTransport(_gw_handler))

    res = await client.post(
        "/api/v1/assetx/ai-insights",
        headers=headers,
        json={
            "target_type": "ASSET",
            "target_id": asset["id"],
            "insight_type": "UTILIZATION_AND_RESIDUAL",
            "context_notes": "Contact wang.lei@secret-corp.example or 13812345678, key=sk-live-abcdef123456789012345678",
            "use_model_gateway": True,
        },
    )
    assert res.status_code == 201
    ins = res.json()["data"]
    assert ins["source_mode"] == "MODEL_GATEWAY"
    assert ins["utilization_rating"] == "IDLE_RISK"
    assert len(captured_bodies) == 1

    outbound_text = json.dumps(captured_bodies[0])
    assert "wang.lei@secret-corp.example" not in outbound_text
    assert "13812345678" not in outbound_text
    assert "sk-live-abcdef123456789012345678" not in outbound_text

    # Reconcile inventory discrepancy
    rec = await client.post(f"/api/v1/assetx/inventories/{inv_data['id']}/reconcile", headers=headers)
    assert rec.status_code == 200
    assert rec.json()["data"]["reconciled"] is True


@pytest.mark.asyncio
async def test_ai_insight_deterministic_fallback_and_ssrf_block(assetx_env, monkeypatch):
    client = assetx_env["client"]
    tok, _, _ = assetx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    asset = (
        await client.post(
            "/api/v1/assetx/assets",
            headers=headers,
            json={
                "asset_code": "FA-FB-001",
                "barcode": "BC-FB-001",
                "asset_name": "Fallback Test Generator",
                "currency": "CNY",
                "acquisition_cost": "50000.000000",
                "salvage_rate": "0.10",
                "useful_life_months": 60,
                "status": "IDLE",
            },
        )
    ).json()["data"]

    # 1. Upstream M3 returns 503 -> seamless DETERMINISTIC_FALLBACK
    async def _gw_503(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"code": "UPSTREAM_DOWN"})

    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://127.0.0.1:8095")
    clear_settings_cache()
    set_model_gateway_transport_for_tests(httpx.MockTransport(_gw_503))

    fb = await client.post(
        "/api/v1/assetx/ai-insights",
        headers=headers,
        json={"target_type": "ASSET", "target_id": asset["id"], "use_model_gateway": True},
    )
    assert fb.status_code == 201
    fb_data = fb.json()["data"]
    assert fb_data["source_mode"] == "DETERMINISTIC_FALLBACK"
    assert fb_data["model_used"] == "deterministic-assetx-rules-v1"
    assert fb_data["utilization_rating"] == "IDLE_RISK"
    assert fb_data["estimated_residual_value"] == "42500.000000"

    # 2. SSRF metadata endpoint blocked -> 400 ASSETX_SSRF_BLOCKED
    monkeypatch.setenv("MODEL_GATEWAY_BASE_URL", "http://169.254.169.254/latest/meta-data")
    clear_settings_cache()
    ssrf = await client.post(
        "/api/v1/assetx/ai-insights",
        headers=headers,
        json={"target_type": "ASSET", "target_id": asset["id"], "use_model_gateway": True},
    )
    assert ssrf.status_code == 400
    assert ssrf.json()["code"] == "ASSETX_SSRF_BLOCKED"
