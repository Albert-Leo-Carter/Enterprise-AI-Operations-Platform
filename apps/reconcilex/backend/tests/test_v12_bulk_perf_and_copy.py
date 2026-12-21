"""Unit & scale regression tests for bulk COPY/Core insert, standardization & reconciler optimizations."""

from __future__ import annotations

import csv
import io
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pyarrow.parquet as pq
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.core.decimal_utils import ZERO_DECIMAL, quantize_money
from app.core.uuid_utils import generate_uuid7
from app.db.base import Base
from app.db.bulk import bulk_insert_rows
from app.engines.reconciler.engine import (
    CarryoverCandidate,
    ReconRuleConfig,
    ReconTxRecord,
    run_reconciliation,
)
from app.engines.standardizer.pipeline import standardize_file
from app.models.ingestion import DataSource, ImportBatch, StandardizedTransaction
from app.models.tenant import User
from app.services.standardization_runner import _STD_TX_COLUMNS


def test_bulk_insert_rows_validation_and_sqlite_chunking(tmp_path: Path):
    """Verify strict column validation and multi-chunk Core INSERT across SQLite bind variable boundaries."""
    db_file = tmp_path / "bulk_test.db"
    engine = create_engine(f"sqlite:///{db_file}", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)

    tenant_id = generate_uuid7()
    user_id = generate_uuid7()
    ds_id = generate_uuid7()
    batch_id = generate_uuid7()
    now_ts = datetime.now(timezone.utc)

    with Session() as s:
        s.add(
            User(
                id=user_id,
                tenant_id=tenant_id,
                email="bulk@test.local",
                full_name="Bulk",
                password_hash="x",
            )
        )
        s.add(
            DataSource(
                id=ds_id,
                tenant_id=tenant_id,
                code="OMS_BULK",
                name="OMS",
                system_type="ORDER",
            )
        )
        s.flush()
        s.add(
            ImportBatch(
                id=batch_id,
                tenant_id=tenant_id,
                data_source_id=ds_id,
                mapping_snapshot={"file_format": "CSV"},
                business_date_start=date(2026, 12, 20),
                business_date_end=date(2026, 12, 20),
                file_name="bulk.csv",
                file_storage_path=str(tmp_path / "bulk.csv"),
                file_sha256="b" * 64,
                idempotency_key="idem-bulk-1",
                status="COMPLETED",
                created_by=user_id,
            )
        )
        s.flush()

        # Unknown column must fail closed
        with pytest.raises(ValueError, match="Unknown columns"):
            bulk_insert_rows(s, StandardizedTransaction.__table__, ("id", "nonexistent_col"), [])

        # 2,000 rows * 23 columns = 46,000 params (> SQLite 32,766 limit) -> must chunk cleanly
        total_rows = 2_000
        written = bulk_insert_rows(
            s,
            StandardizedTransaction.__table__,
            _STD_TX_COLUMNS,
            (
                (
                    generate_uuid7(),
                    tenant_id,
                    batch_id,
                    ds_id,
                    "ORDER",
                    f"ORD-{i:06d}",
                    None,
                    None,
                    "SALE",
                    "CNY",
                    Decimal("100.1250"),
                    Decimal("0.1250"),
                    Decimal("100.0000"),
                    "PAID",
                    "SUCCESS",
                    now_ts,
                    date(2026, 12, 20),
                    "CP-1",
                    f"{i:064x}",
                    "NONE",
                    i + 2,
                    {"seq": i},
                    now_ts,
                )
                for i in range(total_rows)
            ),
            json_columns=frozenset({"raw_payload"}),
        )
        assert written == total_rows
        s.commit()

        cnt = s.scalar(select(func.count(StandardizedTransaction.id)))
        amt_sum = s.scalar(select(func.sum(StandardizedTransaction.net_amount)))
        assert cnt == total_rows
        assert quantize_money(Decimal(str(amt_sum))) == Decimal("200000.0000")

    engine.dispose()


def test_10k_mixed_standardization_and_three_way_reconciliation_conservation(tmp_path: Path):
    """10,000-row mixed (1:1 + 1:N + N:1 + anomalies) standardization + Parquet + THREE_WAY conservation check."""
    n_orders = 10_000
    ord_buf = io.StringIO()
    pay_buf = io.StringIO()
    erp_buf = io.StringIO()

    ord_w = csv.writer(ord_buf)
    pay_w = csv.writer(pay_buf)
    erp_w = csv.writer(erp_buf)

    ord_w.writerow(["order_no", "merge_key", "amount", "status", "created_at", "merchant_id"])
    pay_w.writerow(["pay_no", "order_no", "amount", "fee", "status", "paid_at", "merchant_id"])
    erp_w.writerow(["erp_no", "order_no", "amount", "status", "shipped_at"])

    # Partition 10,000 orders:
    # 0..8499 (8500): exact 1:1
    # 8500..9099 (600): 1:N (2 split payments per order)
    # 9100..9599 (500 -> 250 pairs): N:1 (2 orders -> 1 merged payment)
    # 9600..9799 (200): AMOUNT_DIFF (payment short by 1.5000)
    # 9800..9899 (100): STATUS_DIFF (order PAID, payment REFUNDED, ERP SHIPPED -> THREE_WAY_MISMATCH!)
    # 9900..9999 (100): MISSING_RIGHT (order PAID, no payment, ERP SHIPPED -> THREE_WAY_MISMATCH!)
    for i in range(n_orders):
        okey = f"ORD-{i:06d}"
        amt = quantize_money(Decimal("50.0000") + Decimal(i % 97) * Decimal("1.1250"))
        ts = "2026-12-20 10:00:00"
        cp = f"M-{i % 50:03d}"

        if i < 8500:
            ord_w.writerow([okey, "", f"{amt:.4f}", "PAID", ts, cp])
            pay_w.writerow([f"PAY-{i:06d}", okey, f"{amt:.4f}", "0.0000", "SUCCESS", ts, cp])
            erp_w.writerow([f"ERP-{i:06d}", okey, f"{amt:.4f}", "SHIPPED", ts])
        elif i < 9100:
            part1 = quantize_money(amt * Decimal("0.6"))
            part2 = quantize_money(amt - part1)
            ord_w.writerow([okey, "", f"{amt:.4f}", "PAID", ts, cp])
            pay_w.writerow([f"PAY-{i:06d}-A", okey, f"{part1:.4f}", "0.0000", "SUCCESS", ts, cp])
            pay_w.writerow([f"PAY-{i:06d}-B", okey, f"{part2:.4f}", "0.0000", "SUCCESS", ts, cp])
            erp_w.writerow([f"ERP-{i:06d}", okey, f"{amt:.4f}", "SHIPPED", ts])
        elif i < 9600:
            pair_idx = (i - 9100) // 2
            mkey = f"MERGE-{pair_idx:05d}"
            ord_w.writerow([okey, mkey, f"{amt:.4f}", "PAID", ts, cp])
            erp_w.writerow([f"ERP-{i:06d}", okey, f"{amt:.4f}", "SHIPPED", ts])
            if (i - 9100) % 2 == 1:
                prev_amt = quantize_money(Decimal("50.0000") + Decimal((i - 1) % 97) * Decimal("1.1250"))
                merged_amt = quantize_money(prev_amt + amt)
                pay_w.writerow([mkey, "", f"{merged_amt:.4f}", "0.0000", "SUCCESS", ts, cp])
        elif i < 9800:
            ord_w.writerow([okey, "", f"{amt:.4f}", "PAID", ts, cp])
            pay_w.writerow([f"PAY-{i:06d}", okey, f"{(amt - Decimal('1.5000')):.4f}", "0.0000", "SUCCESS", ts, cp])
            erp_w.writerow([f"ERP-{i:06d}", okey, f"{amt:.4f}", "SHIPPED", ts])
        elif i < 9900:
            ord_w.writerow([okey, "", f"{amt:.4f}", "PAID", ts, cp])
            pay_w.writerow([f"PAY-{i:06d}", okey, f"{amt:.4f}", "0.0000", "REFUNDED", ts, cp])
            erp_w.writerow([f"ERP-{i:06d}", okey, f"{amt:.4f}", "SHIPPED", ts])
        else:
            ord_w.writerow([okey, "", f"{amt:.4f}", "PAID", ts, cp])
            erp_w.writerow([f"ERP-{i:06d}", okey, f"{amt:.4f}", "SHIPPED", ts])

    t0 = time.perf_counter()
    ds_ord, ds_pay, ds_erp = uuid4(), uuid4(), uuid4()
    ord_pq = tmp_path / "ord.parquet"
    std_ord = standardize_file(
        ord_buf.getvalue().encode("utf-8"),
        data_source_id=ds_ord,
        system_type="ORDER",
        source_timezone="Asia/Shanghai",
        default_currency="CNY",
        file_format="CSV",
        header_row_index=0,
        column_mappings={
            "business_key": "order_no",
            "external_ref_key": "merge_key",
            "gross_amount": "amount",
            "raw_status": "status",
            "biz_time": "created_at",
            "counterparty_id": "merchant_id",
        },
        status_mappings={"PAID": "PAID"},
        parquet_output_path=ord_pq,
    )
    std_pay = standardize_file(
        pay_buf.getvalue().encode("utf-8"),
        data_source_id=ds_pay,
        system_type="PAYMENT",
        source_timezone="Asia/Shanghai",
        default_currency="CNY",
        file_format="CSV",
        header_row_index=0,
        column_mappings={
            "business_key": "pay_no",
            "parent_business_key": "order_no",
            "gross_amount": "amount",
            "fee_amount": "fee",
            "raw_status": "status",
            "biz_time": "paid_at",
            "counterparty_id": "merchant_id",
        },
        status_mappings={"SUCCESS": "PAID", "REFUNDED": "REFUNDED"},
    )
    std_erp = standardize_file(
        erp_buf.getvalue().encode("utf-8"),
        data_source_id=ds_erp,
        system_type="ERP",
        source_timezone="Asia/Shanghai",
        default_currency="CNY",
        file_format="CSV",
        header_row_index=0,
        column_mappings={
            "business_key": "erp_no",
            "parent_business_key": "order_no",
            "gross_amount": "amount",
            "raw_status": "status",
            "biz_time": "shipped_at",
        },
        status_mappings={"SHIPPED": "SHIPPED"},
    )

    assert std_ord.valid_rows == 10_000
    assert std_pay.valid_rows == 10_250  # 8500 + 1200 + 250 + 200 + 100
    assert std_erp.valid_rows == 10_000
    # Verify Parquet decimal128(18, 4) column exactness
    pq_tbl = pq.read_table(ord_pq)
    assert pq_tbl.num_rows == 10_000
    assert str(pq_tbl.schema.field("net_amount").type) == "decimal128(18, 4)"

    def _to_tx(rows, sys_type):
        return [
            ReconTxRecord(
                id=r.id,
                business_key=r.business_key,
                parent_business_key=r.parent_business_key,
                external_ref_key=r.external_ref_key,
                trans_type=r.trans_type,
                amount=r.gross_amount,
                standard_status=r.standard_status,
                biz_time=r.biz_time,
                biz_date=r.biz_date,
                counterparty_id=r.counterparty_id,
                duplicate_flag=r.duplicate_flag,
                system_type=sys_type,
            )
            for r in rows
        ]

    left_tx = _to_tx(std_ord.rows, "ORDER")
    right_tx = _to_tx(std_pay.rows, "PAYMENT")
    third_tx = _to_tx(std_erp.rows, "ERP")

    # 1) ORDER_PAYMENT exact conservation verification
    op_res = run_reconciliation(
        left_tx,
        right_tx,
        ReconRuleConfig(recon_scope="ORDER_PAYMENT", amount_tolerance=Decimal("0.0100")),
    )
    assert op_res.stage_stats["S1_EXACT"]["matched"] == 8500
    assert op_res.stage_stats["S2_1_TO_N"]["matched"] == 600
    assert op_res.stage_stats["S3_N_TO_1"]["matched"] == 250
    assert op_res.matched_count == 9350
    assert len(op_res.exceptions) == 400  # 200 AMOUNT_DIFF + 100 STATUS_DIFF + 100 MISSING_RIGHT

    # Exact financial conservation: left_total - right_total == sum(match_diffs_without_exc) + sum(exc_diffs)
    non_exc_match_diffs = sum(
        (m.diff_amount for m in op_res.matches if m.match_status in ("EXACT_MATCH", "TOLERANCE_MATCH")),
        ZERO_DECIMAL,
    )
    exc_diffs = sum((e.diff_amount for e in op_res.exceptions), ZERO_DECIMAL)
    conservation_delta = quantize_money(
        (op_res.left_total_amount - op_res.right_total_amount) - (non_exc_match_diffs + exc_diffs)
    )
    assert conservation_delta == ZERO_DECIMAL, f"Precision drift detected: {conservation_delta}"

    # 2) THREE_WAY composite risk detection
    tw_res = run_reconciliation(
        left_tx,
        right_tx,
        ReconRuleConfig(recon_scope="THREE_WAY", amount_tolerance=Decimal("0.0100")),
        third_records=third_tx,
    )
    assert tw_res.stage_stats["S6_THREE_WAY"]["composite_anomalies"] == 200  # 100 refunded+shipped + 100 missing_pay+shipped
    elapsed = time.perf_counter() - t0
    assert elapsed < 30.0, f"10k E2E standardization + OP + THREE_WAY unexpectedly slow: {elapsed:.2f}s"


def test_indexed_carryover_settlement_parity():
    """Verify O(M+N) key-indexed carryover settlement settles both 1:1 and 1:N carryovers deterministically."""
    now = datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
    co_1 = CarryoverCandidate(
        carryover_id=generate_uuid7(),
        version=1,
        pair_scope="LEFT_RIGHT",
        anchor_side="LEFT",
        waiting_side="RIGHT",
        origin_tx_id=generate_uuid7(),
        match_business_key="CO-ORD-1",
        match_parent_key=None,
        match_external_key="EXT-CO-1",
        expected_amount=Decimal("200.0000"),
        anchor_status="PAID",
        origin_biz_date=date(2026, 12, 20),
        target_settle_date=date(2026, 12, 25),
    )
    co_2 = CarryoverCandidate(
        carryover_id=generate_uuid7(),
        version=1,
        pair_scope="LEFT_RIGHT",
        anchor_side="LEFT",
        waiting_side="RIGHT",
        origin_tx_id=generate_uuid7(),
        match_business_key="CO-ORD-2",
        match_parent_key=None,
        match_external_key=None,
        expected_amount=Decimal("300.0000"),
        anchor_status="PAID",
        origin_biz_date=date(2026, 12, 20),
        target_settle_date=date(2026, 12, 25),
    )
    right_records = [
        ReconTxRecord(
            id=generate_uuid7(),
            business_key="PAY-CO-1",
            parent_business_key="CO-ORD-1",
            external_ref_key="EXT-CO-1",
            trans_type="SALE",
            amount=Decimal("200.0000"),
            standard_status="SETTLED",
            biz_time=now,
            biz_date=date(2026, 12, 21),
            counterparty_id=None,
            duplicate_flag="NONE",
            system_type="PAYMENT",
        ),
        ReconTxRecord(
            id=generate_uuid7(),
            business_key="PAY-CO-2A",
            parent_business_key="CO-ORD-2",
            external_ref_key=None,
            trans_type="SALE",
            amount=Decimal("180.0000"),
            standard_status="PAID",
            biz_time=now,
            biz_date=date(2026, 12, 21),
            counterparty_id=None,
            duplicate_flag="NONE",
            system_type="PAYMENT",
        ),
        ReconTxRecord(
            id=generate_uuid7(),
            business_key="PAY-CO-2B",
            parent_business_key="CO-ORD-2",
            external_ref_key=None,
            trans_type="SALE",
            amount=Decimal("120.0000"),
            standard_status="PAID",
            biz_time=now,
            biz_date=date(2026, 12, 21),
            counterparty_id=None,
            duplicate_flag="NONE",
            system_type="PAYMENT",
        ),
    ]

    res = run_reconciliation(
        [],
        right_records,
        ReconRuleConfig(recon_scope="ORDER_PAYMENT", amount_tolerance=Decimal("0.0000")),
        open_carryovers=[co_1, co_2],
    )
    assert res.carryover_settled_count == 2
    assert res.carryover_settled_amount == Decimal("500.0000")
    assert len(res.exceptions) == 0
    rels = {m.match_key_value: m.match_relation for m in res.matches}
    assert rels == {"CO-ORD-1": "CARRYOVER_1_TO_1", "CO-ORD-2": "CARRYOVER_1_TO_N"}
