"""Single canonical standardization runner shared by Celery workers and eager/test execution.

Guarantees:
- No duplicated standardization persistence logic between API and Celery.
- PostgreSQL transaction-local advisory lock per (tenant_id, data_source_id) prevents cross-batch dedup races.
- CAS status transitions (UPLOADED -> PARSING -> COMPLETED) prevent stale workers from overwriting SUPERSEDED batches.
- Failure state (FAILED) is committed in a clean transaction so errors are never silently dropped on rollback.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.decimal_utils import format_money
from app.core.security import acquire_distributed_lock_lease
from app.core.tenant import apply_sync_rls_context
from app.core.uuid_utils import generate_uuid7
from app.db.bulk import bulk_insert_rows
from app.engines.standardizer.pipeline import standardize_file
from app.models.governance import AuditLog, TaskCheckpoint
from app.models.ingestion import DataSource, ImportBatch, ImportRowError, StandardizedTransaction
from app.services.task_heartbeat import TaskLeaseHeartbeat, TaskOwnershipLostError

_STD_TX_COLUMNS: tuple[str, ...] = (
    "id",
    "tenant_id",
    "batch_id",
    "data_source_id",
    "system_type",
    "business_key",
    "parent_business_key",
    "external_ref_key",
    "trans_type",
    "currency",
    "gross_amount",
    "fee_amount",
    "net_amount",
    "standard_status",
    "raw_status",
    "biz_time",
    "biz_date",
    "counterparty_id",
    "dedup_hash",
    "duplicate_flag",
    "raw_row_number",
    "raw_payload",
    "created_at",
)

_ROW_ERR_COLUMNS: tuple[str, ...] = (
    "id",
    "tenant_id",
    "batch_id",
    "row_number",
    "error_message",
    "raw_payload",
    "created_at",
)


def _acquire_source_advisory_lock(session: Session, tenant_id: UUID, data_source_id: UUID) -> None:
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        lock_key = f"rx_ingest:{tenant_id}:{data_source_id}"
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": lock_key},
        )


def run_batch_standardization_sync(
    session: Session,
    *,
    tenant_id: UUID,
    batch_id: UUID,
    task_id: str,
    actor_id: str = "standardizer",
    lease_ttl_seconds: int = 180,
    heartbeat_interval_seconds: float = 15.0,
) -> dict:
    lock_key = f"import:{tenant_id}:{batch_id}"
    with acquire_distributed_lock_lease(lock_key, ttl_seconds=lease_ttl_seconds) as lease:
        if not lease:
            return {"batch_id": str(batch_id), "skipped": True, "reason": "lock_held"}
        return _run_batch_standardization_locked(
            session,
            tenant_id=tenant_id,
            batch_id=batch_id,
            task_id=task_id,
            actor_id=actor_id,
            lock_lease=lease,
            lease_ttl_seconds=lease_ttl_seconds,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
        )


def _run_batch_standardization_locked(
    session: Session,
    *,
    tenant_id: UUID,
    batch_id: UUID,
    task_id: str,
    actor_id: str,
    lock_lease,
    lease_ttl_seconds: int,
    heartbeat_interval_seconds: float,
) -> dict:
    apply_sync_rls_context(session, tenant_id)
    batch = session.scalar(
        select(ImportBatch).where(ImportBatch.id == batch_id, ImportBatch.tenant_id == tenant_id)
    )
    if not batch:
        return {"batch_id": str(batch_id), "skipped": True, "reason": "not_found"}

    data_source_id = batch.data_source_id
    ds = session.scalar(
        select(DataSource).where(DataSource.id == data_source_id, DataSource.tenant_id == tenant_id)
    )
    if not ds:
        session.execute(
            update(ImportBatch)
            .where(
                ImportBatch.id == batch_id,
                ImportBatch.tenant_id == tenant_id,
                ImportBatch.status.in_(("UPLOADED", "PARSING")),
            )
            .values(status="FAILED", error_summary={"fatal_error": "DataSource not found"})
        )
        session.commit()
        return {"batch_id": str(batch_id), "status": "FAILED"}

    # CAS transition: UPLOADED -> PARSING
    cas_start = session.execute(
        update(ImportBatch)
        .where(
            ImportBatch.id == batch_id,
            ImportBatch.tenant_id == tenant_id,
            ImportBatch.status == "UPLOADED",
        )
        .values(status="PARSING")
    )
    if cas_start.rowcount == 0:
        session.rollback()
        return {"batch_id": str(batch_id), "skipped": True, "reason": "invalid_initial_status"}

    start_ts = datetime.now(timezone.utc)
    checkpoint = TaskCheckpoint(
        tenant_id=tenant_id,
        task_type="IMPORT",
        business_id=batch_id,
        celery_task_id=task_id,
        stage="STANDARDIZING",
        stage_status="RUNNING",
        progress_pct=15,
        last_heartbeat_at=start_ts,
        checkpoint_payload={
            "owner_token": lock_lease.token,
            "lock_key": lock_lease.lock_key,
            "fencing_token": lock_lease.fencing_token,
            "lease_ttl_seconds": lease_ttl_seconds,
            "heartbeat_count": 0,
        },
    )
    session.add(checkpoint)
    session.commit()

    hb = TaskLeaseHeartbeat(
        tenant_id=tenant_id,
        checkpoint_id=checkpoint.id,
        task_id=task_id,
        lock_lease=lock_lease,
        lease_ttl_seconds=lease_ttl_seconds,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
        initial_stage="STANDARDIZING",
        initial_progress_pct=15,
    )
    hb.start_background(session=session)

    settings = get_settings()
    try:
        apply_sync_rls_context(session, tenant_id)
        _acquire_source_advisory_lock(session, tenant_id, data_source_id)

        batch = session.scalar(
            select(ImportBatch).where(ImportBatch.id == batch_id, ImportBatch.tenant_id == tenant_id)
        )
        if not batch or batch.status != "PARSING":
            session.rollback()
            return {"batch_id": str(batch_id), "skipped": True, "reason": "superseded_before_parse"}

        hb.beat(stage="LOADING_HISTORY", progress_pct=25, session=session, force=True)

        hist_stmt = (
            select(
                StandardizedTransaction.dedup_hash,
                StandardizedTransaction.business_key,
                StandardizedTransaction.trans_type,
                StandardizedTransaction.currency,
            )
            .join(ImportBatch, ImportBatch.id == StandardizedTransaction.batch_id)
            .where(
                StandardizedTransaction.tenant_id == tenant_id,
                StandardizedTransaction.data_source_id == data_source_id,
                ImportBatch.status == "COMPLETED",
                ImportBatch.id != batch_id,
            )
            .execution_options(yield_per=50_000)
        )

        existing_hashes: set[str] = set()
        existing_active_keys: set[tuple[str, str, str]] = set()
        hist_seen = 0
        for dh, bk, tt, ccy in session.execute(hist_stmt):
            existing_hashes.add(dh)
            existing_active_keys.add((bk, tt, (ccy or "CNY").upper()[:3]))
            hist_seen += 1
            if hist_seen % 25_000 == 0:
                hb.beat(stage="LOADING_HISTORY", progress_pct=30, session=session)

        snap = batch.mapping_snapshot
        file_bytes = Path(batch.file_storage_path).read_bytes()
        parquet_path = Path(batch.file_storage_path).parent / "standardized.parquet"

        def _on_std_progress(done: int, total: int) -> None:
            pct = 35 + int(min(done / max(total, 1), 1.0) * 40)
            hb.beat(
                stage="STANDARDIZING",
                progress_pct=pct,
                extra_payload={"processed_rows": done, "total_rows": total},
                session=session,
            )

        hb.beat(stage="STANDARDIZING", progress_pct=35, session=session, force=True)
        std_res = standardize_file(
            file_bytes,
            data_source_id=data_source_id,
            system_type=ds.system_type,
            source_timezone=ds.timezone,
            default_currency=ds.default_currency,
            file_format=snap["file_format"],
            header_row_index=snap["header_row_index"],
            column_mappings=snap["column_mappings"],
            status_mappings=snap.get("status_mappings", {}),
            sign_rules=snap.get("sign_rules", {}),
            existing_dedup_hashes=existing_hashes,
            existing_active_keys=existing_active_keys,
            max_import_rows=settings.MAX_IMPORT_ROWS,
            parquet_output_path=parquet_path,
            on_progress=_on_std_progress,
        )
        # Release input byte buffer and dedup sets before bulk DB persistence
        del file_bytes, existing_hashes, existing_active_keys

        hb.beat(stage="PERSISTING", progress_pct=80, session=session, force=True)

        error_summary = (
            {
                "sample_errors": [
                    {"row_number": e.row_number, "error": e.error} for e in std_res.errors[:50]
                ],
                "conflict_rows": std_res.conflict_rows,
                "conflicting_keys": std_res.conflicting_keys[:50],
            }
            if (std_res.errors or std_res.conflict_rows)
            else None
        )

        # Verify ownership & fencing BEFORE committing any bulk writes or terminal COMPLETED status
        cp = hb.verify_ownership_or_raise(session)

        # CAS transition: PARSING -> COMPLETED (prevents stale worker from overwriting SUPERSEDED)
        cas_done = session.execute(
            update(ImportBatch)
            .where(
                ImportBatch.id == batch_id,
                ImportBatch.tenant_id == tenant_id,
                ImportBatch.status == "PARSING",
            )
            .values(
                total_rows=std_res.total_rows,
                valid_rows=std_res.valid_rows,
                duplicate_rows=std_res.duplicate_rows,
                error_rows=std_res.error_rows,
                total_amount=std_res.total_amount,
                parquet_path=std_res.parquet_path,
                error_summary=error_summary,
                status="COMPLETED",
            )
        )
        if cas_done.rowcount == 0:
            session.rollback()
            return {"batch_id": str(batch_id), "skipped": True, "reason": "superseded_during_parsing"}

        now_ts = datetime.now(timezone.utc)
        sys_type = ds.system_type
        if std_res.rows:
            bulk_insert_rows(
                session,
                StandardizedTransaction.__table__,
                _STD_TX_COLUMNS,
                (
                    (
                        r.id,
                        tenant_id,
                        batch_id,
                        data_source_id,
                        sys_type,
                        r.business_key,
                        r.parent_business_key,
                        r.external_ref_key,
                        r.trans_type,
                        r.currency,
                        r.gross_amount,
                        r.fee_amount,
                        r.net_amount,
                        r.standard_status,
                        r.raw_status,
                        r.biz_time,
                        r.biz_date,
                        r.counterparty_id,
                        r.dedup_hash,
                        r.duplicate_flag,
                        r.raw_row_number,
                        r.raw_payload,
                        now_ts,
                    )
                    for r in std_res.rows
                ),
                json_columns=frozenset({"raw_payload"}),
            )
            std_res.rows.clear()
        if std_res.errors:
            bulk_insert_rows(
                session,
                ImportRowError.__table__,
                _ROW_ERR_COLUMNS,
                (
                    (
                        generate_uuid7(),
                        tenant_id,
                        batch_id,
                        e.row_number,
                        e.error,
                        e.raw_payload,
                        now_ts,
                    )
                    for e in std_res.errors
                ),
                json_columns=frozenset({"raw_payload"}),
            )
            std_res.errors.clear()

        cp.stage = "COMPLETED"
        cp.stage_status = "COMPLETED"
        cp.progress_pct = 100
        cp.last_heartbeat_at = now_ts
        cp.checkpoint_payload = hb.build_payload(
            {
                "parquet_path": std_res.parquet_path,
                "valid_rows": std_res.valid_rows,
                "total_amount": format_money(std_res.total_amount),
            }
        )

        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_type="SYSTEM",
                actor_id=actor_id,
                action="IMPORT_BATCH_COMPLETED",
                resource_type="import_batch",
                resource_id=batch_id,
                after_state={
                    "total_rows": std_res.total_rows,
                    "valid_rows": std_res.valid_rows,
                    "duplicate_rows": std_res.duplicate_rows,
                    "conflict_rows": std_res.conflict_rows,
                    "error_rows": std_res.error_rows,
                    "total_amount": format_money(std_res.total_amount),
                },
                trace_id=task_id,
            )
        )
        session.commit()
        try:
            from app.core.metrics import record_ingest_rows

            record_ingest_rows(
                sys_type,
                valid=std_res.valid_rows,
                duplicate=std_res.duplicate_rows,
                error=std_res.error_rows,
            )
        except Exception:
            pass
        return {
            "batch_id": str(batch_id),
            "status": "COMPLETED",
            "valid_rows": std_res.valid_rows,
        }
    except TaskOwnershipLostError:
        session.rollback()
        return {"batch_id": str(batch_id), "skipped": True, "reason": "ownership_lost"}
    except Exception as exc:
        session.rollback()
        apply_sync_rls_context(session, tenant_id)
        cp = session.scalar(
            select(TaskCheckpoint).where(
                TaskCheckpoint.id == checkpoint.id,
                TaskCheckpoint.tenant_id == tenant_id,
                TaskCheckpoint.celery_task_id == task_id,
                TaskCheckpoint.stage_status == "RUNNING",
            )
        )
        if cp is not None:
            session.execute(
                update(ImportBatch)
                .where(
                    ImportBatch.id == batch_id,
                    ImportBatch.tenant_id == tenant_id,
                    ImportBatch.status == "PARSING",
                )
                .values(status="FAILED", error_summary={"fatal_error": str(exc)})
            )
            cp.stage_status = "FAILED"
            cp.error_message = str(exc)
            session.commit()
        raise
    finally:
        hb.stop_background()
