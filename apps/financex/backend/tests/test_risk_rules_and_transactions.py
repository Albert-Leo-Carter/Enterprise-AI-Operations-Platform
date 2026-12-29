"""Domain 2 tests: Versioned risk rules, blacklist, velocity window, Idempotency-Key deduplication & auto-case creation."""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_versioned_rules_idempotency_and_realtime_antifraud_scoring(finx_env):
    client = finx_env["client"]
    tok, _, _ = finx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Create SINGLE_TXN_LIMIT rule v1, then v2 (v1 auto-deactivated)
    r1 = await client.post(
        "/api/v1/finx/risk-rules",
        json={
            "rule_code": "MAX_WIRE_CNY",
            "name": "Single Wire Limit CNY v1",
            "rule_type": "SINGLE_TXN_LIMIT",
            "currency": "CNY",
            "threshold_amount": "500000.000000",
            "score_weight": "45.00",
            "action_on_hit": "MANUAL_REVIEW",
        },
        headers=headers,
    )
    assert r1.status_code == 201
    assert r1.json()["data"]["version"] == 1

    r2 = await client.post(
        "/api/v1/finx/risk-rules",
        json={
            "rule_code": "MAX_WIRE_CNY",
            "name": "Single Wire Limit CNY v2",
            "rule_type": "SINGLE_TXN_LIMIT",
            "currency": "CNY",
            "threshold_amount": "100000.000000",
            "score_weight": "50.00",
            "action_on_hit": "MANUAL_REVIEW",
        },
        headers=headers,
    )
    assert r2.status_code == 201
    assert r2.json()["data"]["version"] == 2

    # 2. Add VELOCITY_WINDOW rule (max 2 txns in 60s -> MANUAL_REVIEW)
    r_vel = await client.post(
        "/api/v1/finx/risk-rules",
        json={
            "rule_code": "VEL_60S",
            "name": "Rapid Fire Txn Velocity",
            "rule_type": "VELOCITY_WINDOW",
            "window_seconds": 60,
            "max_count_in_window": 2,
            "score_weight": "45.00",
            "action_on_hit": "MANUAL_REVIEW",
        },
        headers=headers,
    )
    assert r_vel.status_code == 201

    # 3. Add a blacklisted counterparty
    bl = await client.post(
        "/api/v1/finx/risk-rules/blacklist",
        json={
            "entity_type": "COUNTERPARTY",
            "entity_value": "EVIL-SHELL-999",
            "reason": "OFAC sanctions match",
            "severity": "CRITICAL",
        },
        headers=headers,
    )
    assert bl.status_code == 201

    # 4. Clean transaction -> ALLOW + Idempotency-Key replay & conflict 409
    clean_payload = {
        "transaction_ref": "TXN-OK-001",
        "customer_code": "CUST-CLEAN",
        "counterparty_code": "GOOD-VENDOR-1",
        "counterparty_country": "CN",
        "currency": "CNY",
        "amount": "12000.000000",
    }
    ev1 = await client.post(
        "/api/v1/finx/transactions/evaluate",
        json=clean_payload,
        headers={**headers, "Idempotency-Key": "idemp-txn-001"},
    )
    assert ev1.status_code == 201
    ev1_data = ev1.json()["data"]
    assert ev1_data["decision"] == "ALLOW"
    assert ev1_data["idempotent_replay"] is False
    assert ev1_data["case_id"] is None

    # Exact replay -> same ID, idempotent_replay=True
    ev1_replay = await client.post(
        "/api/v1/finx/transactions/evaluate",
        json=clean_payload,
        headers={**headers, "Idempotency-Key": "idemp-txn-001"},
    )
    assert ev1_replay.status_code == 201
    assert ev1_replay.json()["data"]["id"] == ev1_data["id"]
    assert ev1_replay.json()["data"]["idempotent_replay"] is True

    # Same Idempotency-Key with different payload -> 409 FINX_IDEMPOTENCY_CONFLICT
    ev1_conflict = await client.post(
        "/api/v1/finx/transactions/evaluate",
        json={**clean_payload, "amount": "99999.000000"},
        headers={**headers, "Idempotency-Key": "idemp-txn-001"},
    )
    assert ev1_conflict.status_code == 409
    assert ev1_conflict.json()["code"] == "FINX_IDEMPOTENCY_CONFLICT"

    # 5. Blacklisted counterparty -> BLOCK + auto-creates RiskAlert & RiskCase
    blocked_res = await client.post(
        "/api/v1/finx/transactions/evaluate",
        json={
            "transaction_ref": "TXN-BLK-001",
            "customer_code": "CUST-CLEAN",
            "counterparty_code": "EVIL-SHELL-999",
            "counterparty_country": "CN",
            "currency": "CNY",
            "amount": "150000.000000",
        },
        headers={**headers, "Idempotency-Key": "idemp-txn-blk-001"},
    )
    assert blocked_res.status_code == 201
    blk_data = blocked_res.json()["data"]
    assert blk_data["decision"] == "BLOCK"
    assert Decimal_gt(blk_data["risk_score"], "80.00")
    assert blk_data["alert_id"] is not None
    assert blk_data["case_id"] is not None


def Decimal_gt(left: str, right: str) -> bool:
    from decimal import Decimal

    return Decimal(left) >= Decimal(right)
