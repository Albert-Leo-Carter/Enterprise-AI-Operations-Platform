"""Tests for `data/quality/` (DuckDB profiler, 5 rule types including Decimal(18,6), AnalyticsRepository abstraction)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from quality.analytics_repo import (
    AnalyticsRepository,
    ClickHouseAnalyticsRepository,
    DuckDBAnalyticsRepository,
)


@pytest.mark.asyncio
async def test_duckdb_quality_rule_engine_all_five_rule_types_and_score_report(data_env):
    client = data_env["client"]
    token = data_env["mint"](tenant_id=uuid4(), user_id=uuid4(), roles=["DATA_ENGINEER"])
    headers = {"Authorization": f"Bearer {token}"}
    asset_qname = "eaop_finance.public.settlement_ledger"

    rules_payload = [
        {
            "rule_code": "qr_order_complete",
            "name": "Order ID Completeness",
            "asset_qualified_name": asset_qname,
            "field_name": "order_id",
            "rule_type": "COMPLETENESS",
            "threshold": "1.000000",
            "severity": "ERROR",
        },
        {
            "rule_code": "qr_order_unique",
            "name": "Order ID Uniqueness",
            "asset_qualified_name": asset_qname,
            "field_name": "order_id",
            "rule_type": "UNIQUENESS",
            "threshold": "1.000000",
            "severity": "ERROR",
        },
        {
            "rule_code": "qr_amount_range",
            "name": "Amount Range 0..100000",
            "asset_qualified_name": asset_qname,
            "field_name": "amount",
            "rule_type": "RANGE",
            "params": {"min": "0", "max": "100000"},
            "threshold": "1.000000",
            "severity": "ERROR",
        },
        {
            "rule_code": "qr_currency_regex",
            "name": "ISO Currency Regex",
            "asset_qualified_name": asset_qname,
            "field_name": "currency",
            "rule_type": "REGEX",
            "params": {"pattern": "^(CNY|USD|EUR)$"},
            "threshold": "1.000000",
            "severity": "ERROR",
        },
        {
            "rule_code": "qr_amount_decimal_18_6",
            "name": "Amount Decimal(18,6) Precision",
            "asset_qualified_name": asset_qname,
            "field_name": "amount",
            "rule_type": "DECIMAL_PRECISION",
            "params": {"precision": 18, "scale": 6},
            "threshold": "1.000000",
            "severity": "CRITICAL",
        },
    ]

    for rp in rules_payload:
        resp = await client.post("/api/v1/data/quality/rules", headers=headers, json=rp)
        assert resp.status_code == 200

    # 1. Clean dataset -> 100% PASSED (score = 1.000000)
    clean_eval = await client.post(
        "/api/v1/data/quality/evaluate",
        headers=headers,
        json={
            "asset_qualified_name": asset_qname,
            "records": [
                {"order_id": "ORD-001", "amount": "12345.678901", "currency": "CNY"},
                {"order_id": "ORD-002", "amount": "0.000001", "currency": "USD"},
                {"order_id": "ORD-003", "amount": "99999.999999", "currency": "EUR"},
            ],
        },
    )
    assert clean_eval.status_code == 200
    c_data = clean_eval.json()["data"]
    assert c_data["engine_name"] == "duckdb"
    assert c_data["status"] == "PASSED"
    assert c_data["rules_evaluated"] == 5
    assert c_data["rules_passed"] == 5
    assert c_data["overall_score"] == "1.000000"

    # 2. Dirty dataset: duplicate order_id, 7 decimal places (violates Decimal(18,6)), invalid currency, out-of-range
    dirty_eval = await client.post(
        "/api/v1/data/quality/evaluate",
        headers=headers,
        json={
            "asset_qualified_name": asset_qname,
            "records": [
                {"order_id": "ORD-001", "amount": "100.1234567", "currency": "CNY"},  # scale 7 > 6
                {"order_id": "ORD-001", "amount": "200000.00", "currency": "JPY"},   # dup + > max + bad currency
                {"order_id": None, "amount": "50.000000", "currency": "USD"},         # null order_id
            ],
        },
    )
    assert dirty_eval.status_code == 200
    d_data = dirty_eval.json()["data"]
    assert d_data["status"] == "FAILED"
    assert d_data["rules_passed"] == 0
    by_code = {r["rule_code"]: r for r in d_data["rule_results"]}
    assert by_code["qr_order_complete"]["failed_rows"] == 1
    assert by_code["qr_order_unique"]["failed_rows"] == 2
    assert by_code["qr_amount_range"]["failed_rows"] == 1
    assert by_code["qr_currency_regex"]["failed_rows"] == 1
    assert by_code["qr_amount_decimal_18_6"]["failed_rows"] == 1

    # 3. Run history persisted
    runs = await client.get("/api/v1/data/quality/runs", headers=headers, params={"asset_qualified_name": asset_qname})
    assert runs.status_code == 200
    assert len(runs.json()["data"]) == 2


def test_analytics_repository_abstraction_and_clickhouse_stub():
    duck_repo = DuckDBAnalyticsRepository()
    assert isinstance(duck_repo, AnalyticsRepository)
    assert duck_repo.engine_name == "duckdb"

    ch_repo = ClickHouseAnalyticsRepository("clickhouse://ch.internal:9000/eaop")
    assert isinstance(ch_repo, AnalyticsRepository)
    assert ch_repo.engine_name == "clickhouse"
    with pytest.raises(NotImplementedError):
        ch_repo.profile_dataset(asset_qualified_name="db.public.t", records=[], rules=[])
