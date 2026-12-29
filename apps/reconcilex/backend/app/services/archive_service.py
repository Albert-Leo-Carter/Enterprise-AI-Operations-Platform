"""V1.2.1 Cold Parquet Archival Engine (ZSTD re-compression + DuckDB exact 0.0000 verification).

Invariants:
- NEVER deletes or mutates PostgreSQL append-only `standardized_transactions` ledger rows.
- Fail-closed eligibility guard: only COMPLETED batches with zero running jobs, zero unclosed
  exceptions, and zero OPEN_CARRYOVER entries may be archived.
- Every archived ZSTD Parquet undergoes 3-way verification BEFORE being marked VERIFIED or
  pruning any hot working file:
    1) File SHA-256 match
    2) DuckDB exact row-count & valid-row count match
    3) DuckDB DECIMAL(18, 4) net_amount sum == ImportBatch.total_amount (exact 0.0000 delta)
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

import duckdb
import pyarrow.parquet as pq
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.decimal_utils import ZERO_DECIMAL, format_money, quantize_money
from app.core.exceptions import NotFoundError
from app.core.platform_bridge import shared_redact_sensitive_text
from app.core.security import acquire_distributed_lock
from app.core.tenant import apply_sync_rls_context, tenant_sync_session
from app.db.session import SyncSessionLocal
from app.models.archive import ColdArchiveRecord
from app.models.carryover import CrossPeriodCarryover
from app.models.exception import ReconciliationException
from app.models.governance import AuditLog
from app.models.ingestion import ImportBatch
from app.models.reconciliation import ReconciliationJob
from app.models.tenant import Tenant

_CLOSED_EXCEPTION_STATUSES: frozenset[str] = frozenset({"CLOSED_VERIFIED", "IGNORED"})
_ACTIVE_JOB_STATUSES: frozenset[str] = frozenset({"PENDING", "RUNNING"})
logger = logging.getLogger(__name__)


class ArchiveStorageBackend(Protocol):
    backend_name: str

    def store_zstd_parquet(
        self,
        *,
        tenant_id: UUID,
        batch_id: UUID,
        business_date_end: date,
        staged_file: Path,
    ) -> str: ...

    def resolve_local_path(self, archive_uri: str) -> Path: ...


class LocalColdArchiveBackend:
    """Atomic local/NFS cold storage backend with strict path-traversal containment."""

    backend_name: str = "LOCAL_COLD"

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def store_zstd_parquet(
        self,
        *,
        tenant_id: UUID,
        batch_id: UUID,
        business_date_end: date,
        staged_file: Path,
    ) -> str:
        rel_dir = Path(str(tenant_id)) / f"{business_date_end.year:04d}" / f"{business_date_end.month:02d}"
        dest_dir = (self.root_dir / rel_dir).resolve()
        if not dest_dir.is_relative_to(self.root_dir):
            raise ValueError("Archive destination escapes configured COLD_ARCHIVE_ROOT")
        dest_dir.mkdir(parents=True, exist_ok=True)

        dest_path = (dest_dir / f"{batch_id}.zstd.parquet").resolve()
        if not dest_path.is_relative_to(self.root_dir):
            raise ValueError("Archive file escapes configured COLD_ARCHIVE_ROOT")

        # Write via temp file in same directory so os.replace() is atomic on POSIX/Windows
        tmp_path = dest_dir / f".{batch_id}.{os.getpid()}.tmp"
        try:
            with staged_file.open("rb") as src, tmp_path.open("wb") as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
            os.replace(tmp_path, dest_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        return str(dest_path)

    def resolve_local_path(self, archive_uri: str) -> Path:
        p = Path(archive_uri).resolve()
        if not p.is_relative_to(self.root_dir):
            raise ValueError("Archive URI is outside configured COLD_ARCHIVE_ROOT")
        return p


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _recompress_parquet_to_zstd(src_path: Path, dst_path: Path, *, zstd_level: int = 6) -> None:
    """Stream row groups from source Parquet to ZSTD Parquet while preserving exact Arrow schema."""
    pf = pq.ParquetFile(src_path)
    with pq.ParquetWriter(
        dst_path,
        pf.schema_arrow,
        compression="zstd",
        compression_level=zstd_level,
    ) as writer:
        for rg_idx in range(pf.num_row_groups):
            writer.write_table(pf.read_row_group(rg_idx))


def _duckdb_verify_parquet(
    parquet_path: Path,
    *,
    expected_total_rows: int,
    expected_valid_rows: int,
    expected_total_amount: Decimal,
) -> dict[str, Any]:
    """Read archived Parquet with isolated in-memory DuckDB and verify exact Decimal(18,4) conservation."""
    con = duckdb.connect(database=":memory:")
    try:
        row = con.execute(
            """
            SELECT
                COUNT(*)::BIGINT AS total_rows,
                COALESCE(SUM(CASE WHEN duplicate_flag = 'NONE' THEN 1 ELSE 0 END), 0)::BIGINT AS valid_rows,
                COALESCE(
                    CAST(
                        SUM(
                            CASE
                                WHEN duplicate_flag = 'NONE' THEN net_amount
                                ELSE CAST(0 AS DECIMAL(18, 4))
                            END
                        ) AS DECIMAL(18, 4)
                    ),
                    CAST(0 AS DECIMAL(18, 4))
                )::VARCHAR AS total_net_amount
            FROM read_parquet(?)
            """,
            [str(parquet_path)],
        ).fetchone()
    finally:
        con.close()

    actual_total_rows = int(row[0] or 0)
    actual_valid_rows = int(row[1] or 0)
    actual_amount = quantize_money(Decimal(str(row[2] or "0.0000")))
    expected_amt_q = quantize_money(Decimal(str(expected_total_amount)))
    diff_amt = quantize_money(expected_amt_q - actual_amount)

    row_ok = actual_total_rows == expected_total_rows and actual_valid_rows == expected_valid_rows
    amt_ok = diff_amt == ZERO_DECIMAL
    return {
        "actual_total_rows": actual_total_rows,
        "actual_valid_rows": actual_valid_rows,
        "expected_amount": expected_amt_q,
        "actual_amount": actual_amount,
        "diff_amount": diff_amt,
        "row_count_match": row_ok,
        "amount_exact_zero": amt_ok,
    }


def _check_batch_closed_loop(session: Session, *, tenant_id: UUID, batch: ImportBatch) -> tuple[bool, str]:
    """Ensure batch is COMPLETED, not already archived, has source Parquet, and is fully closed."""
    if batch.status != "COMPLETED":
        return False, f"batch_status_not_completed:{batch.status}"

    existing_verified = session.scalar(
        select(ColdArchiveRecord.id).where(
            ColdArchiveRecord.tenant_id == tenant_id,
            ColdArchiveRecord.batch_id == batch.id,
            ColdArchiveRecord.status == "VERIFIED",
        )
    )
    if existing_verified is not None:
        return False, "already_archived"

    if not batch.parquet_path or not Path(batch.parquet_path).is_file():
        return False, "source_parquet_missing"

    # Identify all reconciliation jobs referencing this batch
    batch_id_str = str(batch.id)
    jobs = session.execute(
        select(ReconciliationJob.id, ReconciliationJob.status, ReconciliationJob.input_batch_ids).where(
            ReconciliationJob.tenant_id == tenant_id
        )
    ).all()
    related_job_ids: list[UUID] = []
    for jid, jstatus, input_batches in jobs:
        if not isinstance(input_batches, dict):
            continue
        referenced = False
        for side in ("left", "right", "third"):
            side_list = input_batches.get(side) or []
            if batch_id_str in side_list:
                referenced = True
                break
        if referenced:
            if jstatus in _ACTIVE_JOB_STATUSES:
                return False, f"active_reconciliation_job:{jid}"
            related_job_ids.append(jid)

    if related_job_ids:
        open_exc = session.scalar(
            select(ReconciliationException.id)
            .where(
                ReconciliationException.tenant_id == tenant_id,
                ReconciliationException.job_id.in_(related_job_ids),
                ~ReconciliationException.status.in_(_CLOSED_EXCEPTION_STATUSES),
            )
            .limit(1)
        )
        if open_exc is not None:
            return False, "unclosed_reconciliation_exceptions"

        open_co = session.scalar(
            select(CrossPeriodCarryover.id)
            .where(
                CrossPeriodCarryover.tenant_id == tenant_id,
                CrossPeriodCarryover.origin_job_id.in_(related_job_ids),
                CrossPeriodCarryover.status == "OPEN_CARRYOVER",
            )
            .limit(1)
        )
        if open_co is not None:
            return False, "open_cross_period_carryovers"

    return True, "eligible"


def _safe_prune_hot_files(batch: ImportBatch, *, storage_root: Path) -> bool:
    """Remove hot working files ONLY if strictly contained within STORAGE_ROOT."""
    resolved_root = storage_root.resolve()
    pruned_any = False
    for raw_path in (batch.parquet_path, batch.file_storage_path):
        if not raw_path:
            continue
        p = Path(raw_path).resolve()
        if p.is_file() and p.is_relative_to(resolved_root):
            p.unlink(missing_ok=True)
            pruned_any = True
    return pruned_any


def archive_single_batch_sync(
    session: Session,
    *,
    tenant_id: UUID,
    batch: ImportBatch,
    backend: ArchiveStorageBackend,
    prune_hot_files: bool = False,
    triggered_by: UUID | None = None,
    trace_id: str = "cold-archive",
) -> dict[str, Any]:
    """Archive one eligible ImportBatch into ZSTD Parquet and verify SHA-256 + Decimal conservation."""
    settings = get_settings()
    eligible, reason = _check_batch_closed_loop(session, tenant_id=tenant_id, batch=batch)
    if not eligible:
        return {"batch_id": str(batch.id), "outcome": "SKIPPED", "reason": reason}

    src_parquet = Path(batch.parquet_path)  # type: ignore[arg-type]
    src_raw = Path(batch.file_storage_path) if batch.file_storage_path else None
    source_bytes = src_parquet.stat().st_size + (
        src_raw.stat().st_size if (src_raw is not None and src_raw.is_file()) else 0
    )
    expected_pq_rows = max(batch.total_rows - batch.error_rows, 0)

    # Check if an earlier FAILED attempt exists for this (tenant_id, batch_id)
    record = session.scalar(
        select(ColdArchiveRecord).where(
            ColdArchiveRecord.tenant_id == tenant_id,
            ColdArchiveRecord.batch_id == batch.id,
        )
    )
    now_ts = datetime.now(timezone.utc)

    with tempfile.TemporaryDirectory(prefix="rx_zstd_stage_") as tmpdir:
        staged_zstd = Path(tmpdir) / f"{batch.id}.zstd.parquet"
        try:
            _recompress_parquet_to_zstd(
                src_parquet,
                staged_zstd,
                zstd_level=settings.COLD_ARCHIVE_ZSTD_LEVEL,
            )
            archive_sha256 = _sha256_file(staged_zstd)
            archived_bytes = staged_zstd.stat().st_size

            # Store atomically in cold backend BEFORE readback verification on destination file
            archive_uri = backend.store_zstd_parquet(
                tenant_id=tenant_id,
                batch_id=batch.id,
                business_date_end=batch.business_date_end,
                staged_file=staged_zstd,
            )
            dest_local = backend.resolve_local_path(archive_uri)
            dest_sha256 = _sha256_file(dest_local)
            verify_res = _duckdb_verify_parquet(
                dest_local,
                expected_total_rows=expected_pq_rows,
                expected_valid_rows=batch.valid_rows,
                expected_total_amount=quantize_money(Decimal(str(batch.total_amount))),
            )

            sha_ok = dest_sha256 == archive_sha256
            if not (sha_ok and verify_res["row_count_match"] and verify_res["amount_exact_zero"]):
                dest_local.unlink(missing_ok=True)
                err_msg = (
                    f"Cold archive verification failed: sha_ok={sha_ok}, "
                    f"row_ok={verify_res['row_count_match']} "
                    f"(got {verify_res['actual_total_rows']}/{verify_res['actual_valid_rows']}), "
                    f"amount_diff={format_money(verify_res['diff_amount'])}"
                )
                raise ValueError(err_msg)

            # RX08: Commit verified ColdArchiveRecord & AuditLog BEFORE pruning any hot files
            if record is None:
                record = ColdArchiveRecord(
                    tenant_id=tenant_id,
                    batch_id=batch.id,
                    data_source_id=batch.data_source_id,
                    archive_backend=backend.backend_name,
                    archive_uri=archive_uri,
                    compression_codec="zstd",
                    source_file_bytes=source_bytes,
                    archived_file_bytes=archived_bytes,
                    row_count=verify_res["actual_total_rows"],
                    total_amount=verify_res["actual_amount"],
                    archive_sha256=dest_sha256,
                    business_date_start=batch.business_date_start,
                    business_date_end=batch.business_date_end,
                    status="VERIFIED",
                    verified_at=now_ts,
                    hot_source_pruned=False,
                    error_message=None,
                    triggered_by=triggered_by,
                )
                session.add(record)
            else:
                record.archive_backend = backend.backend_name
                record.archive_uri = archive_uri
                record.compression_codec = "zstd"
                record.source_file_bytes = source_bytes
                record.archived_file_bytes = archived_bytes
                record.row_count = verify_res["actual_total_rows"]
                record.total_amount = verify_res["actual_amount"]
                record.archive_sha256 = dest_sha256
                record.status = "VERIFIED"
                record.verified_at = now_ts
                record.hot_source_pruned = False
                record.error_message = None
                record.triggered_by = triggered_by

            session.flush()
            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor_type="USER" if triggered_by else "SYSTEM",
                    actor_id=str(triggered_by) if triggered_by else "cold-archiver",
                    action="BATCH_COLD_ARCHIVED",
                    resource_type="cold_archive_record",
                    resource_id=record.id,
                    after_state={
                        "batch_id": str(batch.id),
                        "archive_backend": backend.backend_name,
                        "archive_uri": archive_uri,
                        "source_file_bytes": source_bytes,
                        "archived_file_bytes": archived_bytes,
                        "row_count": verify_res["actual_total_rows"],
                        "total_amount": format_money(verify_res["actual_amount"]),
                        "archive_sha256": dest_sha256,
                        "hot_source_pruned": False,
                    },
                    trace_id=trace_id[:64],
                )
            )
            session.commit()

            # Step 2 (retryable): Only prune hot working files AFTER DB commit succeeded
            pruned = False
            if prune_hot_files:
                try:
                    pruned = _safe_prune_hot_files(batch, storage_root=settings.storage_path)
                    if pruned:
                        apply_sync_rls_context(session, tenant_id)
                        record.hot_source_pruned = True
                        session.add(
                            AuditLog(
                                tenant_id=tenant_id,
                                actor_type="USER" if triggered_by else "SYSTEM",
                                actor_id=str(triggered_by) if triggered_by else "cold-archiver",
                                action="COLD_ARCHIVE_HOT_PRUNED",
                                resource_type="cold_archive_record",
                                resource_id=record.id,
                                after_state={
                                    "batch_id": str(batch.id),
                                    "hot_source_pruned": True,
                                },
                                trace_id=trace_id[:64],
                            )
                        )
                        session.commit()
                except Exception as prune_exc:
                    session.rollback()
                    logger.warning(
                        "Hot file pruning after committed cold archive %s failed (retryable): %s",
                        record.id,
                        shared_redact_sensitive_text(str(prune_exc)),
                    )

            try:
                from app.core.metrics import record_cold_archive_saved

                record_cold_archive_saved(backend.backend_name, max(source_bytes - archived_bytes, 0))
            except Exception:
                pass

            return {
                "batch_id": str(batch.id),
                "archive_id": str(record.id),
                "outcome": "ARCHIVED",
                "source_file_bytes": source_bytes,
                "archived_file_bytes": archived_bytes,
                "saved_bytes": max(source_bytes - archived_bytes, 0),
                "hot_source_pruned": pruned,
            }
        except Exception as exc:
            session.rollback()
            apply_sync_rls_context(session, tenant_id)
            err_rec = session.scalar(
                select(ColdArchiveRecord).where(
                    ColdArchiveRecord.tenant_id == tenant_id,
                    ColdArchiveRecord.batch_id == batch.id,
                )
            )
            if err_rec is None:
                err_rec = ColdArchiveRecord(
                    tenant_id=tenant_id,
                    batch_id=batch.id,
                    data_source_id=batch.data_source_id,
                    archive_backend=backend.backend_name,
                    archive_uri="",
                    compression_codec="zstd",
                    source_file_bytes=source_bytes,
                    archived_file_bytes=0,
                    row_count=expected_pq_rows,
                    total_amount=quantize_money(Decimal(str(batch.total_amount))),
                    archive_sha256="",
                    business_date_start=batch.business_date_start,
                    business_date_end=batch.business_date_end,
                    status="FAILED",
                    hot_source_pruned=False,
                    error_message=str(exc)[:1000],
                    triggered_by=triggered_by,
                )
                session.add(err_rec)
            else:
                err_rec.status = "FAILED"
                err_rec.error_message = str(exc)[:1000]
            session.flush()
            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor_type="USER" if triggered_by else "SYSTEM",
                    actor_id=str(triggered_by) if triggered_by else "cold-archiver",
                    action="COLD_ARCHIVE_FAILED",
                    resource_type="cold_archive_record",
                    resource_id=err_rec.id,
                    after_state={"batch_id": str(batch.id), "error": str(exc)[:300]},
                    trace_id=trace_id[:64],
                )
            )
            session.commit()
            return {"batch_id": str(batch.id), "outcome": "FAILED", "reason": str(exc)}


def run_tenant_cold_archive_sync(
    session: Session,
    *,
    tenant_id: UUID,
    batch_id: UUID | None = None,
    retention_days: int | None = None,
    dry_run: bool = False,
    prune_hot_files: bool | None = None,
    limit: int = 50,
    triggered_by: UUID | None = None,
    trace_id: str = "cold-archive",
) -> dict[str, Any]:
    """Scan and archive eligible closed batches for a single tenant under strict RLS."""
    settings = get_settings()
    apply_sync_rls_context(session, tenant_id)

    effective_retention = (
        retention_days if retention_days is not None else settings.COLD_ARCHIVE_RETENTION_DAYS
    )
    effective_prune = (
        prune_hot_files if prune_hot_files is not None else settings.COLD_ARCHIVE_PRUNE_HOT_FILES
    )
    cutoff_date = date.today() - timedelta(days=effective_retention)

    backend = LocalColdArchiveBackend(settings.cold_archive_path)
    details: list[dict[str, Any]] = []
    archived_cnt = 0
    skipped_cnt = 0
    failed_cnt = 0
    scanned_cnt = 0

    def _process_batches(chunk: list[ImportBatch]) -> None:
        nonlocal archived_cnt, skipped_cnt, failed_cnt, scanned_cnt
        for batch in chunk:
            if batch_id is None and archived_cnt >= limit:
                break
            scanned_cnt += 1
            if dry_run:
                ok, reason = _check_batch_closed_loop(session, tenant_id=tenant_id, batch=batch)
                details.append(
                    {
                        "batch_id": str(batch.id),
                        "business_date_end": batch.business_date_end.isoformat(),
                        "outcome": "ELIGIBLE" if ok else "SKIPPED",
                        "reason": reason,
                    }
                )
                if ok:
                    archived_cnt += 1
                else:
                    skipped_cnt += 1
                continue

            item_res = archive_single_batch_sync(
                session,
                tenant_id=tenant_id,
                batch=batch,
                backend=backend,
                prune_hot_files=effective_prune,
                triggered_by=triggered_by,
                trace_id=trace_id,
            )
            details.append(item_res)
            if item_res["outcome"] == "ARCHIVED":
                archived_cnt += 1
            elif item_res["outcome"] == "SKIPPED":
                skipped_cnt += 1
            else:
                failed_cnt += 1

    if batch_id is not None:
        single_stmt = select(ImportBatch).where(
            ImportBatch.tenant_id == tenant_id,
            ImportBatch.status == "COMPLETED",
            ImportBatch.id == batch_id,
        )
        batches = list(session.scalars(single_stmt).all())
        if not batches:
            raise NotFoundError(f"Completed import batch {batch_id} not found")
        _process_batches(batches)
    else:
        # RX09: Exclude already-VERIFIED batches in SQL and advance keyset cursor so 51+ batches are never starved
        already_verified_exists = (
            select(ColdArchiveRecord.id)
            .where(
                ColdArchiveRecord.tenant_id == tenant_id,
                ColdArchiveRecord.batch_id == ImportBatch.id,
                ColdArchiveRecord.status == "VERIFIED",
            )
            .exists()
        )
        max_scan = max(limit * 4, 200)
        cursor: tuple[date, datetime, UUID] | None = None
        while archived_cnt < limit and scanned_cnt < max_scan:
            page_size = min(limit, max_scan - scanned_cnt)
            stmt = select(ImportBatch).where(
                ImportBatch.tenant_id == tenant_id,
                ImportBatch.status == "COMPLETED",
                ImportBatch.business_date_end <= cutoff_date,
                ~already_verified_exists,
            )
            if cursor is not None:
                c_end, c_created, c_id = cursor
                stmt = stmt.where(
                    or_(
                        ImportBatch.business_date_end > c_end,
                        and_(
                            ImportBatch.business_date_end == c_end,
                            ImportBatch.created_at > c_created,
                        ),
                        and_(
                            ImportBatch.business_date_end == c_end,
                            ImportBatch.created_at == c_created,
                            ImportBatch.id > c_id,
                        ),
                    )
                )
            stmt = stmt.order_by(
                ImportBatch.business_date_end.asc(),
                ImportBatch.created_at.asc(),
                ImportBatch.id.asc(),
            ).limit(page_size)
            chunk = list(session.scalars(stmt).all())
            if not chunk:
                break
            _process_batches(chunk)
            last = chunk[-1]
            cursor = (last.business_date_end, last.created_at, last.id)
            if len(chunk) < page_size:
                break

    return {
        "dry_run": dry_run,
        "scanned": scanned_cnt,
        "archived": archived_cnt,
        "skipped": skipped_cnt,
        "failed": failed_cnt,
        "details": details,
    }


def verify_archive_record_sync(
    session: Session,
    *,
    tenant_id: UUID,
    archive_id: UUID,
    actor_id: str,
    trace_id: str = "archive-verify",
) -> dict[str, Any]:
    """Re-verify an existing cold archive file via SHA-256 + DuckDB exact Decimal(18,4) conservation."""
    settings = get_settings()
    apply_sync_rls_context(session, tenant_id)

    record = session.scalar(
        select(ColdArchiveRecord).where(
            ColdArchiveRecord.id == archive_id,
            ColdArchiveRecord.tenant_id == tenant_id,
        )
    )
    if record is None:
        raise NotFoundError(f"Cold archive record {archive_id} not found")

    batch = session.scalar(
        select(ImportBatch).where(
            ImportBatch.id == record.batch_id,
            ImportBatch.tenant_id == tenant_id,
        )
    )
    if batch is None:
        raise NotFoundError(f"Import batch {record.batch_id} not found")

    backend = LocalColdArchiveBackend(settings.cold_archive_path)
    now_ts = datetime.now(timezone.utc)
    expected_amt = quantize_money(Decimal(str(batch.total_amount)))

    archive_path: Path | None = None
    if record.archive_uri:
        try:
            archive_path = backend.resolve_local_path(record.archive_uri)
        except ValueError:
            archive_path = None

    if archive_path is None or not archive_path.is_file():
        verified = False
        sha_ok = False
        row_ok = False
        amt_ok = False
        actual_amt = ZERO_DECIMAL
        diff_amt = expected_amt
    else:
        actual_sha = _sha256_file(archive_path)
        sha_ok = actual_sha == record.archive_sha256
        try:
            v = _duckdb_verify_parquet(
                archive_path,
                expected_total_rows=max(batch.total_rows - batch.error_rows, 0),
                expected_valid_rows=batch.valid_rows,
                expected_total_amount=expected_amt,
            )
            row_ok = bool(v["row_count_match"])
            amt_ok = bool(v["amount_exact_zero"])
            actual_amt = v["actual_amount"]
            diff_amt = v["diff_amount"]
        except Exception:
            row_ok = False
            amt_ok = False
            actual_amt = ZERO_DECIMAL
            diff_amt = expected_amt
        verified = sha_ok and row_ok and amt_ok

    if verified:
        record.status = "VERIFIED"
        record.verified_at = now_ts
        record.error_message = None
    else:
        record.status = "FAILED"
        record.error_message = (
            f"Verification failed: sha={sha_ok}, rows={row_ok}, diff={format_money(diff_amt)}"
        )

    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_type="USER",
            actor_id=actor_id,
            action="COLD_ARCHIVE_VERIFIED" if verified else "COLD_ARCHIVE_VERIFY_FAILED",
            resource_type="cold_archive_record",
            resource_id=record.id,
            after_state={
                "batch_id": str(record.batch_id),
                "verified": verified,
                "sha256_match": sha_ok,
                "row_count_match": row_ok,
                "amount_exact_zero": amt_ok,
                "diff_amount": format_money(diff_amt),
            },
            trace_id=trace_id[:64],
        )
    )
    session.commit()

    return {
        "archive_id": record.id,
        "batch_id": record.batch_id,
        "verified": verified,
        "sha256_match": sha_ok,
        "row_count_match": row_ok,
        "amount_exact_zero": amt_ok,
        "expected_amount": format_money(expected_amt),
        "actual_amount": format_money(actual_amt),
        "diff_amount": format_money(diff_amt),
        "verified_at": now_ts,
    }


def run_scheduled_cold_archive_all_tenants() -> dict[str, Any]:
    """Celery Beat entrypoint: iterate active tenants under Redis lock and archive overdue closed batches."""
    settings = get_settings()
    if not settings.COLD_ARCHIVE_ENABLED:
        return {"skipped": True, "reason": "disabled"}

    with acquire_distributed_lock("cold_archive:scheduled_sweep", ttl_seconds=1800) as acquired:
        if not acquired:
            return {"skipped": True, "reason": "lock_held"}

        with SyncSessionLocal() as s:
            tenant_ids = list(s.scalars(select(Tenant.id).where(Tenant.status == "ACTIVE")).all())

        total_archived = 0
        total_skipped = 0
        total_failed = 0
        failed_tenants = 0
        for tid in tenant_ids:
            try:
                with tenant_sync_session(tid, trace_id="beat-cold-archive", verify_active=False) as s:
                    res = run_tenant_cold_archive_sync(
                        s,
                        tenant_id=tid,
                        retention_days=settings.COLD_ARCHIVE_RETENTION_DAYS,
                        dry_run=False,
                        prune_hot_files=settings.COLD_ARCHIVE_PRUNE_HOT_FILES,
                        limit=50,
                        triggered_by=None,
                        trace_id="beat-cold-archive",
                    )
                    total_archived += res["archived"]
                    total_skipped += res["skipped"]
                    total_failed += res["failed"]
            except Exception as exc:
                failed_tenants += 1
                logger.error(
                    "Scheduled cold archive failed for tenant %s: %s",
                    tid,
                    shared_redact_sensitive_text(str(exc)),
                )

        return {
            "tenants_scanned": len(tenant_ids),
            "archived": total_archived,
            "skipped": total_skipped,
            "failed": total_failed,
            "failed_tenants": failed_tenants,
        }
