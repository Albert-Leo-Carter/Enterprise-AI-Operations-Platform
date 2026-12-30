"""Tests for Domain 2: Deterministic Decimal(18,6) Depreciation Engine, Multi-Currency & Idempotency."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.money import CurrencyMismatchError, Money, sum_money_by_currency, to_decimal6


def test_money_forbids_cross_currency_addition_and_uses_bankers_rounding():
    # Banker's rounding (ROUND_HALF_EVEN)
    assert to_decimal6("1.0000025") == Decimal("1.000002")
    assert to_decimal6("1.0000035") == Decimal("1.000004")

    cny = Money("100.250000", "CNY")
    usd = Money("50.000000", "USD")
    with pytest.raises(CurrencyMismatchError) as exc_info:
        _ = cny + usd
    assert exc_info.value.status_code == 400
    assert exc_info.value.code == "ASSETX_CURRENCY_MISMATCH"

    with pytest.raises(CurrencyMismatchError):
        _ = cny - usd

    grouped = sum_money_by_currency([cny, Money("25.750000", "CNY"), usd])
    assert grouped == {"CNY": Decimal("126.000000"), "USD": Decimal("50.000000")}


@pytest.mark.asyncio
async def test_depreciation_straight_line_double_declining_multicurrency_and_idempotency(assetx_env):
    client = assetx_env["client"]
    tok, _, _ = assetx_env["make_token"]()
    headers = {"Authorization": f"Bearer {tok}"}

    # Asset 1 (CNY, STRAIGHT_LINE): cost=12000, salvage=0.10 (1200), life=12m -> monthly = (12000-1200)/12 = 900.000000
    a1 = (
        await client.post(
            "/api/v1/assetx/assets",
            headers=headers,
            json={
                "asset_code": "FA-SL-CNY",
                "barcode": "BC-SL-CNY",
                "asset_name": "CNY Straight Line Server",
                "asset_type": "FIXED",
                "currency": "CNY",
                "acquisition_cost": "12000.000000",
                "salvage_rate": "0.10",
                "useful_life_months": 12,
                "depreciation_method": "STRAIGHT_LINE",
            },
        )
    ).json()["data"]

    # Asset 2 (USD, DOUBLE_DECLINING): cost=10000, salvage=0.05 (500), life=20m -> monthly = 10000 * (2/20) = 1000.000000
    a2 = (
        await client.post(
            "/api/v1/assetx/assets",
            headers=headers,
            json={
                "asset_code": "IA-DDB-USD",
                "barcode": "BC-DDB-USD",
                "asset_name": "USD Double Declining Patent",
                "asset_type": "INTANGIBLE",
                "currency": "USD",
                "acquisition_cost": "10000.000000",
                "salvage_rate": "0.05",
                "useful_life_months": 20,
                "depreciation_method": "DOUBLE_DECLINING",
            },
        )
    ).json()["data"]

    # Run monthly depreciation for 2026-12 with Idempotency-Key
    idem_headers = {**headers, "Idempotency-Key": "dep-2026-12-batch-001"}
    run1 = await client.post(
        "/api/v1/assetx/depreciation/run",
        headers=idem_headers,
        json={"fiscal_period": "2026-12"},
    )
    assert run1.status_code == 201
    d1 = run1.json()["data"]
    assert d1["idempotent_replay"] is False
    assert d1["assets_processed"] == 2
    assert d1["totals_by_currency"] == {"CNY": "900.000000", "USD": "1000.000000"}

    # Verify closing NBVs
    a1_after = (await client.get(f"/api/v1/assetx/assets/{a1['id']}", headers=headers)).json()["data"]
    a2_after = (await client.get(f"/api/v1/assetx/assets/{a2['id']}", headers=headers)).json()["data"]
    assert a1_after["net_book_value"] == "11100.000000"
    assert a2_after["net_book_value"] == "9000.000000"

    # Same Idempotency-Key + same payload -> HTTP 200 idempotent replay, NO duplicate depreciation!
    run_replay = await client.post(
        "/api/v1/assetx/depreciation/run",
        headers=idem_headers,
        json={"fiscal_period": "2026-12"},
    )
    assert run_replay.status_code == 200
    d_rep = run_replay.json()["data"]
    assert d_rep["idempotent_replay"] is True
    assert d_rep["id"] == d1["id"]
    assert d_rep["totals_by_currency"] == {"CNY": "900.000000", "USD": "1000.000000"}

    # NBV unchanged after replay
    a1_still = (await client.get(f"/api/v1/assetx/assets/{a1['id']}", headers=headers)).json()["data"]
    assert a1_still["net_book_value"] == "11100.000000"

    # Same Idempotency-Key + DIFFERENT payload -> HTTP 409 ASSETX_IDEMPOTENCY_CONFLICT
    run_conflict = await client.post(
        "/api/v1/assetx/depreciation/run",
        headers=idem_headers,
        json={"fiscal_period": "2027-01"},
    )
    assert run_conflict.status_code == 409
    assert run_conflict.json()["code"] == "ASSETX_IDEMPOTENCY_CONFLICT"

    # Month 2 (2027-01) for DOUBLE_DECLINING: 9000 * (2/20) = 900.000000
    run2 = await client.post(
        "/api/v1/assetx/depreciation/run",
        headers={**headers, "Idempotency-Key": "dep-2027-01-batch-001"},
        json={"fiscal_period": "2027-01"},
    )
    assert run2.status_code == 201
    assert run2.json()["data"]["totals_by_currency"] == {"CNY": "900.000000", "USD": "900.000000"}

    # Explicitly targeting a DISPOSED asset in depreciation run -> 409 ASSETX_ASSET_DISPOSED
    await client.post(
        f"/api/v1/assetx/assets/{a1['id']}/transition",
        headers=headers,
        json={"target_status": "DISPOSED", "reason": "Retired"},
    )
    dep_disposed = await client.post(
        "/api/v1/assetx/depreciation/run",
        headers={**headers, "Idempotency-Key": "dep-2027-02-disposed"},
        json={"fiscal_period": "2027-02", "asset_ids": [a1["id"]]},
    )
    assert dep_disposed.status_code == 409
    assert dep_disposed.json()["code"] == "ASSETX_ASSET_DISPOSED"
