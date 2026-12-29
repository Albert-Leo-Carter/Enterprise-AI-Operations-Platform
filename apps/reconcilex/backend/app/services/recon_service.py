"""Reconciliation rule management, idempotent job orchestration, checkpoint resume, and reporting."""

from __future__ import annotations

import asyncio
import csv
import io
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.audit import write_audit_log
from app.core.config import get_settings
from app.core.decimal_utils import ZERO_DECIMAL, format_money, parse_money, quantize_money
from app.core.exceptions import ConflictError, NotFoundError, ReconcileXError
from app.core.security import acquire_distributed_lock_lease
from app.core.tenant import apply_sync_rls_context
from app.core.uuid_utils import generate_uuid7
from app.db.bulk import bulk_insert_rows
from app.db.session import SyncSessionLocal
from app.services.task_heartbeat import TaskLeaseHeartbeat, TaskOwnershipLostError

_MATCH_COLUMNS: tuple[str, ...] = (
    "id",
    "tenant_id",
    "job_id",
    "match_relation",
    "match_stage",
    "match_status",
    "match_key_value",
    "left_amount",
    "right_amount",
    "diff_amount",
    "created_at",
)

_MATCH_ITEM_COLUMNS: tuple[str, ...] = (
    "id",
    "tenant_id",
    "job_id",
    "match_id",
    "transaction_id",
    "side",
    "allocated_amount",
)

_EXCEPTION_COLUMNS: tuple[str, ...] = (
    "id",
    "tenant_id",
    "job_id",
    "match_id",
    "exception_type",
    "severity",
    "primary_business_key",
    "related_tx_ids",
    "expected_amount",
    "actual_amount",
    "diff_amount",
    "diff_detail",
    "status",
    "assigned_to",
    "version",
    "created_at",
    "updated_at",
)
from app.engines.reconciler.engine import (
    CarryoverCandidate,
    DEFAULT_STATUS_MATRIX,
    ReconRuleConfig,
    ReconTxRecord,
    run_reconciliation,
    validate_match_key_config,
)
from app.models.carryover import CrossPeriodCarryover
from app.models.exception import ReconciliationException
from app.models.governance import AuditLog, TaskCheckpoint
from app.models.ingestion import DataSource, ImportBatch, StandardizedTransaction
from app.models.reconciliation import (
    ReconciliationJob,
    ReconciliationMatch,
    ReconciliationMatchItem,
    ReconciliationRule,
)
from app.models.tenant import Tenant
from app.schemas.reconciliation import (
    JobSummaryReport,
    MatchItemResponse,
    ReconciliationJobCreate,
    ReconciliationMatchResponse,
    ReconciliationRuleCreate,
    ReconciliationRuleUpdate,
)


async def create_rule(
    session: AsyncSession, *, tenant_id: UUID, payload: ReconciliationRuleCreate
) -> ReconciliationRule:
    if payload.recon_scope == "THREE_WAY" and not payload.third_source_id:
        raise ReconcileXError("VALIDATION_422", "THREE_WAY scope requires third_source_id", status_code=422)

    try:
        validated_key_cfg = validate_match_key_config(payload.match_key_config)
    except ValueError as exc:
        raise ReconcileXError("VALIDATION_422", str(exc), status_code=422) from exc

    if payload.status_compatibility_matrix:
        for k, vals in payload.status_compatibility_matrix.items():
            if not isinstance(k, str) or not isinstance(vals, list) or not all(isinstance(v, str) for v in vals):
                raise ReconcileXError(
                    "VALIDATION_422",
                    "status_compatibility_matrix must map status strings to lists of status strings",
                    status_code=422,
                )

    for sid in (payload.left_source_id, payload.right_source_id, payload.third_source_id):
        if sid is None:
            continue
        ds = await session.scalar(
            select(DataSource).where(DataSource.id == sid, DataSource.tenant_id == tenant_id)
        )
        if not ds:
            raise NotFoundError(f"DataSource {sid} not found in current tenant")

    rule = ReconciliationRule(
        tenant_id=tenant_id,
        name=payload.name.strip(),
        recon_scope=payload.recon_scope,
        left_source_id=payload.left_source_id,
        right_source_id=payload.right_source_id,
        third_source_id=payload.third_source_id,
        amount_field=payload.amount_field,
        amount_tolerance=payload.amount_tolerance,
        enable_1_to_n=payload.enable_1_to_n,
        enable_n_to_1=payload.enable_n_to_1,
        enable_subset_match=payload.enable_subset_match,
        cross_period_days=payload.cross_period_days,
        carryover_window_days=payload.carryover_window_days,
        match_key_config=validated_key_cfg,
        status_compatibility_matrix=payload.status_compatibility_matrix or DEFAULT_STATUS_MATRIX,
    )
    session.add(rule)
    await session.flush()

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="RECON_RULE_CREATED",
        resource_type="reconciliation_rule",
        resource_id=rule.id,
        after_state={"name": rule.name, "scope": rule.recon_scope},
    )
    await session.commit()
    return rule


async def list_rules(
    session: AsyncSession, *, tenant_id: UUID, include_inactive: bool = False
) -> list[ReconciliationRule]:
    stmt = select(ReconciliationRule).where(ReconciliationRule.tenant_id == tenant_id)
    if not include_inactive:
        stmt = stmt.where(ReconciliationRule.is_active.is_(True))
    rows = (await session.execute(stmt.order_by(ReconciliationRule.created_at.desc()))).scalars().all()
    return list(rows)


async def update_rule(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    rule_id: UUID,
    payload: ReconciliationRuleUpdate,
) -> ReconciliationRule:
    rule = await session.scalar(
        select(ReconciliationRule).where(
            ReconciliationRule.tenant_id == tenant_id,
            ReconciliationRule.id == rule_id,
        )
    )
    if not rule:
        raise NotFoundError("Reconciliation rule not found in current tenant")

    before = {
        "name": rule.name,
        "amount_tolerance": format_money(rule.amount_tolerance),
        "enable_1_to_n": rule.enable_1_to_n,
        "enable_n_to_1": rule.enable_n_to_1,
        "enable_subset_match": rule.enable_subset_match,
        "cross_period_days": rule.cross_period_days,
        "carryover_window_days": rule.carryover_window_days,
        "is_active": rule.is_active,
        "version": rule.version,
    }
    param_changed = False
    if payload.name is not None:
        rule.name = payload.name.strip()
    if payload.amount_tolerance is not None:
        if payload.amount_tolerance < ZERO_DECIMAL:
            raise ReconcileXError("VALIDATION_422", "amount_tolerance must be >= 0", status_code=422)
        rule.amount_tolerance = payload.amount_tolerance
        param_changed = True
    if payload.enable_1_to_n is not None:
        rule.enable_1_to_n = payload.enable_1_to_n
        param_changed = True
    if payload.enable_n_to_1 is not None:
        rule.enable_n_to_1 = payload.enable_n_to_1
        param_changed = True
    if payload.enable_subset_match is not None:
        rule.enable_subset_match = payload.enable_subset_match
        param_changed = True
    if payload.cross_period_days is not None:
        rule.cross_period_days = payload.cross_period_days
        param_changed = True
    if payload.carryover_window_days is not None:
        rule.carryover_window_days = payload.carryover_window_days
        param_changed = True
    if payload.is_active is not None:
        rule.is_active = payload.is_active

    if param_changed:
        rule.version = (rule.version or 1) + 1

    await session.flush()
    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="RECON_RULE_UPDATED",
        resource_type="reconciliation_rule",
        resource_id=rule.id,
        before_state=before,
        after_state={
            "name": rule.name,
            "amount_tolerance": format_money(rule.amount_tolerance),
            "enable_1_to_n": rule.enable_1_to_n,
            "enable_n_to_1": rule.enable_n_to_1,
            "enable_subset_match": rule.enable_subset_match,
            "cross_period_days": rule.cross_period_days,
            "carryover_window_days": rule.carryover_window_days,
            "is_active": rule.is_active,
            "version": rule.version,
        },
    )
    await session.commit()
    return rule


async def create_and_run_job(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    payload: ReconciliationJobCreate,
    idempotency_key: str,
) -> ReconciliationJob:
    serialized_batches = {
        k: [str(bid) for bid in v] for k, v in payload.input_batch_ids.items() if v
    }
    unknown_sides = set(serialized_batches.keys()) - {"left", "right", "third"}
    if unknown_sides:
        raise ReconcileXError(
            "VALIDATION_422",
            f"Unsupported batch groups in input_batch_ids: {sorted(unknown_sides)}",
            status_code=422,
        )

    existing = await session.scalar(
        select(ReconciliationJob).where(
            ReconciliationJob.tenant_id == tenant_id,
            ReconciliationJob.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        existing_batches = {k: [str(x) for x in v] for k, v in (existing.input_batch_ids or {}).items() if v}
        same_request = (
            existing.rule_id == payload.rule_id
            and existing.biz_date_start == payload.biz_date_start
            and existing.biz_date_end == payload.biz_date_end
            and existing_batches == serialized_batches
        )
        if not same_request:
            raise ConflictError(
                "Idempotency-Key conflict: request payload differs from original reconciliation job",
                code="IDEMPOTENCY_CONFLICT_409",
                detail={"existing_job_id": str(existing.id)},
            )
        return existing

    if payload.biz_date_end < payload.biz_date_start:
        raise ReconcileXError("VALIDATION_422", "biz_date_end must be >= biz_date_start", status_code=422)

    rule = await session.scalar(
        select(ReconciliationRule).where(
            ReconciliationRule.id == payload.rule_id,
            ReconciliationRule.tenant_id == tenant_id,
        )
    )
    if not rule:
        raise NotFoundError("Reconciliation rule not found")

    if not serialized_batches.get("left") or not serialized_batches.get("right"):
        raise ReconcileXError("VALIDATION_422", "Both 'left' and 'right' batch IDs are required", status_code=422)

    if rule.recon_scope == "THREE_WAY" and not serialized_batches.get("third"):
        raise ReconcileXError("VALIDATION_422", "THREE_WAY job requires 'third' batch IDs", status_code=422)

    all_batch_uuids = [UUID(bid) for group in serialized_batches.values() for bid in group]
    found_batches = (
        await session.execute(
            select(ImportBatch.id, ImportBatch.status, ImportBatch.data_source_id).where(
                ImportBatch.tenant_id == tenant_id,
                ImportBatch.id.in_(all_batch_uuids),
            )
        )
    ).all()
    found_map = {bid: (st, dsid) for bid, st, dsid in found_batches}
    expected_source_by_side = {
        "left": rule.left_source_id,
        "right": rule.right_source_id,
        "third": rule.third_source_id,
    }
    for side, bids in serialized_batches.items():
        expected_ds = expected_source_by_side.get(side)
        for bid_s in bids:
            bid = UUID(bid_s)
            if bid not in found_map:
                raise NotFoundError(f"Import batch {bid} not found")
            st, dsid = found_map[bid]
            if st != "COMPLETED":
                raise ConflictError(f"Import batch {bid} is not COMPLETED (status={st})")
            if expected_ds is not None and dsid != expected_ds:
                raise ReconcileXError(
                    "VALIDATION_422",
                    f"Import batch {bid} belongs to a different data source than rule '{side}' source",
                    status_code=422,
                )

    # RX03: Reject cross-currency or mixed-currency reconciliation jobs
    batch_currencies = (
        await session.execute(
            select(StandardizedTransaction.currency)
            .where(
                StandardizedTransaction.tenant_id == tenant_id,
                StandardizedTransaction.batch_id.in_(all_batch_uuids),
                StandardizedTransaction.duplicate_flag != "EXACT_DUP",
            )
            .distinct()
        )
    ).scalars().all()
    normalized_ccys = sorted({(c or "CNY").upper()[:3] for c in batch_currencies})
    if len(normalized_ccys) > 1:
        raise ReconcileXError(
            "VALIDATION_422",
            f"Cross-currency or mixed-currency reconciliation is not allowed: {normalized_ccys}",
            status_code=422,
        )

    job_id = generate_uuid7()
    rule_snapshot = {
        "rule_id": str(rule.id),
        "name": rule.name,
        "recon_scope": rule.recon_scope,
        "left_source_id": str(rule.left_source_id),
        "right_source_id": str(rule.right_source_id),
        "third_source_id": str(rule.third_source_id) if rule.third_source_id else None,
        "amount_field": rule.amount_field,
        "amount_tolerance": format_money(rule.amount_tolerance),
        "enable_1_to_n": rule.enable_1_to_n,
        "enable_n_to_1": rule.enable_n_to_1,
        "enable_subset_match": rule.enable_subset_match,
        "cross_period_days": rule.cross_period_days,
        "carryover_window_days": rule.carryover_window_days,
        "match_key_config": rule.match_key_config,
        "status_compatibility_matrix": rule.status_compatibility_matrix,
        "version": rule.version,
    }

    job = ReconciliationJob(
        id=job_id,
        tenant_id=tenant_id,
        rule_id=rule.id,
        rule_snapshot=rule_snapshot,
        input_batch_ids=serialized_batches,
        biz_date_start=payload.biz_date_start,
        biz_date_end=payload.biz_date_end,
        idempotency_key=idempotency_key,
        status="PENDING",
        current_stage="INIT",
        created_by=user_id,
    )
    session.add(job)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        existing_race = await session.scalar(
            select(ReconciliationJob).where(
                ReconciliationJob.tenant_id == tenant_id,
                ReconciliationJob.idempotency_key == idempotency_key,
            )
        )
        if existing_race is not None:
            existing_batches = {
                k: [str(x) for x in v] for k, v in (existing_race.input_batch_ids or {}).items() if v
            }
            same_request = (
                existing_race.rule_id == payload.rule_id
                and existing_race.biz_date_start == payload.biz_date_start
                and existing_race.biz_date_end == payload.biz_date_end
                and existing_batches == serialized_batches
            )
            if not same_request:
                raise ConflictError(
                    "Idempotency-Key conflict: request payload differs from original reconciliation job",
                    code="IDEMPOTENCY_CONFLICT_409",
                    detail={"existing_job_id": str(existing_race.id)},
                )
            return existing_race
        raise

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="RECON_JOB_CREATED",
        resource_type="reconciliation_job",
        resource_id=job.id,
        after_state={"rule_name": rule.name, "scope": rule.recon_scope},
    )
    await session.commit()

    settings = get_settings()
    if settings.CELERY_TASK_ALWAYS_EAGER:
        def _run_eager() -> None:
            with SyncSessionLocal() as sync_sess:
                run_reconciliation_job_sync(
                    sync_sess,
                    tenant_id=tenant_id,
                    job_id=job_id,
                    task_id=f"eager-{job_id}",
                )

        await asyncio.to_thread(_run_eager)
        await session.refresh(job)
    else:
        from app.tasks.recon_tasks import execute_reconciliation_job_task

        execute_reconciliation_job_task.delay(str(tenant_id), str(job_id))

    return job


def _load_tx_records(
    session: Session,
    *,
    tenant_id: UUID,
    batch_ids: list[UUID],
    amount_field: str,
    biz_date_start: date | None = None,
    biz_date_end: date | None = None,
) -> list[ReconTxRecord]:
    if not batch_ids:
        return []
    amt_col = (
        StandardizedTransaction.net_amount
        if amount_field == "net_amount"
        else StandardizedTransaction.gross_amount
    )
    stmt = (
        select(
            StandardizedTransaction.id,
            StandardizedTransaction.business_key,
            StandardizedTransaction.parent_business_key,
            StandardizedTransaction.external_ref_key,
            StandardizedTransaction.trans_type,
            amt_col,
            StandardizedTransaction.standard_status,
            StandardizedTransaction.biz_time,
            StandardizedTransaction.biz_date,
            StandardizedTransaction.counterparty_id,
            StandardizedTransaction.duplicate_flag,
            StandardizedTransaction.system_type,
            StandardizedTransaction.currency,
        )
        .where(
            StandardizedTransaction.tenant_id == tenant_id,
            StandardizedTransaction.batch_id.in_(batch_ids),
        )
        .execution_options(yield_per=50_000)
    )
    # RX04: Strictly filter main pool by job business date window
    if biz_date_start is not None:
        stmt = stmt.where(StandardizedTransaction.biz_date >= biz_date_start)
    if biz_date_end is not None:
        stmt = stmt.where(StandardizedTransaction.biz_date <= biz_date_end)
    quant_m = quantize_money
    records: list[ReconTxRecord] = []
    for (
        tx_id,
        bkey,
        pbkey,
        extkey,
        ttype,
        amt,
        st_status,
        btime,
        bdate,
        cp_id,
        dup_flag,
        sys_type,
        ccy,
    ) in session.execute(stmt):
        dec_amt = quant_m(amt) if isinstance(amt, Decimal) else quant_m(Decimal(str(amt)))
        records.append(
            ReconTxRecord(
                id=tx_id,
                business_key=bkey,
                parent_business_key=pbkey,
                external_ref_key=extkey,
                trans_type=ttype,
                amount=dec_amt,
                standard_status=st_status,
                biz_time=btime,
                biz_date=bdate,
                counterparty_id=cp_id,
                duplicate_flag=dup_flag,
                system_type=sys_type,
                currency=(ccy or "CNY").upper()[:3],
            )
        )
    return records


def _load_adjacent_records(
    session: Session,
    *,
    tenant_id: UUID,
    data_source_id: UUID,
    exclude_batch_ids: list[UUID],
    biz_date_start,
    biz_date_end,
    cross_period_days: int,
    amount_field: str,
) -> list[ReconTxRecord]:
    if cross_period_days <= 0:
        return []
    win_start = biz_date_start - timedelta(days=cross_period_days)
    win_end = biz_date_end + timedelta(days=cross_period_days)
    amt_col = (
        StandardizedTransaction.net_amount
        if amount_field == "net_amount"
        else StandardizedTransaction.gross_amount
    )
    stmt = (
        select(
            StandardizedTransaction.id,
            StandardizedTransaction.business_key,
            StandardizedTransaction.parent_business_key,
            StandardizedTransaction.external_ref_key,
            StandardizedTransaction.trans_type,
            amt_col,
            StandardizedTransaction.standard_status,
            StandardizedTransaction.biz_time,
            StandardizedTransaction.biz_date,
            StandardizedTransaction.counterparty_id,
            StandardizedTransaction.duplicate_flag,
            StandardizedTransaction.system_type,
            StandardizedTransaction.currency,
        )
        .join(ImportBatch, ImportBatch.id == StandardizedTransaction.batch_id)
        .where(
            StandardizedTransaction.tenant_id == tenant_id,
            StandardizedTransaction.data_source_id == data_source_id,
            ImportBatch.status == "COMPLETED",
            StandardizedTransaction.biz_date >= win_start,
            StandardizedTransaction.biz_date <= win_end,
            StandardizedTransaction.duplicate_flag == "NONE",
        )
        .execution_options(yield_per=50_000)
    )
    if exclude_batch_ids:
        stmt = stmt.where(~StandardizedTransaction.batch_id.in_(exclude_batch_ids))
    quant_m = quantize_money
    records: list[ReconTxRecord] = []
    for (
        tx_id,
        bkey,
        pbkey,
        extkey,
        ttype,
        amt,
        st_status,
        btime,
        bdate,
        cp_id,
        dup_flag,
        sys_type,
        ccy,
    ) in session.execute(stmt):
        dec_amt = quant_m(amt) if isinstance(amt, Decimal) else quant_m(Decimal(str(amt)))
        records.append(
            ReconTxRecord(
                id=tx_id,
                business_key=bkey,
                parent_business_key=pbkey,
                external_ref_key=extkey,
                trans_type=ttype,
                amount=dec_amt,
                standard_status=st_status,
                biz_time=btime,
                biz_date=bdate,
                counterparty_id=cp_id,
                duplicate_flag=dup_flag,
                system_type=sys_type,
                currency=(ccy or "CNY").upper()[:3],
            )
        )
    return records


def run_reconciliation_job_sync(
    session: Session,
    *,
    tenant_id: UUID,
    job_id: UUID,
    task_id: str,
    lease_ttl_seconds: int = 180,
    heartbeat_interval_seconds: float = 15.0,
) -> dict:
    """Execute deterministic DuckDB reconciliation with distributed lock, lease heartbeat & CAS transitions."""
    with acquire_distributed_lock_lease(f"recon:{tenant_id}:{job_id}", ttl_seconds=lease_ttl_seconds) as lease:
        if not lease:
            return {"job_id": str(job_id), "skipped": True, "reason": "lock_held"}
        return _execute_reconciliation_job_locked(
            session,
            tenant_id=tenant_id,
            job_id=job_id,
            task_id=task_id,
            lock_lease=lease,
            lease_ttl_seconds=lease_ttl_seconds,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
        )


def _execute_reconciliation_job_locked(
    session: Session,
    *,
    tenant_id: UUID,
    job_id: UUID,
    task_id: str,
    lock_lease=None,
    lease_ttl_seconds: int = 180,
    heartbeat_interval_seconds: float = 15.0,
) -> dict:
    apply_sync_rls_context(session, tenant_id)
    now = datetime.now(timezone.utc)
    recon_t0 = time.perf_counter()
    scope_for_metric = "UNKNOWN"

    cas = session.execute(
        update(ReconciliationJob)
        .where(
            ReconciliationJob.id == job_id,
            ReconciliationJob.tenant_id == tenant_id,
            ReconciliationJob.status.in_(("PENDING", "FAILED")),
        )
        .values(status="RUNNING", current_stage="STAGING", started_at=now)
    )
    if cas.rowcount == 0:
        session.rollback()
        return {"job_id": str(job_id), "skipped": True, "reason": "not_runnable_status"}

    cp_init_payload = (
        {
            "owner_token": lock_lease.token,
            "lock_key": lock_lease.lock_key,
            "fencing_token": lock_lease.fencing_token,
            "lease_ttl_seconds": lease_ttl_seconds,
            "heartbeat_count": 0,
        }
        if lock_lease is not None
        else {}
    )
    checkpoint = TaskCheckpoint(
        tenant_id=tenant_id,
        task_type="RECONCILE",
        business_id=job_id,
        celery_task_id=task_id,
        stage="STAGING",
        stage_status="RUNNING",
        progress_pct=10,
        last_heartbeat_at=now,
        checkpoint_payload=cp_init_payload,
    )
    session.add(checkpoint)
    session.commit()

    hb = (
        TaskLeaseHeartbeat(
            tenant_id=tenant_id,
            checkpoint_id=checkpoint.id,
            task_id=task_id,
            lock_lease=lock_lease,
            lease_ttl_seconds=lease_ttl_seconds,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
            initial_stage="STAGING",
            initial_progress_pct=10,
        )
        if lock_lease is not None
        else None
    )
    if hb is not None:
        hb.start_background(session=session)

    try:
        apply_sync_rls_context(session, tenant_id)
        job = session.scalar(
            select(ReconciliationJob).where(
                ReconciliationJob.id == job_id, ReconciliationJob.tenant_id == tenant_id
            )
        )
        tenant = session.scalar(select(Tenant).where(Tenant.id == tenant_id))
        if not job or not tenant:
            raise RuntimeError("Job or tenant missing")

        # Idempotent resume safety: revert any carryover settled by an earlier aborted run of this job
        settled_by_this_job = (
            session.execute(
                select(CrossPeriodCarryover).where(
                    CrossPeriodCarryover.tenant_id == tenant_id,
                    CrossPeriodCarryover.settled_job_id == job_id,
                    CrossPeriodCarryover.status == "SETTLED",
                )
            )
            .scalars()
            .all()
        )
        for co in settled_by_this_job:
            session.execute(
                update(CrossPeriodCarryover)
                .where(
                    CrossPeriodCarryover.id == co.id,
                    CrossPeriodCarryover.tenant_id == tenant_id,
                    CrossPeriodCarryover.version == co.version,
                )
                .values(
                    status="OPEN_CARRYOVER",
                    settled_job_id=None,
                    settled_match_id=None,
                    settled_tx_ids=[],
                    settled_amount=None,
                    settled_diff_amount=None,
                    settled_at=None,
                    version=co.version + 1,
                )
            )
            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor_type="SYSTEM",
                    actor_id="duckdb-reconciler",
                    action="CARRYOVER_SETTLEMENT_REVERTED",
                    resource_type="cross_period_carryover",
                    resource_id=co.id,
                    after_state={"reverted_from_job_id": str(job_id)},
                    trace_id=task_id,
                )
            )

        # Wipe any partial outputs from an earlier aborted attempt of this job
        session.execute(
            delete(ReconciliationException).where(
                ReconciliationException.tenant_id == tenant_id,
                ReconciliationException.job_id == job_id,
            )
        )
        session.execute(
            delete(ReconciliationMatchItem).where(
                ReconciliationMatchItem.tenant_id == tenant_id,
                ReconciliationMatchItem.job_id == job_id,
            )
        )
        session.execute(
            delete(ReconciliationMatch).where(
                ReconciliationMatch.tenant_id == tenant_id,
                ReconciliationMatch.job_id == job_id,
            )
        )

        snap = job.rule_snapshot
        scope_for_metric = str(snap.get("recon_scope", "UNKNOWN"))
        policy = tenant.approval_policy or {}
        rule_cfg = ReconRuleConfig(
            recon_scope=snap["recon_scope"],
            amount_tolerance=parse_money(snap.get("amount_tolerance", "0.0000")),
            enable_1_to_n=bool(snap.get("enable_1_to_n", True)),
            enable_n_to_1=bool(snap.get("enable_n_to_1", True)),
            enable_subset_match=bool(snap.get("enable_subset_match", False)),
            cross_period_days=int(snap.get("cross_period_days", 1)),
            match_key_config=snap.get("match_key_config") or {},
            status_compatibility_matrix=snap.get("status_compatibility_matrix") or DEFAULT_STATUS_MATRIX,
            low_risk_threshold=parse_money(policy.get("low_risk_threshold", "10000.0000")),
            high_risk_threshold=parse_money(policy.get("high_risk_threshold", "50000.0000")),
        )
        amount_field = snap.get("amount_field", "gross_amount")
        left_bids = [UUID(x) for x in job.input_batch_ids.get("left", [])]
        right_bids = [UUID(x) for x in job.input_batch_ids.get("right", [])]
        third_bids = [UUID(x) for x in job.input_batch_ids.get("third", [])]

        if hb is not None:
            hb.beat(stage="LOADING_TRANSACTIONS", progress_pct=25, session=session, force=True)

        left_recs = _load_tx_records(
            session,
            tenant_id=tenant_id,
            batch_ids=left_bids,
            amount_field=amount_field,
            biz_date_start=job.biz_date_start,
            biz_date_end=job.biz_date_end,
        )
        right_recs = _load_tx_records(
            session,
            tenant_id=tenant_id,
            batch_ids=right_bids,
            amount_field=amount_field,
            biz_date_start=job.biz_date_start,
            biz_date_end=job.biz_date_end,
        )
        third_recs = _load_tx_records(
            session,
            tenant_id=tenant_id,
            batch_ids=third_bids,
            amount_field=amount_field,
            biz_date_start=job.biz_date_start,
            biz_date_end=job.biz_date_end,
        )

        adj_left = _load_adjacent_records(
            session,
            tenant_id=tenant_id,
            data_source_id=UUID(snap["left_source_id"]),
            exclude_batch_ids=left_bids,
            biz_date_start=job.biz_date_start,
            biz_date_end=job.biz_date_end,
            cross_period_days=rule_cfg.cross_period_days,
            amount_field=amount_field,
        )
        adj_right = _load_adjacent_records(
            session,
            tenant_id=tenant_id,
            data_source_id=UUID(snap["right_source_id"]),
            exclude_batch_ids=right_bids,
            biz_date_start=job.biz_date_start,
            biz_date_end=job.biz_date_end,
            cross_period_days=rule_cfg.cross_period_days,
            amount_field=amount_field,
        )
        adj_third = (
            _load_adjacent_records(
                session,
                tenant_id=tenant_id,
                data_source_id=UUID(snap["third_source_id"]),
                exclude_batch_ids=third_bids,
                biz_date_start=job.biz_date_start,
                biz_date_end=job.biz_date_end,
                cross_period_days=rule_cfg.cross_period_days,
                amount_field=amount_field,
            )
            if rule_cfg.recon_scope == "THREE_WAY" and snap.get("third_source_id")
            else []
        )

        # Load open cross-period carryovers belonging to the same source pairs
        left_ds_id = UUID(snap["left_source_id"])
        right_ds_id = UUID(snap["right_source_id"])
        third_ds_id = UUID(snap["third_source_id"]) if snap.get("third_source_id") else None

        co_stmt = (
            select(CrossPeriodCarryover, StandardizedTransaction.standard_status)
            .join(
                StandardizedTransaction,
                StandardizedTransaction.id == CrossPeriodCarryover.origin_tx_id,
            )
            .where(
                CrossPeriodCarryover.tenant_id == tenant_id,
                CrossPeriodCarryover.status == "OPEN_CARRYOVER",
                CrossPeriodCarryover.origin_biz_date <= job.biz_date_end,
            )
        )
        co_rows = session.execute(co_stmt).all()
        open_carryovers: list[CarryoverCandidate] = []
        for co, anchor_st in co_rows:
            matches_lr = (
                co.pair_scope == "LEFT_RIGHT"
                and {co.anchor_data_source_id, co.waiting_data_source_id} == {left_ds_id, right_ds_id}
            )
            matches_lt = (
                rule_cfg.recon_scope == "THREE_WAY"
                and third_ds_id is not None
                and co.pair_scope == "LEFT_THIRD"
                and {co.anchor_data_source_id, co.waiting_data_source_id} == {left_ds_id, third_ds_id}
            )
            if matches_lr or matches_lt:
                open_carryovers.append(
                    CarryoverCandidate(
                        carryover_id=co.id,
                        version=co.version,
                        pair_scope=co.pair_scope,
                        anchor_side=co.anchor_side,
                        waiting_side=co.waiting_side,
                        origin_tx_id=co.origin_tx_id,
                        match_business_key=co.match_business_key,
                        match_parent_key=co.match_parent_key,
                        match_external_key=co.match_external_key,
                        expected_amount=quantize_money(Decimal(str(co.expected_amount))),
                        anchor_status=anchor_st,
                        origin_biz_date=co.origin_biz_date,
                        target_settle_date=co.target_settle_date,
                        currency=(co.currency or "CNY").upper()[:3],
                    )
                )

        if hb is not None:
            hb.beat(stage="MATCHING", progress_pct=50, session=session, force=True)

        # Deterministic DuckDB execution
        run_res = run_reconciliation(
            left_recs,
            right_recs,
            rule_cfg,
            third_records=third_recs if rule_cfg.recon_scope == "THREE_WAY" else None,
            adjacent_left=adj_left,
            adjacent_right=adj_right,
            adjacent_third=adj_third if rule_cfg.recon_scope == "THREE_WAY" else None,
            open_carryovers=open_carryovers,
        )
        # Release input pools promptly before bulk DB writes to cap Worker peak RSS
        del left_recs, right_recs, third_recs, adj_left, adj_right, adj_third, open_carryovers

        if hb is not None:
            hb.beat(stage="PERSISTING_RESULTS", progress_pct=75, session=session, force=True)
            # Enforce lease & checkpoint ownership BEFORE persisting outputs to block stale workers (RX2-01)
            cp = hb.verify_ownership_or_raise(session)
        else:
            cp = session.scalar(
                select(TaskCheckpoint).where(
                    TaskCheckpoint.id == checkpoint.id, TaskCheckpoint.tenant_id == tenant_id
                )
            )

        persist_ts = datetime.now(timezone.utc)
        if run_res.matches:
            # 1) Persist matches first to satisfy strict FK order for match_items, carryovers & exceptions
            bulk_insert_rows(
                session,
                ReconciliationMatch.__table__,
                _MATCH_COLUMNS,
                (
                    (
                        m.id,
                        tenant_id,
                        job_id,
                        m.match_relation,
                        m.match_stage,
                        m.match_status,
                        m.match_key_value,
                        m.left_amount,
                        m.right_amount,
                        m.diff_amount,
                        persist_ts,
                    )
                    for m in run_res.matches
                ),
            )

            # 2) Stream unique match_items without materializing 1M+ ORM instances
            def _iter_unique_match_items():
                seen_match_items: set[tuple[UUID, str]] = set()
                gen_id = generate_uuid7
                for m in run_res.matches:
                    m_id = m.id
                    for item in m.items:
                        key_pair = (item.transaction_id, item.side)
                        if key_pair in seen_match_items:
                            continue
                        seen_match_items.add(key_pair)
                        yield (
                            gen_id(),
                            tenant_id,
                            job_id,
                            m_id,
                            item.transaction_id,
                            item.side,
                            item.allocated_amount,
                        )

            bulk_insert_rows(
                session,
                ReconciliationMatchItem.__table__,
                _MATCH_ITEM_COLUMNS,
                _iter_unique_match_items(),
            )
            run_res.matches.clear()

        actual_co_settled_cnt = 0
        actual_co_settled_amt = ZERO_DECIMAL
        settled_ts = datetime.now(timezone.utc)
        for sd in run_res.carryover_settlements:
            cas_co = session.execute(
                update(CrossPeriodCarryover)
                .where(
                    CrossPeriodCarryover.id == sd.carryover_id,
                    CrossPeriodCarryover.tenant_id == tenant_id,
                    CrossPeriodCarryover.status == "OPEN_CARRYOVER",
                    CrossPeriodCarryover.version == sd.version,
                )
                .values(
                    status="SETTLED",
                    settled_job_id=job_id,
                    settled_match_id=sd.settled_match_id,
                    settled_tx_ids=sd.settled_tx_ids,
                    settled_amount=sd.settled_amount,
                    settled_diff_amount=sd.settled_diff_amount,
                    settled_at=settled_ts,
                    version=sd.version + 1,
                )
            )
            if cas_co.rowcount > 0:
                actual_co_settled_cnt += 1
                actual_co_settled_amt = quantize_money(actual_co_settled_amt + sd.settled_amount)
                session.add(
                    AuditLog(
                        tenant_id=tenant_id,
                        actor_type="SYSTEM",
                        actor_id="duckdb-reconciler",
                        action="CARRYOVER_AUTO_SETTLED",
                        resource_type="cross_period_carryover",
                        resource_id=sd.carryover_id,
                        after_state={
                            "settled_job_id": str(job_id),
                            "settled_match_id": str(sd.settled_match_id),
                            "settled_tx_ids": sd.settled_tx_ids,
                            "settled_amount": format_money(sd.settled_amount),
                            "settled_diff_amount": format_money(sd.settled_diff_amount),
                        },
                        trace_id=task_id,
                    )
                )

        exc_cnt = len(run_res.exceptions)
        if run_res.exceptions:
            bulk_insert_rows(
                session,
                ReconciliationException.__table__,
                _EXCEPTION_COLUMNS,
                (
                    (
                        e.id,
                        tenant_id,
                        job_id,
                        e.match_id,
                        e.exception_type,
                        e.severity,
                        e.primary_business_key,
                        e.related_tx_ids,
                        e.expected_amount,
                        e.actual_amount,
                        e.diff_amount,
                        e.diff_detail,
                        "OPEN",
                        None,
                        1,
                        persist_ts,
                        persist_ts,
                    )
                    for e in run_res.exceptions
                ),
                json_columns=frozenset({"related_tx_ids", "diff_detail"}),
            )
            run_res.exceptions.clear()
        finished_at = datetime.now(timezone.utc)
        if hb is not None:
            cp = hb.verify_ownership_or_raise(session)

        cas_complete = session.execute(
            update(ReconciliationJob)
            .where(
                ReconciliationJob.id == job_id,
                ReconciliationJob.tenant_id == tenant_id,
                ReconciliationJob.status == "RUNNING",
            )
            .values(
                status="COMPLETED",
                current_stage="FINALIZE",
                left_total_count=run_res.left_total_count,
                right_total_count=run_res.right_total_count,
                left_total_amount=run_res.left_total_amount,
                right_total_amount=run_res.right_total_amount,
                matched_count=run_res.matched_count,
                matched_amount=run_res.matched_amount,
                exception_count=exc_cnt,
                unresolved_exception_count=exc_cnt,
                net_diff_amount=run_res.net_diff_amount,
                carryover_settled_count=actual_co_settled_cnt,
                carryover_settled_amount=actual_co_settled_amt,
                finished_at=finished_at,
            )
        )
        if cas_complete.rowcount == 0:
            raise TaskOwnershipLostError(f"ReconciliationJob {job_id} is no longer RUNNING")

        if cp is not None:
            cp.stage = "FINALIZE"
            cp.stage_status = "COMPLETED"
            cp.progress_pct = 100
            cp.last_heartbeat_at = finished_at
            cp.checkpoint_payload = (
                hb.build_payload({"stage_stats": run_res.stage_stats})
                if hb is not None
                else run_res.stage_stats
            )

        session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_type="SYSTEM",
                actor_id="duckdb-reconciler",
                action="RECON_JOB_COMPLETED",
                resource_type="reconciliation_job",
                resource_id=job_id,
                after_state={
                    "matched_count": run_res.matched_count,
                    "exception_count": exc_cnt,
                    "net_diff_amount": format_money(run_res.net_diff_amount),
                    "carryover_settled_count": actual_co_settled_cnt,
                    "carryover_settled_amount": format_money(actual_co_settled_amt),
                    "stage_stats": run_res.stage_stats,
                },
                trace_id=task_id,
            )
        )
        session.commit()
        try:
            from app.core.metrics import record_recon_job

            record_recon_job(scope_for_metric, "COMPLETED", time.perf_counter() - recon_t0)
        except Exception:
            pass
        return {
            "job_id": str(job_id),
            "status": "COMPLETED",
            "matched_count": run_res.matched_count,
            "exception_count": exc_cnt,
        }
    except TaskOwnershipLostError:
        session.rollback()
        return {"job_id": str(job_id), "skipped": True, "reason": "ownership_lost"}
    except Exception as exc:
        try:
            from app.core.metrics import record_recon_job

            record_recon_job(scope_for_metric, "FAILED", time.perf_counter() - recon_t0)
        except Exception:
            pass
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
                update(ReconciliationJob)
                .where(
                    ReconciliationJob.id == job_id,
                    ReconciliationJob.tenant_id == tenant_id,
                    ReconciliationJob.status == "RUNNING",
                )
                .values(status="FAILED")
            )
            cp.stage_status = "FAILED"
            cp.error_message = str(exc)
            session.commit()
        raise
    finally:
        if hb is not None:
            hb.stop_background()


async def resume_job(
    session: AsyncSession, *, tenant_id: UUID, job_id: UUID
) -> ReconciliationJob:
    job = await get_job(session, tenant_id=tenant_id, job_id=job_id)
    if job.status not in ("FAILED", "PENDING"):
        raise ConflictError(f"Only FAILED or PENDING jobs can be resumed (status={job.status})")

    settings = get_settings()
    if settings.CELERY_TASK_ALWAYS_EAGER:
        def _run_eager() -> None:
            with SyncSessionLocal() as sync_sess:
                run_reconciliation_job_sync(
                    sync_sess,
                    tenant_id=tenant_id,
                    job_id=job_id,
                    task_id=f"resume-{job_id}",
                )

        await asyncio.to_thread(_run_eager)
        await session.refresh(job)
    else:
        from app.tasks.recon_tasks import execute_reconciliation_job_task

        execute_reconciliation_job_task.delay(str(tenant_id), str(job_id))
    return job


async def list_jobs(
    session: AsyncSession, *, tenant_id: UUID, limit: int | None = None
) -> list[ReconciliationJob]:
    stmt = (
        select(ReconciliationJob)
        .where(ReconciliationJob.tenant_id == tenant_id)
        .order_by(ReconciliationJob.created_at.desc())
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return list(rows)


async def get_job(session: AsyncSession, *, tenant_id: UUID, job_id: UUID) -> ReconciliationJob:
    job = await session.scalar(
        select(ReconciliationJob).where(
            ReconciliationJob.id == job_id, ReconciliationJob.tenant_id == tenant_id
        )
    )
    if not job:
        raise NotFoundError("Reconciliation job not found")
    return job


async def list_job_matches(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    job_id: UUID,
    match_relation: str | None = None,
    match_status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[ReconciliationMatchResponse], int]:
    stmt = select(ReconciliationMatch).where(
        ReconciliationMatch.tenant_id == tenant_id,
        ReconciliationMatch.job_id == job_id,
    )
    if match_relation:
        stmt = stmt.where(ReconciliationMatch.match_relation == match_relation)
    if match_status:
        stmt = stmt.where(ReconciliationMatch.match_status == match_status)

    total = int((await session.scalar(select(func.count()).select_from(stmt.subquery()))) or 0)
    matches = (
        await session.execute(
            stmt.order_by(ReconciliationMatch.created_at.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    if not matches:
        return [], total

    m_ids = [m.id for m in matches]
    items_rows = (
        await session.execute(
            select(ReconciliationMatchItem).where(
                ReconciliationMatchItem.tenant_id == tenant_id,
                ReconciliationMatchItem.match_id.in_(m_ids),
            )
        )
    ).scalars().all()
    items_by_match: dict[UUID, list[MatchItemResponse]] = {}
    for it in items_rows:
        items_by_match.setdefault(it.match_id, []).append(MatchItemResponse.model_validate(it))

    return [
        ReconciliationMatchResponse(
            id=m.id,
            job_id=m.job_id,
            match_relation=m.match_relation,
            match_stage=m.match_stage,
            match_status=m.match_status,
            match_key_value=m.match_key_value,
            left_amount=m.left_amount,
            right_amount=m.right_amount,
            diff_amount=m.diff_amount,
            items=items_by_match.get(m.id, []),
        )
        for m in matches
    ], total


async def build_job_report(
    session: AsyncSession, *, tenant_id: UUID, job_id: UUID
) -> JobSummaryReport:
    job = await get_job(session, tenant_id=tenant_id, job_id=job_id)
    excs = (
        await session.execute(
            select(ReconciliationException.exception_type).where(
                ReconciliationException.tenant_id == tenant_id,
                ReconciliationException.job_id == job_id,
            )
        )
    ).scalars().all()
    rels = (
        await session.execute(
            select(ReconciliationMatch.match_relation).where(
                ReconciliationMatch.tenant_id == tenant_id,
                ReconciliationMatch.job_id == job_id,
            )
        )
    ).scalars().all()

    denom = job.left_total_amount if job.left_total_amount > ZERO_DECIMAL else ZERO_DECIMAL
    if denom > ZERO_DECIMAL:
        pct = (job.matched_amount / denom * Decimal("100")).quantize(Decimal("0.01"))
        match_rate_pct = f"{pct:.2f}%"
    else:
        match_rate_pct = "0.00%"

    return JobSummaryReport(
        job_id=job.id,
        rule_name=job.rule_snapshot.get("name", ""),
        recon_scope=job.rule_snapshot.get("recon_scope", ""),
        status=job.status,
        biz_date_start=job.biz_date_start,
        biz_date_end=job.biz_date_end,
        left_total_count=job.left_total_count,
        right_total_count=job.right_total_count,
        left_total_amount=job.left_total_amount,
        right_total_amount=job.right_total_amount,
        matched_count=job.matched_count,
        matched_amount=job.matched_amount,
        match_rate_pct=match_rate_pct,
        exception_count=job.exception_count,
        unresolved_exception_count=job.unresolved_exception_count,
        net_diff_amount=job.net_diff_amount,
        carryover_settled_count=job.carryover_settled_count,
        carryover_settled_amount=job.carryover_settled_amount,
        exception_breakdown=dict(Counter(excs)),
        relation_breakdown=dict(Counter(rels)),
    )


_NUMERIC_CELL_RE = re.compile(r"^-?\d+(\.\d+)?$")


def _csv_safe_cell(value: str, *, allow_signed_number: bool = False) -> str:
    """Neutralize CSV/Excel formula injection (OWASP CSV Injection defense)."""
    s = "" if value is None else str(value)
    if allow_signed_number and _NUMERIC_CELL_RE.fullmatch(s):
        return s
    stripped = s.lstrip(" ")
    if s and (s[0] in ("=", "+", "-", "@", "\t", "\r") or (stripped and stripped[0] in ("=", "@"))):
        return f"'{s}"
    return s


async def export_job_exceptions_csv(
    session: AsyncSession, *, tenant_id: UUID, job_id: UUID
) -> str:
    await get_job(session, tenant_id=tenant_id, job_id=job_id)
    excs = (
        await session.execute(
            select(ReconciliationException)
            .where(
                ReconciliationException.tenant_id == tenant_id,
                ReconciliationException.job_id == job_id,
            )
            .order_by(ReconciliationException.created_at.asc())
        )
    ).scalars().all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "exception_id",
            "exception_type",
            "severity",
            "status",
            "primary_business_key",
            "expected_amount",
            "actual_amount",
            "diff_amount",
        ]
    )
    for e in excs:
        writer.writerow(
            [
                _csv_safe_cell(str(e.id)),
                _csv_safe_cell(e.exception_type),
                _csv_safe_cell(e.severity),
                _csv_safe_cell(e.status),
                _csv_safe_cell(e.primary_business_key),
                _csv_safe_cell(format_money(e.expected_amount), allow_signed_number=True),
                _csv_safe_cell(format_money(e.actual_amount), allow_signed_number=True),
                _csv_safe_cell(format_money(e.diff_amount), allow_signed_number=True),
            ]
        )
    return buf.getvalue()
