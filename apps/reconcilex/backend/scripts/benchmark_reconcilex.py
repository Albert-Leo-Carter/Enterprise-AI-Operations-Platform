"""ReconcileX Live Production-Path Benchmark & Cold-Archive Baseline Script.

Executes the REAL standardization + Parquet + PostgreSQL 16 COPY FROM STDIN + DuckDB
reconciliation pipeline against live PostgreSQL 16 (under reconcilex_app FORCE RLS),
measuring exact wall-clock latency, throughput (rows/s), process RSS & peak VmHWM,
Parquet compression ratio, and 0.0000 Decimal(18, 4) financial conservation.

Usage (inside reconcilex-api / worker container):
    python scripts/benchmark_reconcilex.py --rows 100000 --scope ORDER_PAYMENT --cleanup
    python scripts/benchmark_reconcilex.py --rows 250000 --scope ORDER_PAYMENT --cleanup
    python scripts/benchmark_reconcilex.py --rows 100000 --scope THREE_WAY --cleanup
"""

from __future__ import annotations

import argparse
import csv
import gc
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID

# Ensure `app` package is importable when invoked as `python scripts/benchmark_reconcilex.py`
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.decimal_utils import ZERO_DECIMAL, format_money, quantize_money
from app.core.tenant import apply_sync_rls_context
from app.core.uuid_utils import generate_uuid7
from app.db.session import SyncSessionLocal
from app.models.ingestion import DataSource, FieldMappingTemplate, ImportBatch
from app.models.reconciliation import (
    ReconciliationJob,
    ReconciliationMatch,
    ReconciliationMatchItem,
    ReconciliationRule,
)
from app.models.exception import ReconciliationException
from app.models.tenant import Tenant, User
from app.services.recon_service import run_reconciliation_job_sync
from app.services.standardization_runner import run_batch_standardization_sync


def _read_linux_mem_mb() -> tuple[float, float]:
    """Return (current_rss_mb, peak_hwm_mb) from /proc/self/status on Linux, or (0, 0) elsewhere."""
    status_path = Path("/proc/self/status")
    if not status_path.exists():
        return 0.0, 0.0
    rss_kb = 0.0
    hwm_kb = 0.0
    for line in status_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("VmRSS:"):
            rss_kb = float(line.split()[1])
        elif line.startswith("VmHWM:"):
            hwm_kb = float(line.split()[1])
    return round(rss_kb / 1024.0, 1), round(hwm_kb / 1024.0, 1)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _generate_synthetic_csvs(
    out_dir: Path,
    *,
    n_orders: int,
    scope: str,
) -> dict[str, Path]:
    """Generate realistic mixed enterprise bills (85% 1:1, 6% 1:N, 5% N:1, 2% amt diff, 1% status, 1% missing + dups)."""
    ord_path = out_dir / "bench_orders.csv"
    pay_path = out_dir / "bench_payments.csv"
    erp_path = out_dir / "bench_erp.csv"
    is_three_way = scope.upper() == "THREE_WAY"

    # Compute exact bucket cutoffs
    c_exact = int(n_orders * 0.85)
    c_1n = c_exact + int(n_orders * 0.06)
    n1_count = int(n_orders * 0.05)
    n1_count -= n1_count % 2  # keep pairs even
    c_n1 = c_1n + n1_count
    c_amt_diff = c_n1 + int(n_orders * 0.02)
    c_status_diff = c_amt_diff + int(n_orders * 0.01)

    with (
        ord_path.open("w", newline="", encoding="utf-8") as fo,
        pay_path.open("w", newline="", encoding="utf-8") as fp,
        (erp_path.open("w", newline="", encoding="utf-8") if is_three_way else open(os.devnull, "w")) as fe,
    ):
        ow = csv.writer(fo)
        pw = csv.writer(fp)
        ew = csv.writer(fe)

        ow.writerow(["order_no", "merge_key", "amount", "status", "created_at", "merchant_id"])
        pw.writerow(["pay_no", "order_no", "amount", "fee", "status", "paid_at", "merchant_id"])
        if is_three_way:
            ew.writerow(["erp_no", "order_no", "amount", "status", "shipped_at"])

        # Precompute 100 exact Decimal amounts with .1250 / .3750 / .5000 patterns to exercise Decimal(18,4)
        base_amts = [quantize_money(Decimal("49.0000") + Decimal(k) * Decimal("1.1250")) for k in range(100)]
        base_amt_strs = [f"{a:.4f}" for a in base_amts]
        diff_amt_strs = [f"{(a - Decimal('1.5000')):.4f}" for a in base_amts]
        split1_amts = [quantize_money(a * Decimal("0.6")) for a in base_amts]
        split2_amts = [quantize_money(a - s1) for a, s1 in zip(base_amts, split1_amts)]
        split1_strs = [f"{a:.4f}" for a in split1_amts]
        split2_strs = [f"{a:.4f}" for a in split2_amts]

        ts = "2026-12-20 10:15:30"
        prev_n1_amt = ZERO_DECIMAL

        for i in range(n_orders):
            k = i % 100
            okey = f"BORD-{i:07d}"
            amt_s = base_amt_strs[k]
            cp = f"MCH-{i % 200:04d}"

            if i < c_exact:
                ow.writerow([okey, "", amt_s, "PAID", ts, cp])
                pw.writerow([f"BPAY-{i:07d}", okey, amt_s, "0.0000", "SUCCESS", ts, cp])
                if is_three_way:
                    ew.writerow([f"BERP-{i:07d}", okey, amt_s, "SHIPPED", ts])
            elif i < c_1n:
                ow.writerow([okey, "", amt_s, "PAID", ts, cp])
                pw.writerow([f"BPAY-{i:07d}-1", okey, split1_strs[k], "0.0000", "SUCCESS", ts, cp])
                pw.writerow([f"BPAY-{i:07d}-2", okey, split2_strs[k], "0.0000", "SUCCESS", ts, cp])
                if is_three_way:
                    ew.writerow([f"BERP-{i:07d}", okey, amt_s, "SHIPPED", ts])
            elif i < c_n1:
                pair_idx = (i - c_1n) // 2
                mkey = f"BMERGE-{pair_idx:06d}"
                ow.writerow([okey, mkey, amt_s, "PAID", ts, cp])
                if is_three_way:
                    ew.writerow([f"BERP-{i:07d}", okey, amt_s, "SHIPPED", ts])
                if (i - c_1n) % 2 == 0:
                    prev_n1_amt = base_amts[k]
                else:
                    merged_s = f"{quantize_money(prev_n1_amt + base_amts[k]):.4f}"
                    pw.writerow([mkey, "", merged_s, "0.0000", "SUCCESS", ts, cp])
            elif i < c_amt_diff:
                ow.writerow([okey, "", amt_s, "PAID", ts, cp])
                pw.writerow([f"BPAY-{i:07d}", okey, diff_amt_strs[k], "0.0000", "SUCCESS", ts, cp])
                if is_three_way:
                    ew.writerow([f"BERP-{i:07d}", okey, amt_s, "SHIPPED", ts])
            elif i < c_status_diff:
                ow.writerow([okey, "", amt_s, "PAID", ts, cp])
                pw.writerow([f"BPAY-{i:07d}", okey, amt_s, "0.0000", "REFUNDED", ts, cp])
                if is_three_way:
                    ew.writerow([f"BERP-{i:07d}", okey, amt_s, "SHIPPED", ts])
            else:
                ow.writerow([okey, "", amt_s, "PAID", ts, cp])
                if is_three_way:
                    ew.writerow([f"BERP-{i:07d}", okey, amt_s, "SHIPPED", ts])

        # Inject 50 EXACT_DUP rows and 20 KEY_CONFLICT rows into orders to test dedup & S0 at scale
        for d in range(50):
            ow.writerow([f"BORD-{d:07d}", "", base_amt_strs[d % 100], "PAID", ts, f"MCH-{d % 200:04d}"])
        for c in range(20):
            ow.writerow([f"BORD-CONFLICT-{c:04d}", "", "100.0000", "PAID", ts, "MCH-0001"])
            ow.writerow([f"BORD-CONFLICT-{c:04d}", "", "101.0000", "PAID", ts, "MCH-0001"])

    files = {"order": ord_path, "payment": pay_path}
    if is_three_way:
        files["erp"] = erp_path
    return files


def _cleanup_bench_tenant(session: Session, tenant_id: UUID) -> dict[str, object]:
    """Cleanly delete isolated benchmark tenant rows under FORCE RLS and reclaim disk space.

    Because `reconcilex_app` intentionally has NO DELETE on immutable ledger tables
    (`standardized_transactions`, `import_batches`), cleanup uses `BENCH_CLEANUP_DB_URL`
    (table owner `reconcilex_owner`, still subject to FORCE RLS & NOBYPASSRLS) when provided.
    `audit_logs` append-only trigger is NEVER disabled or touched (~4 tiny rows per run).
    """
    cleanup_url = os.getenv("BENCH_CLEANUP_DB_URL") or os.getenv("MIGRATION_DATABASE_URL") or ""
    tables = (
        "reconciliation_exceptions",
        "reconciliation_match_items",
        "reconciliation_matches",
        "reconciliation_jobs",
        "reconciliation_rules",
        "standardized_transactions",
        "import_row_errors",
        "import_batches",
        "field_mapping_templates",
        "data_sources",
        "task_checkpoints",
        "users",
    )

    if cleanup_url:
        eng = create_engine(cleanup_url, future=True)
        try:
            OwnerSession = sessionmaker(bind=eng, future=True)
            with OwnerSession() as osess:
                apply_sync_rls_context(osess, tenant_id)
                for tbl in tables:
                    osess.execute(text(f'DELETE FROM "{tbl}" WHERE tenant_id = :tid'), {"tid": tenant_id})
                osess.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})
                osess.commit()
            # Reclaim freed pages back to OS filesystem (table owner has VACUUM rights)
            with eng.connect().execution_options(isolation_level="AUTOCOMMIT") as raw_c:
                for vtbl in (
                    "standardized_transactions",
                    "reconciliation_match_items",
                    "reconciliation_matches",
                    "reconciliation_exceptions",
                ):
                    raw_c.execute(text(f'VACUUM (FULL, ANALYZE) "{vtbl}"'))
            return {"cleaned_up": True, "mode": "owner_rls_and_vacuum_full"}
        finally:
            eng.dispose()

    apply_sync_rls_context(session, tenant_id)
    for tbl in tables:
        session.execute(text(f'DELETE FROM "{tbl}" WHERE tenant_id = :tid'), {"tid": tenant_id})
    session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})
    session.commit()
    return {"cleaned_up": True, "mode": "app_session"}


def run_benchmark(n_orders: int, scope: str, cleanup_files: bool, cleanup_db: bool) -> dict:
    scope = scope.upper()
    work_dir = Path(tempfile.mkdtemp(prefix=f"rx_bench_{n_orders}_"))
    tenant_id = generate_uuid7()
    user_id = generate_uuid7()
    bench_tag = str(tenant_id).split("-")[0]

    def _log(msg: str) -> None:
        print(f"[bench {n_orders} {scope}] {msg}", file=sys.stderr, flush=True)

    report: dict = {
        "rows_requested_orders": n_orders,
        "scope": scope,
        "tenant_id": str(tenant_id),
        "stages": {},
        "storage": {},
        "verification": {},
        "memory_mb": {},
    }

    try:
        # Stage 0: Generate realistic CSVs
        t0 = time.perf_counter()
        files = _generate_synthetic_csvs(work_dir, n_orders=n_orders, scope=scope)
        gen_sec = time.perf_counter() - t0
        csv_total_bytes = sum(p.stat().st_size for p in files.values())
        report["stages"]["generate_csv_sec"] = round(gen_sec, 3)
        report["storage"]["csv_total_mb"] = round(csv_total_bytes / (1024 * 1024), 2)

        # Stage 1: Provision isolated benchmark tenant, sources, templates, and import batches
        ord_ds_id, pay_ds_id, erp_ds_id = generate_uuid7(), generate_uuid7(), generate_uuid7()
        ord_batch_id, pay_batch_id, erp_batch_id = generate_uuid7(), generate_uuid7(), generate_uuid7()
        rule_id, job_id = generate_uuid7(), generate_uuid7()

        ord_snap = {
            "file_format": "CSV",
            "header_row_index": 0,
            "column_mappings": {
                "business_key": "order_no",
                "external_ref_key": "merge_key",
                "gross_amount": "amount",
                "raw_status": "status",
                "biz_time": "created_at",
                "counterparty_id": "merchant_id",
            },
            "status_mappings": {"PAID": "PAID"},
            "sign_rules": {},
        }
        pay_snap = {
            "file_format": "CSV",
            "header_row_index": 0,
            "column_mappings": {
                "business_key": "pay_no",
                "parent_business_key": "order_no",
                "gross_amount": "amount",
                "fee_amount": "fee",
                "raw_status": "status",
                "biz_time": "paid_at",
                "counterparty_id": "merchant_id",
            },
            "status_mappings": {"SUCCESS": "PAID", "REFUNDED": "REFUNDED"},
            "sign_rules": {},
        }
        erp_snap = {
            "file_format": "CSV",
            "header_row_index": 0,
            "column_mappings": {
                "business_key": "erp_no",
                "parent_business_key": "order_no",
                "gross_amount": "amount",
                "raw_status": "status",
                "biz_time": "shipped_at",
            },
            "status_mappings": {"SHIPPED": "SHIPPED"},
            "sign_rules": {},
        }

        # Stage files inside per-batch subdirs (matches production Upload path layout)
        ord_dir = work_dir / "b_ord"
        pay_dir = work_dir / "b_pay"
        erp_dir = work_dir / "b_erp"
        ord_dir.mkdir()
        pay_dir.mkdir()
        ord_file = ord_dir / "orders.csv"
        pay_file = pay_dir / "payments.csv"
        shutil.move(str(files["order"]), str(ord_file))
        shutil.move(str(files["payment"]), str(pay_file))
        erp_file = None
        if scope == "THREE_WAY":
            erp_dir.mkdir()
            erp_file = erp_dir / "erp.csv"
            shutil.move(str(files["erp"]), str(erp_file))

        with SyncSessionLocal() as s:
            apply_sync_rls_context(s, tenant_id)
            s.add(
                Tenant(
                    id=tenant_id,
                    tenant_code=f"bench_{bench_tag}",
                    name=f"Benchmark Tenant {n_orders}",
                    status="ACTIVE",
                )
            )
            s.add(
                User(
                    id=user_id,
                    tenant_id=tenant_id,
                    email=f"bench_{bench_tag}@reconcilex.local",
                    full_name="Bench Runner",
                    password_hash="not-for-login",
                )
            )
            s.add(
                DataSource(
                    id=ord_ds_id,
                    tenant_id=tenant_id,
                    code="BENCH_OMS",
                    name="Bench Order System",
                    system_type="ORDER",
                )
            )
            s.add(
                DataSource(
                    id=pay_ds_id,
                    tenant_id=tenant_id,
                    code="BENCH_PAY",
                    name="Bench Payment System",
                    system_type="PAYMENT",
                )
            )
            if scope == "THREE_WAY":
                s.add(
                    DataSource(
                        id=erp_ds_id,
                        tenant_id=tenant_id,
                        code="BENCH_ERP",
                        name="Bench ERP System",
                        system_type="ERP",
                    )
                )
            s.flush()

            s.add(
                ImportBatch(
                    id=ord_batch_id,
                    tenant_id=tenant_id,
                    data_source_id=ord_ds_id,
                    mapping_snapshot=ord_snap,
                    business_date_start=date(2026, 12, 20),
                    business_date_end=date(2026, 12, 20),
                    file_name="orders.csv",
                    file_storage_path=str(ord_file),
                    file_sha256=_file_sha256(ord_file),
                    idempotency_key=f"bench-ord-{bench_tag}",
                    status="UPLOADED",
                    created_by=user_id,
                )
            )
            s.add(
                ImportBatch(
                    id=pay_batch_id,
                    tenant_id=tenant_id,
                    data_source_id=pay_ds_id,
                    mapping_snapshot=pay_snap,
                    business_date_start=date(2026, 12, 20),
                    business_date_end=date(2026, 12, 20),
                    file_name="payments.csv",
                    file_storage_path=str(pay_file),
                    file_sha256=_file_sha256(pay_file),
                    idempotency_key=f"bench-pay-{bench_tag}",
                    status="UPLOADED",
                    created_by=user_id,
                )
            )
            if scope == "THREE_WAY" and erp_file is not None:
                s.add(
                    ImportBatch(
                        id=erp_batch_id,
                        tenant_id=tenant_id,
                        data_source_id=erp_ds_id,
                        mapping_snapshot=erp_snap,
                        business_date_start=date(2026, 12, 20),
                        business_date_end=date(2026, 12, 20),
                        file_name="erp.csv",
                        file_storage_path=str(erp_file),
                        file_sha256=_file_sha256(erp_file),
                        idempotency_key=f"bench-erp-{bench_tag}",
                        status="UPLOADED",
                        created_by=user_id,
                    )
                )

            rule_snap = {
                "rule_id": str(rule_id),
                "name": f"Bench {scope}",
                "recon_scope": scope,
                "left_source_id": str(ord_ds_id),
                "right_source_id": str(pay_ds_id),
                "third_source_id": str(erp_ds_id) if scope == "THREE_WAY" else None,
                "amount_field": "gross_amount",
                "amount_tolerance": "0.0100",
                "enable_1_to_n": True,
                "enable_n_to_1": True,
                "enable_subset_match": False,
                "cross_period_days": 1,
                "carryover_window_days": 31,
                "match_key_config": {},
                "status_compatibility_matrix": {},
                "version": 1,
            }
            s.add(
                ReconciliationRule(
                    id=rule_id,
                    tenant_id=tenant_id,
                    name=f"Bench {scope}",
                    recon_scope=scope,
                    left_source_id=ord_ds_id,
                    right_source_id=pay_ds_id,
                    third_source_id=erp_ds_id if scope == "THREE_WAY" else None,
                    amount_field="gross_amount",
                    amount_tolerance=Decimal("0.0100"),
                    match_key_config={},
                    status_compatibility_matrix={},
                )
            )
            s.flush()
            input_batches = {
                "left": [str(ord_batch_id)],
                "right": [str(pay_batch_id)],
                "third": [str(erp_batch_id)] if scope == "THREE_WAY" else [],
            }
            s.add(
                ReconciliationJob(
                    id=job_id,
                    tenant_id=tenant_id,
                    rule_id=rule_id,
                    rule_snapshot=rule_snap,
                    input_batch_ids=input_batches,
                    biz_date_start=date(2026, 12, 20),
                    biz_date_end=date(2026, 12, 20),
                    idempotency_key=f"bench-job-{bench_tag}",
                    status="PENDING",
                    current_stage="INIT",
                    created_by=user_id,
                )
            )
            s.commit()

        # Stage 2: Standardize & PG16 COPY ingest (Orders, Payments, optional ERP)
        e2e_start = time.perf_counter()

        with SyncSessionLocal() as s:
            t_ord = time.perf_counter()
            r_ord = run_batch_standardization_sync(
                s, tenant_id=tenant_id, batch_id=ord_batch_id, task_id=f"bench-ord-{bench_tag}"
            )
            ord_sec = time.perf_counter() - t_ord
        gc.collect()
        rss_after_ord, hwm_after_ord = _read_linux_mem_mb()
        _log(f"order ingest done: {r_ord['valid_rows']} valid rows in {ord_sec:.2f}s (RSS={rss_after_ord}MB, HWM={hwm_after_ord}MB)")

        with SyncSessionLocal() as s:
            t_pay = time.perf_counter()
            r_pay = run_batch_standardization_sync(
                s, tenant_id=tenant_id, batch_id=pay_batch_id, task_id=f"bench-pay-{bench_tag}"
            )
            pay_sec = time.perf_counter() - t_pay
        gc.collect()
        rss_after_pay, hwm_after_pay = _read_linux_mem_mb()
        _log(f"payment ingest done: {r_pay['valid_rows']} valid rows in {pay_sec:.2f}s (RSS={rss_after_pay}MB, HWM={hwm_after_pay}MB)")

        erp_sec = 0.0
        r_erp = {"valid_rows": 0}
        if scope == "THREE_WAY":
            with SyncSessionLocal() as s:
                t_erp = time.perf_counter()
                r_erp = run_batch_standardization_sync(
                    s, tenant_id=tenant_id, batch_id=erp_batch_id, task_id=f"bench-erp-{bench_tag}"
                )
                erp_sec = time.perf_counter() - t_erp
            gc.collect()
            _log(f"erp ingest done: {r_erp['valid_rows']} valid rows in {erp_sec:.2f}s")

        # Measure Parquet cold-archive storage ratio
        pq_files = list(work_dir.rglob("standardized.parquet"))
        pq_total_bytes = sum(p.stat().st_size for p in pq_files)
        report["storage"]["parquet_total_mb"] = round(pq_total_bytes / (1024 * 1024), 2)
        report["storage"]["parquet_compression_ratio"] = round(
            csv_total_bytes / max(pq_total_bytes, 1), 2
        )

        # Stage 3: Execute real DuckDB Reconciliation + PG16 COPY persistence
        with SyncSessionLocal() as s:
            t_rec = time.perf_counter()
            run_reconciliation_job_sync(
                s, tenant_id=tenant_id, job_id=job_id, task_id=f"bench-rec-{bench_tag}"
            )
            recon_sec = time.perf_counter() - t_rec
        gc.collect()
        rss_final, hwm_peak = _read_linux_mem_mb()
        _log(f"reconcile+persist done in {recon_sec:.2f}s (RSS={rss_final}MB, Peak HWM={hwm_peak}MB)")

        e2e_sec = time.perf_counter() - e2e_start
        total_ingested_rows = int(r_ord["valid_rows"]) + int(r_pay["valid_rows"]) + int(r_erp["valid_rows"])

        report["stages"]["ingest_order_sec"] = round(ord_sec, 3)
        report["stages"]["ingest_payment_sec"] = round(pay_sec, 3)
        if scope == "THREE_WAY":
            report["stages"]["ingest_erp_sec"] = round(erp_sec, 3)
        report["stages"]["reconcile_and_persist_sec"] = round(recon_sec, 3)
        report["stages"]["total_e2e_sec"] = round(e2e_sec, 3)
        report["stages"]["total_valid_rows"] = total_ingested_rows
        report["stages"]["e2e_throughput_rows_per_sec"] = round(total_ingested_rows / max(e2e_sec, 0.001), 1)
        report["stages"]["recon_throughput_rows_per_sec"] = round(total_ingested_rows / max(recon_sec, 0.001), 1)
        report["memory_mb"] = {
            "rss_after_order_ingest": rss_after_ord,
            "rss_after_payment_ingest": rss_after_pay,
            "rss_final": rss_final,
            "peak_vm_hwm": hwm_peak,
        }

        # Stage 4: Verify persisted DB counts, table footprint, & exact 0.0000 Decimal conservation
        with SyncSessionLocal() as s:
            apply_sync_rls_context(s, tenant_id)
            job = s.scalar(select(ReconciliationJob).where(ReconciliationJob.id == job_id))
            assert job is not None and job.status == "COMPLETED"
            match_cnt = s.scalar(
                select(func.count(ReconciliationMatch.id)).where(ReconciliationMatch.job_id == job_id)
            )
            item_cnt = s.scalar(
                select(func.count(ReconciliationMatchItem.id)).where(ReconciliationMatchItem.job_id == job_id)
            )
            exc_cnt = s.scalar(
                select(func.count(ReconciliationException.id)).where(ReconciliationException.job_id == job_id)
            )
            non_exc_match_diff = s.scalar(
                select(func.coalesce(func.sum(ReconciliationMatch.diff_amount), ZERO_DECIMAL)).where(
                    ReconciliationMatch.job_id == job_id,
                    ReconciliationMatch.match_status.in_(("EXACT_MATCH", "TOLERANCE_MATCH")),
                )
            )
            exc_diff_sum = s.scalar(
                select(func.coalesce(func.sum(ReconciliationException.diff_amount), ZERO_DECIMAL)).where(
                    ReconciliationException.job_id == job_id,
                    ReconciliationException.exception_type != "THREE_WAY_MISMATCH",
                )
            )
            # Measure PG16 physical relation sizes (table + indexes + TOAST) while benchmark data is hot
            bind = s.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                pg_sizes: dict[str, float] = {}
                for tbl_name in (
                    "standardized_transactions",
                    "reconciliation_matches",
                    "reconciliation_match_items",
                    "reconciliation_exceptions",
                ):
                    sz = s.execute(
                        text("SELECT pg_total_relation_size(:t)"), {"t": tbl_name}
                    ).scalar()
                    pg_sizes[tbl_name] = round(float(sz or 0) / (1024 * 1024), 2)
                report["storage"]["pg_tables_total_mb"] = pg_sizes
                report["storage"]["pg_hot_total_mb"] = round(sum(pg_sizes.values()), 2)
                if pq_total_bytes > 0:
                    report["storage"]["pg_vs_parquet_ratio"] = round(
                        report["storage"]["pg_hot_total_mb"] / max(report["storage"]["parquet_total_mb"], 0.01),
                        2,
                    )

            left_amt = quantize_money(Decimal(str(job.left_total_amount)))
            right_amt = quantize_money(Decimal(str(job.right_total_amount)))
            m_diff = quantize_money(Decimal(str(non_exc_match_diff)))
            e_diff = quantize_money(Decimal(str(exc_diff_sum)))

            conservation_delta = quantize_money((left_amt - right_amt) - (m_diff + e_diff))
            report["verification"] = {
                "job_status": job.status,
                "left_total_count": job.left_total_count,
                "right_total_count": job.right_total_count,
                "left_total_amount": format_money(left_amt),
                "right_total_amount": format_money(right_amt),
                "matched_count": job.matched_count,
                "persisted_matches": int(match_cnt or 0),
                "persisted_match_items": int(item_cnt or 0),
                "persisted_exceptions": int(exc_cnt or 0),
                "net_diff_amount": format_money(job.net_diff_amount),
                "conservation_delta": format_money(conservation_delta),
                "conservation_exact_zero": conservation_delta == ZERO_DECIMAL,
            }

            if cleanup_db:
                s.commit()  # Close read transaction before any owner cleanup / VACUUM
                report["cleanup"] = _cleanup_bench_tenant(s, tenant_id)
            else:
                report["cleanup"] = {"cleaned_up_db": False, "cleaned_up_files": cleanup_files}

    finally:
        if cleanup_files and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="ReconcileX live production-path benchmark")
    parser.add_argument("--rows", type=int, default=100_000, help="Number of synthetic order rows")
    parser.add_argument("--scope", choices=["ORDER_PAYMENT", "THREE_WAY"], default="ORDER_PAYMENT")
    parser.add_argument("--cleanup-files", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--cleanup-db", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--json-out", type=str, default="")
    args = parser.parse_args()

    res = run_benchmark(
        n_orders=args.rows,
        scope=args.scope,
        cleanup_files=args.cleanup_files,
        cleanup_db=args.cleanup_db,
    )
    out_json = json.dumps(res, ensure_ascii=False, indent=2)
    print(out_json)
    if args.json_out:
        Path(args.json_out).write_text(out_json, encoding="utf-8")


if __name__ == "__main__":
    main()
