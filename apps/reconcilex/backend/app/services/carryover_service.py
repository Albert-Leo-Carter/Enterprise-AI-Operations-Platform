"""Cross-period rollover ledger service: open, query, expire watchdog, and reopen."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.audit import write_audit_log
from app.core.decimal_utils import ZERO_DECIMAL, format_money, quantize_money
from app.core.exceptions import ConflictError, NotFoundError
from app.core.tenant import apply_for_update_if_supported, apply_sync_rls_context
from app.models.batch_ops import BatchResolution
from app.models.carryover import CrossPeriodCarryover
from app.models.exception import ExceptionResolution, ReconciliationException
from app.models.governance import AuditLog
from app.models.ingestion import StandardizedTransaction
from app.models.reconciliation import ReconciliationJob, ReconciliationRule
from app.schemas.carryover import CarryoverSummaryResponse


_ELIGIBLE_CARRYOVER_TYPES = frozenset(
    {"MISSING_RIGHT", "MISSING_LEFT", "CROSS_PERIOD", "THREE_WAY_MISMATCH"}
)


def _resolve_carryover_sides_and_tx_id(
    exc: ReconciliationException,
    rule_snapshot: dict[str, Any],
) -> tuple[str, str, str, UUID, UUID, UUID] | None:
    """Determine (pair_scope, anchor_side, waiting_side, anchor_ds_id, waiting_ds_id, origin_tx_id).

    Returns None when exception is already paired on both sides or ineligible for rollover.
    """
    if exc.exception_type not in _ELIGIBLE_CARRYOVER_TYPES:
        return None

    rel = exc.related_tx_ids or {}
    diff_detail = exc.diff_detail or {}
    left_ids = [x for x in rel.get("left", []) if x]
    right_ids = [x for x in rel.get("right", []) if x]
    third_ids = [x for x in rel.get("third", []) if x]

    left_ds = UUID(str(rule_snapshot["left_source_id"]))
    right_ds = UUID(str(rule_snapshot["right_source_id"]))
    third_ds_raw = rule_snapshot.get("third_source_id")
    third_ds = UUID(str(third_ds_raw)) if third_ds_raw else None

    scope_tag = str(diff_detail.get("scope", "")).upper()

    if exc.exception_type == "MISSING_RIGHT":
        if not left_ids:
            return None
        if scope_tag == "ORDER_ERP" and third_ds is not None:
            return ("LEFT_THIRD", "LEFT", "THIRD", left_ds, third_ds, UUID(left_ids[0]))
        return ("LEFT_RIGHT", "LEFT", "RIGHT", left_ds, right_ds, UUID(left_ids[0]))

    if exc.exception_type == "MISSING_LEFT":
        if third_ids and not right_ids and third_ds is not None:
            return ("LEFT_THIRD", "THIRD", "LEFT", third_ds, left_ds, UUID(third_ids[0]))
        if right_ids:
            return ("LEFT_RIGHT", "RIGHT", "LEFT", right_ds, left_ds, UUID(right_ids[0]))
        return None

    if exc.exception_type == "THREE_WAY_MISMATCH":
        if diff_detail.get("risk_pattern") == "PAID_BUT_ERP_FULFILLMENT_MISSING" and left_ids and third_ds is not None:
            return ("LEFT_THIRD", "LEFT", "THIRD", left_ds, third_ds, UUID(left_ids[0]))
        return None

    # CROSS_PERIOD already matched with an adjacent tx if both sides are non-empty; only roll over single-sided
    if left_ids and not right_ids and not third_ids:
        return ("LEFT_RIGHT", "LEFT", "RIGHT", left_ds, right_ds, UUID(left_ids[0]))
    if right_ids and not left_ids:
        return ("LEFT_RIGHT", "RIGHT", "LEFT", right_ds, left_ds, UUID(right_ids[0]))
    return None


def _build_carryover_model(
    *,
    tenant_id: UUID,
    exc: ReconciliationException,
    job: ReconciliationJob,
    tx: StandardizedTransaction,
    pair_scope: str,
    anchor_side: str,
    waiting_side: str,
    anchor_ds_id: UUID,
    waiting_ds_id: UUID,
    resolution_id: UUID | None = None,
    batch_resolution_id: UUID | None = None,
) -> CrossPeriodCarryover:
    snap = job.rule_snapshot or {}
    amount_field = str(snap.get("amount_field", "gross_amount"))
    raw_amt = tx.net_amount if amount_field == "net_amount" else tx.gross_amount
    expected_amt = quantize_money(Decimal(str(raw_amt)))
    window_days = int(snap.get("carryover_window_days", 31) or 31)
    target_date = tx.biz_date + timedelta(days=max(window_days, 1))

    return CrossPeriodCarryover(
        tenant_id=tenant_id,
        origin_job_id=job.id,
        origin_exception_id=exc.id,
        origin_resolution_id=resolution_id,
        origin_batch_resolution_id=batch_resolution_id,
        rule_id=job.rule_id,
        recon_scope=str(snap.get("recon_scope", "ORDER_PAYMENT")),
        pair_scope=pair_scope,
        anchor_side=anchor_side,
        waiting_side=waiting_side,
        anchor_data_source_id=anchor_ds_id,
        waiting_data_source_id=waiting_ds_id,
        origin_tx_id=tx.id,
        match_business_key=tx.business_key,
        match_parent_key=tx.parent_business_key,
        match_external_key=tx.external_ref_key,
        currency=tx.currency,
        expected_amount=expected_amt,
        origin_biz_date=tx.biz_date,
        target_settle_date=target_date,
        status="OPEN_CARRYOVER",
    )


async def open_carryover_for_verified_exception_async(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    exc: ReconciliationException,
    job: ReconciliationJob,
    resolution_id: UUID | None = None,
    batch_resolution_id: UUID | None = None,
) -> CrossPeriodCarryover | None:
    resolved = _resolve_carryover_sides_and_tx_id(exc, job.rule_snapshot or {})
    if resolved is None:
        return None
    pair_scope, anchor_side, waiting_side, anchor_ds_id, waiting_ds_id, origin_tx_id = resolved

    existing = await session.scalar(
        apply_for_update_if_supported(
            select(CrossPeriodCarryover).where(
                CrossPeriodCarryover.tenant_id == tenant_id,
                CrossPeriodCarryover.origin_tx_id == origin_tx_id,
                CrossPeriodCarryover.pair_scope == pair_scope,
                CrossPeriodCarryover.status == "OPEN_CARRYOVER",
            ),
            session,
        )
    )
    if existing is not None:
        return existing

    tx = await session.scalar(
        select(StandardizedTransaction).where(
            StandardizedTransaction.tenant_id == tenant_id,
            StandardizedTransaction.id == origin_tx_id,
        )
    )
    if tx is None:
        return None

    co = _build_carryover_model(
        tenant_id=tenant_id,
        exc=exc,
        job=job,
        tx=tx,
        pair_scope=pair_scope,
        anchor_side=anchor_side,
        waiting_side=waiting_side,
        anchor_ds_id=anchor_ds_id,
        waiting_ds_id=waiting_ds_id,
        resolution_id=resolution_id,
        batch_resolution_id=batch_resolution_id,
    )
    session.add(co)
    await session.flush()
    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="CARRYOVER_OPENED",
        resource_type="cross_period_carryover",
        resource_id=co.id,
        after_state={
            "origin_exception_id": str(exc.id),
            "pair_scope": pair_scope,
            "waiting_side": waiting_side,
            "match_business_key": co.match_business_key,
            "expected_amount": format_money(co.expected_amount),
            "target_settle_date": co.target_settle_date.isoformat(),
        },
    )
    return co


def open_carryover_for_verified_exception_sync(
    session: Session,
    *,
    tenant_id: UUID,
    exc: ReconciliationException,
    job: ReconciliationJob,
    resolution_id: UUID | None = None,
    batch_resolution_id: UUID | None = None,
    trace_id: str = "reverify-worker",
) -> CrossPeriodCarryover | None:
    resolved = _resolve_carryover_sides_and_tx_id(exc, job.rule_snapshot or {})
    if resolved is None:
        return None
    pair_scope, anchor_side, waiting_side, anchor_ds_id, waiting_ds_id, origin_tx_id = resolved

    existing = session.scalar(
        apply_for_update_if_supported(
            select(CrossPeriodCarryover).where(
                CrossPeriodCarryover.tenant_id == tenant_id,
                CrossPeriodCarryover.origin_tx_id == origin_tx_id,
                CrossPeriodCarryover.pair_scope == pair_scope,
                CrossPeriodCarryover.status == "OPEN_CARRYOVER",
            ),
            session,
        )
    )
    if existing is not None:
        return existing

    tx = session.scalar(
        select(StandardizedTransaction).where(
            StandardizedTransaction.tenant_id == tenant_id,
            StandardizedTransaction.id == origin_tx_id,
        )
    )
    if tx is None:
        return None

    co = _build_carryover_model(
        tenant_id=tenant_id,
        exc=exc,
        job=job,
        tx=tx,
        pair_scope=pair_scope,
        anchor_side=anchor_side,
        waiting_side=waiting_side,
        anchor_ds_id=anchor_ds_id,
        waiting_ds_id=waiting_ds_id,
        resolution_id=resolution_id,
        batch_resolution_id=batch_resolution_id,
    )
    session.add(co)
    session.flush()
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_type="SYSTEM",
            actor_id="carryover-engine",
            action="CARRYOVER_OPENED",
            resource_type="cross_period_carryover",
            resource_id=co.id,
            after_state={
                "origin_exception_id": str(exc.id),
                "pair_scope": pair_scope,
                "waiting_side": waiting_side,
                "match_business_key": co.match_business_key,
                "expected_amount": format_money(co.expected_amount),
                "target_settle_date": co.target_settle_date.isoformat(),
            },
            trace_id=trace_id,
        )
    )
    return co


async def list_carryovers(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    status: str | None = None,
    rule_id: UUID | None = None,
    business_key: str | None = None,
    overdue_only: bool = False,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[CrossPeriodCarryover], int]:
    stmt = select(CrossPeriodCarryover).where(CrossPeriodCarryover.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(CrossPeriodCarryover.status == status)
    if rule_id:
        stmt = stmt.where(CrossPeriodCarryover.rule_id == rule_id)
    if business_key:
        stmt = stmt.where(CrossPeriodCarryover.match_business_key.ilike(f"%{business_key.strip()}%"))
    if overdue_only:
        today = datetime.now(timezone.utc).date()
        if status == "EXPIRED_UNSETTLED":
            pass
        elif status == "OPEN_CARRYOVER":
            stmt = stmt.where(CrossPeriodCarryover.target_settle_date < today)
        else:
            stmt = stmt.where(
                (CrossPeriodCarryover.status == "EXPIRED_UNSETTLED")
                | (
                    (CrossPeriodCarryover.status == "OPEN_CARRYOVER")
                    & (CrossPeriodCarryover.target_settle_date < today)
                )
            )

    total = int((await session.scalar(select(func.count()).select_from(stmt.subquery()))) or 0)
    rows = (
        await session.execute(
            stmt.order_by(CrossPeriodCarryover.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return list(rows), total


async def summarize_carryovers(session: AsyncSession, *, tenant_id: UUID) -> CarryoverSummaryResponse:
    rows = (
        await session.execute(
            select(CrossPeriodCarryover.status, CrossPeriodCarryover.expected_amount).where(
                CrossPeriodCarryover.tenant_id == tenant_id
            )
        )
    ).all()
    summary = CarryoverSummaryResponse()
    open_amt = ZERO_DECIMAL
    settled_amt = ZERO_DECIMAL
    expired_amt = ZERO_DECIMAL
    for st, amt in rows:
        val = quantize_money(abs(Decimal(str(amt))))
        if st == "OPEN_CARRYOVER":
            summary.open_count += 1
            open_amt = quantize_money(open_amt + val)
        elif st == "SETTLED":
            summary.settled_count += 1
            settled_amt = quantize_money(settled_amt + val)
        elif st == "EXPIRED_UNSETTLED":
            summary.expired_count += 1
            expired_amt = quantize_money(expired_amt + val)
        elif st == "CANCELLED":
            summary.cancelled_count += 1
    summary.open_amount = open_amt
    summary.settled_amount = settled_amt
    summary.expired_amount = expired_amt
    return summary


async def reopen_carryover_to_exception(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    carryover_id: UUID,
    reason: str,
) -> CrossPeriodCarryover:
    co = await session.scalar(
        select(CrossPeriodCarryover).where(
            CrossPeriodCarryover.tenant_id == tenant_id,
            CrossPeriodCarryover.id == carryover_id,
        )
    )
    if co is None:
        raise NotFoundError("Carryover record not found")
    if co.status not in ("OPEN_CARRYOVER", "EXPIRED_UNSETTLED"):
        raise ConflictError(f"Only OPEN_CARRYOVER or EXPIRED_UNSETTLED can be reopened (status={co.status})")

    prev_status = co.status
    cas = await session.execute(
        update(CrossPeriodCarryover)
        .where(
            CrossPeriodCarryover.id == co.id,
            CrossPeriodCarryover.tenant_id == tenant_id,
            CrossPeriodCarryover.version == co.version,
        )
        .values(status="CANCELLED", version=co.version + 1)
    )
    if cas.rowcount == 0:
        await session.rollback()
        raise ConflictError("Concurrent carryover update detected")

    # Supersede originating single resolution so operator can propose a monetary/ERP resolution
    if co.origin_resolution_id is not None:
        await session.execute(
            update(ExceptionResolution)
            .where(
                ExceptionResolution.id == co.origin_resolution_id,
                ExceptionResolution.tenant_id == tenant_id,
                ExceptionResolution.status == "VERIFIED",
            )
            .values(status="CANCELLED")
        )
    if co.origin_batch_resolution_id is not None:
        # Leave batch header intact; individual exception gets reopened for standalone handling
        pass

    exc = await session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id == co.origin_exception_id,
        )
    )
    if exc is not None and exc.status == "CLOSED_VERIFIED":
        exc.status = "OPEN"
        exc.version += 1

    await session.flush()

    if exc is not None:
        open_excs = (
            await session.execute(
                select(ReconciliationException).where(
                    ReconciliationException.tenant_id == tenant_id,
                    ReconciliationException.job_id == exc.job_id,
                    ReconciliationException.status != "CLOSED_VERIFIED",
                )
            )
        ).scalars().all()
        job = await session.scalar(
            select(ReconciliationJob).where(
                ReconciliationJob.tenant_id == tenant_id,
                ReconciliationJob.id == exc.job_id,
            )
        )
        if job is not None:
            job.unresolved_exception_count = len(open_excs)
            job.net_diff_amount = quantize_money(sum((Decimal(str(e.diff_amount)) for e in open_excs), ZERO_DECIMAL))
            if job.status == "CLOSED" and job.unresolved_exception_count > 0:
                job.status = "COMPLETED"

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="CARRYOVER_REOPENED_TO_EXCEPTION",
        resource_type="cross_period_carryover",
        resource_id=co.id,
        before_state={"status": prev_status},
        after_state={
            "status": "CANCELLED",
            "reopened_exception_id": str(co.origin_exception_id),
            "reopened_by": str(user_id),
            "reason": reason.strip(),
        },
    )
    await session.commit()
    await session.refresh(co)
    return co


def expire_overdue_carryovers_sync(
    session: Session,
    *,
    tenant_id: UUID,
    as_of_date: date | None = None,
    trace_id: str = "carryover-watchdog",
) -> int:
    apply_sync_rls_context(session, tenant_id)
    cutoff_date = as_of_date or datetime.now(timezone.utc).date()
    overdue = (
        session.execute(
            select(CrossPeriodCarryover).where(
                CrossPeriodCarryover.tenant_id == tenant_id,
                CrossPeriodCarryover.status == "OPEN_CARRYOVER",
                CrossPeriodCarryover.target_settle_date < cutoff_date,
            )
        )
        .scalars()
        .all()
    )
    expired_cnt = 0
    for co in overdue:
        cas = session.execute(
            update(CrossPeriodCarryover)
            .where(
                CrossPeriodCarryover.id == co.id,
                CrossPeriodCarryover.tenant_id == tenant_id,
                CrossPeriodCarryover.status == "OPEN_CARRYOVER",
                CrossPeriodCarryover.version == co.version,
            )
            .values(status="EXPIRED_UNSETTLED", version=co.version + 1)
        )
        if cas.rowcount > 0:
            expired_cnt += 1
            session.add(
                AuditLog(
                    tenant_id=tenant_id,
                    actor_type="SYSTEM",
                    actor_id="carryover-watchdog",
                    action="CARRYOVER_EXPIRED_UNSETTLED",
                    resource_type="cross_period_carryover",
                    resource_id=co.id,
                    before_state={"status": "OPEN_CARRYOVER"},
                    after_state={
                        "status": "EXPIRED_UNSETTLED",
                        "target_settle_date": co.target_settle_date.isoformat(),
                        "cutoff_date": cutoff_date.isoformat(),
                    },
                    trace_id=trace_id,
                )
            )
    session.commit()
    return expired_cnt
