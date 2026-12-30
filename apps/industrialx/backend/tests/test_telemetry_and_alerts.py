"""Domain 2 tests: Telemetry Idempotency-Key dedup/409 conflict, threshold/drift rules & auto-alerts."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_telemetry_idempotency_threshold_drift_and_auto_alerts(indx_env):
    client = indx_env["client"]
    tok, _, _ = indx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    eq_resp = await client.post(
        "/api/v1/indx/equipment",
        json={"equipment_code": "PRESS-09", "equipment_name": "Hydraulic Press 9", "health_score": "100.00"},
        headers=headers,
    )
    assert eq_resp.status_code == 201
    eq_id = eq_resp.json()["data"]["id"]

    # Create deterministic threshold & drift rule for TEMPERATURE
    rule_resp = await client.post(
        "/api/v1/indx/telemetry/rules",
        json={
            "rule_code": "TEMP_HIGH_GUARD",
            "rule_name": "Bearing Overheat Guard",
            "metric_type": "TEMPERATURE",
            "equipment_id": eq_id,
            "comparison_op": "GT",
            "warning_threshold": "75.0",
            "critical_threshold": "90.0",
            "drift_pct_threshold": "15.0",
            "severity": "HIGH",
        },
        headers=headers,
    )
    assert rule_resp.status_code == 201
    assert rule_resp.json()["data"]["version"] == 1

    # 1. Ingest critical temperature breach with Idempotency-Key
    payload = {
        "equipment_id": eq_id,
        "metric_type": "TEMPERATURE",
        "metric_value": "94.50",
        "unit": "C",
        "baseline_value": "68.00",
    }
    r1 = await client.post(
        "/api/v1/indx/telemetry/ingest",
        json=payload,
        headers={**headers, "Idempotency-Key": "sensor-press09-001"},
    )
    assert r1.status_code == 201
    d1 = r1.json()["data"]
    assert d1["anomaly_detected"] is True
    assert d1["evaluation_status"] == "CRITICAL"
    assert d1["idempotent_replay"] is False
    assert len(d1["generated_alerts"]) == 1
    alert_id = d1["generated_alerts"][0]["id"]
    assert d1["generated_alerts"][0]["severity"] == "CRITICAL"

    # 2. Exact replay with same Idempotency-Key returns idempotent_replay=True without duplicate alert
    r2 = await client.post(
        "/api/v1/indx/telemetry/ingest",
        json=payload,
        headers={**headers, "Idempotency-Key": "sensor-press09-001"},
    )
    assert r2.status_code == 201
    assert r2.json()["data"]["idempotent_replay"] is True
    assert r2.json()["data"]["id"] == d1["id"]

    alerts_list = await client.get("/api/v1/indx/alerts", headers=headers)
    assert alerts_list.status_code == 200
    assert alerts_list.json()["data"]["count"] == 1

    # 3. Same Idempotency-Key with DIFFERENT payload returns 409 INDX_IDEMPOTENCY_CONFLICT
    r3 = await client.post(
        "/api/v1/indx/telemetry/ingest",
        json={**payload, "metric_value": "99.99"},
        headers={**headers, "Idempotency-Key": "sensor-press09-001"},
    )
    assert r3.status_code == 409
    assert r3.json()["code"] == "INDX_IDEMPOTENCY_CONFLICT"

    # 4. Equipment health score dropped after CRITICAL anomaly
    eq_after = await client.get(f"/api/v1/indx/equipment/{eq_id}", headers=headers)
    assert eq_after.status_code == 200
    assert eq_after.json()["data"]["health_score"] == "85.00"

    # 5. Acknowledge and resolve the auto-generated alert
    ack = await client.post(
        f"/api/v1/indx/alerts/{alert_id}/acknowledge",
        json={"notes": "Dispatched technician"},
        headers=headers,
    )
    assert ack.status_code == 200
    assert ack.json()["data"]["status"] == "ACKNOWLEDGED"

    res = await client.post(
        f"/api/v1/indx/alerts/{alert_id}/resolve",
        json={"notes": "Coolant line cleared"},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["data"]["status"] == "RESOLVED"
