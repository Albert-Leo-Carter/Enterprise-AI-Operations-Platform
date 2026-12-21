from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import duckdb

from app.engines.standardizer.pipeline import standardize_file


def test_standardize_csv_bankers_rounding_dedup_and_duckdb_parquet(tmp_path: Path):
    csv_content = (
        "\ufefforder_no,pay_no,type,amount,fee,status,paid_at\n"
        "ORD-001,PAY-001,SALE,\"¥1,000.00015\",6.0000,SUCCESS,2026-12-15 23:30:00\n"
        "ORD-001,PAY-001,SALE,\"¥1,000.00015\",6.0000,SUCCESS,2026-12-15 23:30:00\n"  # EXACT_DUP
        "ORD-001,PAY-001,SALE,\"¥999.0000\",6.0000,SUCCESS,2026-12-15 23:35:00\n"     # KEY_CONFLICT
        "ORD-002,PAY-002,REFUND,200.00005,0.0000,REFUNDED,2026-12-16 00:10:00\n"
    ).encode("utf-8")

    parquet_path = tmp_path / "standardized.parquet"
    res = standardize_file(
        csv_content,
        data_source_id=uuid4(),
        system_type="ORDER",
        source_timezone="Asia/Shanghai",
        default_currency="CNY",
        file_format="CSV",
        header_row_index=0,
        column_mappings={
            "business_key": "order_no",
            "external_ref_key": "pay_no",
            "trans_type": "type",
            "gross_amount": "amount",
            "fee_amount": "fee",
            "raw_status": "status",
            "biz_time": "paid_at",
        },
        status_mappings={"SUCCESS": "PAID", "REFUNDED": "REFUNDED"},
        parquet_output_path=parquet_path,
    )

    assert res.total_rows == 4
    # C4/P2 fix: ORD-001 has conflicting rows, so ALL non-exact rows of ORD-001 are marked KEY_CONFLICT
    # and excluded from valid_rows / total_amount; only ORD-002 refund remains valid.
    assert res.valid_rows == 1
    assert res.duplicate_rows == 3  # 1 EXACT_DUP + 2 KEY_CONFLICT
    assert res.conflict_rows == 2
    assert res.error_rows == 0

    flags = [r.duplicate_flag for r in res.rows]
    assert flags == ["KEY_CONFLICT", "EXACT_DUP", "KEY_CONFLICT", "NONE"]

    # Banker's rounding checks:
    # ORD-001 gross = 1000.0002, fee = 6.0000 -> net = 994.0002
    # ORD-002 refund gross = -200.0000 (200.00005 -> 200.0000 even), net = -200.0000
    assert res.rows[0].gross_amount == Decimal("1000.0002")
    assert res.rows[0].net_amount == Decimal("994.0002")
    assert res.rows[3].gross_amount == Decimal("-200.0000")
    assert res.total_amount == Decimal("-200.0000")

    # Verify Parquet DECIMAL(18,4) round-trip in DuckDB with zero float drift
    con = duckdb.connect(":memory:")
    try:
        duck_sum = con.execute(
            f"SELECT CAST(SUM(net_amount) AS VARCHAR) FROM read_parquet('{parquet_path.as_posix()}') "
            "WHERE duplicate_flag = 'NONE'"
        ).fetchone()[0]
        assert duck_sum == "-200.0000"
    finally:
        con.close()
