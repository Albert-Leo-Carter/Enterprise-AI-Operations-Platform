"""Domain 1: Customer Credit Limits & Multi-Currency Ledger (`finx_credit_limits`).

Guarantees:
- Strict `Decimal(18, 6)` (`ROUND_HALF_EVEN`) accounting; NEVER sums across currencies.
- Concurrency-safe utilization using PG16 `SELECT ... FOR UPDATE` + Redis `eaop:finx:credit:lock:*` + in-process lock.
- Freeze/Revoke lifecycle immediately blocks BOTH new drawdowns AND pre-existing DRAFT drawdown submissions (409).
- Unfreeze requires Group Approval Center SHA-256 snapshot verification + SoD (403).
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ConflictError, FINXErrorCode, ForbiddenError, NotFoundError
from app.core.iam_auth import FINXIdentity
from app.core.ids import canonical_sha256, new_uuid, utcnow
from app.core.money import Money, ZERO6, normalize_currency, sum_money_by_currency, to_decimal6
from app.core.redis_coordinator import get_finx_coordinator
from app.core.rls import bind_rls_context
from app.models.finx_models import CreditDrawdown, CreditLimit, CreditLimitLedger
from app.schemas.credit_limits import (
    CreditDrawdownCreateRequest,
    CreditLimitCreateRequest,
    CreditLimitStatusRequest,
    CreditLimitUnfreezeApprovalRequest,
    CreditReleaseRequest,
)
from app.services.approval_client import dispatch_group_approval_request
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import FINX_CREDIT_OPERATIONS_TOTAL

_IN_PROCESS_CREDIT_LOCKS: dict[str, asyncio.Lock] = {}


def _get_in_process_lock(key: str) -> asyncio.Lock:
    lock = _IN_PROCESS_CREDIT_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _IN_PROCESS_CREDIT_LOCKS[key] = lock
    return lock


def _compute_available(limit: CreditLimit) -> Decimal:
    return to_decimal6(limit.credit_limit) - to_decimal6(limit.utilized_amount) - to_decimal6(limit.reserved_amount)


def serialize_credit_limit(limit: CreditLimit) -> dict[str, Any]:
    avail = _compute_available(limit)
    return {
        "id": str(limit.id),
        "tenant_id": str(limit.tenant_id),
        "customer_code": limit.customer_code,
        "customer_name": limit.customer_name,
        "currency": limit.currency,
        "credit_limit": f"{to_decimal6(limit.credit_limit):.6f}",
        "utilized_amount": f"{to_decimal6(limit.utilized_amount):.6f}",
        "reserved_amount": f"{to_decimal6(limit.reserved_amount):.6f}",
        "available_amount": f"{avail:.6f}",
        "status": limit.status,
        "risk_rating": limit.risk_rating,
        "freeze_reason": limit.freeze_reason,
        "frozen_by": str(limit.frozen_by) if limit.frozen_by else None,
        "frozen_at": limit.frozen_at.isoformat() if limit.frozen_at else None,
        "revoked_at": limit.revoked_at.isoformat() if limit.revoked_at else None,
        "unfreeze_requested_by": str(limit.unfreeze_requested_by) if limit.unfreeze_requested_by else None,
        "approval_request_id": str(limit.approval_request_id) if limit.approval_request_id else None,
        "approval_snapshot_sha256": limit.approval_snapshot_sha256,
        "approved_by": str(limit.approved_by) if limit.approved_by else None,
        "approved_at": limit.approved_at.isoformat() if limit.approved_at else None,
        "version": limit.version,
        "created_by": str(limit.created_by),
        "created_at": limit.created_at.isoformat(),
        "updated_at": limit.updated_at.isoformat(),
    }


def serialize_drawdown(dd: CreditDrawdown) -> dict[str, Any]:
    return {
        "id": str(dd.id),
        "tenant_id": str(dd.tenant_id),
        "drawdown_number": dd.drawdown_number,
        "credit_limit_id": str(dd.credit_limit_id),
        "customer_code": dd.customer_code,
        "currency": dd.currency,
        "amount": f"{to_decimal6(dd.amount):.6f}",
        "status": dd.status,
        "idempotency_key": dd.idempotency_key,
        "purpose": dd.purpose,
        "submitted_at": dd.submitted_at.isoformat() if dd.submitted_at else None,
        "created_by": str(dd.created_by),
        "created_at": dd.created_at.isoformat(),
    }


def serialize_ledger_entry(entry: CreditLimitLedger) -> dict[str, Any]:
    return {
        "id": str(entry.id),
        "tenant_id": str(entry.tenant_id),
        "credit_limit_id": str(entry.credit_limit_id),
        "customer_code": entry.customer_code,
        "currency": entry.currency,
        "movement_type": entry.movement_type,
        "amount_delta": f"{to_decimal6(entry.amount_delta):.6f}",
        "utilized_after": f"{to_decimal6(entry.utilized_after):.6f}",
        "reserved_after": f"{to_decimal6(entry.reserved_after):.6f}",
        "available_after": f"{to_decimal6(entry.available_after):.6f}",
        "reference_type": entry.reference_type,
        "reference_id": entry.reference_id,
        "actor_id": str(entry.actor_id),
        "trace_id": entry.trace_id,
        "created_at": entry.created_at.isoformat(),
    }


def _assert_credit_limit_active(limit: CreditLimit) -> None:
    if limit.status != "ACTIVE":
        raise ConflictError(
            f"Credit limit {limit.customer_code}/{limit.currency} is {limit.status}; drawdowns and submissions are blocked",
            code=FINXErrorCode.CREDIT_LINE_BLOCKED,
            details={"credit_limit_id": str(limit.id), "status": limit.status},
        )


def _unfreeze_snapshot(limit: CreditLimit, reason: str) -> tuple[dict[str, Any], str]:
    snap = {
        "credit_limit_id": str(limit.id),
        "tenant_id": str(limit.tenant_id),
        "customer_code": limit.customer_code,
        "currency": limit.currency,
        "credit_limit": f"{to_decimal6(limit.credit_limit):.6f}",
        "utilized_amount": f"{to_decimal6(limit.utilized_amount):.6f}",
        "action": "UNFREEZE",
        "reason": reason.strip(),
        "version": limit.version,
    }
    return snap, canonical_sha256(snap)


async def create_credit_limit(
    session: AsyncSession,
    identity: FINXIdentity,
    payload: CreditLimitCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    ccy = normalize_currency(payload.currency)
    cust_code = payload.customer_code.strip().upper()
    limit_amt = to_decimal6(payload.credit_limit)
    if limit_amt <= ZERO6:
        raise BadRequestError("credit_limit must be strictly positive")

    existing = (
        await session.execute(
            select(CreditLimit).where(
                CreditLimit.tenant_id == identity.tenant_id,
                CreditLimit.customer_code == cust_code,
                CreditLimit.currency == ccy,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Credit limit already exists for {cust_code}/{ccy}")

    now = utcnow()
    limit = CreditLimit(
        id=new_uuid(),
        tenant_id=identity.tenant_id,
        customer_code=cust_code,
        customer_name=payload.customer_name.strip(),
        currency=ccy,
        credit_limit=limit_amt,
        utilized_amount=ZERO6,
        reserved_amount=ZERO6,
        status="ACTIVE",
        risk_rating=payload.risk_rating,
        version=1,
        contact_email=payload.contact_email.strip(),
        contact_phone=payload.contact_phone.strip(),
        bank_account=payload.bank_account.strip(),
        metadata_json=dict(payload.metadata),
        created_by=identity.user_id,
        updated_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(limit)
    await session.flush()

    ledger = CreditLimitLedger(
        tenant_id=identity.tenant_id,
        credit_limit_id=limit.id,
        customer_code=cust_code,
        currency=ccy,
        movement_type="GRANT",
        amount_delta=limit_amt,
        utilized_after=ZERO6,
        reserved_after=ZERO6,
        available_after=limit_amt,
        reference_type="CREDIT_LIMIT",
        reference_id=str(limit.id),
        actor_id=identity.user_id,
        trace_id=identity.trace_id,
        created_at=now,
    )
    session.add(ledger)
    record_audit_event(
        session,
        identity,
        event_type="CREDIT_LIMIT_CREATED",
        resource_type="credit_limit",
        resource_id=str(limit.id),
        decision="ACTIVE",
        details={"customer_code": cust_code, "currency": ccy, "credit_limit": f"{limit_amt:.6f}"},
    )
    FINX_CREDIT_OPERATIONS_TOTAL.labels(operation="GRANT", currency=ccy, outcome="OK").inc()
    await session.commit()
    await session.refresh(limit)
    return serialize_credit_limit(limit)


async def list_credit_limits(
    session: AsyncSession,
    identity: FINXIdentity,
    *,
    customer_code: str | None = None,
    currency: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(CreditLimit)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(CreditLimit.tenant_id == identity.tenant_id)
    if customer_code:
        stmt = stmt.where(CreditLimit.customer_code == customer_code.strip().upper())
    if currency:
        stmt = stmt.where(CreditLimit.currency == normalize_currency(currency))
    if status:
        stmt = stmt.where(CreditLimit.status == status.strip().upper())

    rows = (await session.execute(stmt.order_by(CreditLimit.created_at.desc()))).scalars().all()

    limit_by_ccy = sum_money_by_currency(Money(r.credit_limit, r.currency) for r in rows)
    utilized_by_ccy = sum_money_by_currency(Money(r.utilized_amount, r.currency) for r in rows)
    available_by_ccy = sum_money_by_currency(Money(_compute_available(r), r.currency) for r in rows)

    totals_by_currency = {
        ccy: {
            "credit_limit": f"{limit_by_ccy[ccy]:.6f}",
            "utilized_amount": f"{utilized_by_ccy.get(ccy, ZERO6):.6f}",
            "available_amount": f"{available_by_ccy.get(ccy, ZERO6):.6f}",
        }
        for ccy in sorted(limit_by_ccy.keys())
    }
    return {
        "items": [serialize_credit_limit(r) for r in rows],
        "totals_by_currency": totals_by_currency,
    }


async def get_credit_limit(session: AsyncSession, identity: FINXIdentity, limit_id: UUID) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(CreditLimit).where(CreditLimit.id == limit_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(CreditLimit.tenant_id == identity.tenant_id)
    limit = (await session.execute(stmt)).scalar_one_or_none()
    if limit is None:
        raise NotFoundError("Credit limit not found")
    return serialize_credit_limit(limit)


async def transition_credit_limit_status(
    session: AsyncSession,
    identity: FINXIdentity,
    limit_id: UUID,
    payload: CreditLimitStatusRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    limit = (
        await session.execute(
            select(CreditLimit).where(CreditLimit.tenant_id == identity.tenant_id, CreditLimit.id == limit_id)
        )
    ).scalar_one_or_none()
    if limit is None:
        raise NotFoundError("Credit limit not found")

    if limit.status == "REVOKED":
        raise ConflictError(
            "Revoked credit limit is terminal and cannot transition to another state",
            code=FINXErrorCode.INVALID_STATE_TRANSITION,
        )

    now = utcnow()
    snap_payload: dict[str, Any] | None = None
    snap_sha: str | None = None

    if payload.action == "FREEZE":
        if limit.status != "ACTIVE":
            raise ConflictError(
                f"Cannot FREEZE credit limit in status {limit.status}",
                code=FINXErrorCode.INVALID_STATE_TRANSITION,
            )
        limit.status = "FROZEN"
        limit.freeze_reason = payload.reason.strip()
        limit.frozen_by = identity.user_id
        limit.frozen_at = now
        limit.version += 1
        movement_type = "FREEZE"
    elif payload.action == "REVOKE":
        limit.status = "REVOKED"
        limit.freeze_reason = payload.reason.strip()
        limit.revoked_at = now
        limit.version += 1
        movement_type = "REVOKE"
    elif payload.action == "REQUEST_UNFREEZE":
        if limit.status != "FROZEN":
            raise ConflictError(
                f"Only FROZEN credit limits can request unfreeze (current: {limit.status})",
                code=FINXErrorCode.INVALID_STATE_TRANSITION,
            )
        snap_payload, snap_sha = _unfreeze_snapshot(limit, payload.reason)
        limit.unfreeze_requested_by = identity.user_id
        limit.approval_snapshot_sha256 = snap_sha
        movement_type = "UNFREEZE_REQUEST"
    else:
        raise BadRequestError(f"Unsupported action: {payload.action}")

    limit.updated_by = identity.user_id
    limit.updated_at = now

    session.add(
        CreditLimitLedger(
            tenant_id=identity.tenant_id,
            credit_limit_id=limit.id,
            customer_code=limit.customer_code,
            currency=limit.currency,
            movement_type=movement_type,
            amount_delta=ZERO6,
            utilized_after=to_decimal6(limit.utilized_amount),
            reserved_after=to_decimal6(limit.reserved_amount),
            available_after=_compute_available(limit),
            reference_type="STATUS_CHANGE",
            reference_id=str(limit.id),
            actor_id=identity.user_id,
            trace_id=identity.trace_id,
            created_at=now,
        )
    )
    record_audit_event(
        session,
        identity,
        event_type=f"CREDIT_LIMIT_{payload.action}",
        resource_type="credit_limit",
        resource_id=str(limit.id),
        decision=limit.status,
        details={"reason": payload.reason.strip(), "snapshot_sha256": snap_sha or ""},
    )
    FINX_CREDIT_OPERATIONS_TOTAL.labels(operation=payload.action, currency=limit.currency, outcome="OK").inc()
    # Commit short transaction BEFORE outbound Approval Center HTTP call
    await session.commit()
    await session.refresh(limit)

    if payload.action == "REQUEST_UNFREEZE" and snap_payload is not None and snap_sha is not None:
        approval_req_id = await dispatch_group_approval_request(
            identity,
            business_type="FINX_CREDIT_UNFREEZE",
            business_id=str(limit.id),
            title=f"Unfreeze Credit Limit {limit.customer_code}/{limit.currency}",
            snapshot_payload=snap_payload,
            expected_snapshot_sha256=snap_sha,
        )
        if approval_req_id is not None:
            await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
            limit.approval_request_id = approval_req_id
            await session.commit()
            await session.refresh(limit)

    return serialize_credit_limit(limit)


async def decide_credit_unfreeze_approval(
    session: AsyncSession,
    identity: FINXIdentity,
    limit_id: UUID,
    payload: CreditLimitUnfreezeApprovalRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    limit = (
        await session.execute(
            select(CreditLimit).where(CreditLimit.tenant_id == identity.tenant_id, CreditLimit.id == limit_id)
        )
    ).scalar_one_or_none()
    if limit is None:
        raise NotFoundError("Credit limit not found")
    if limit.status != "FROZEN" or not limit.approval_snapshot_sha256:
        raise ConflictError(
            "Credit limit does not have a pending unfreeze approval request",
            code=FINXErrorCode.INVALID_STATE_TRANSITION,
        )

    # Strict SoD: approver must NOT be the requester or the actor who froze it
    if identity.user_id == limit.unfreeze_requested_by or identity.user_id == limit.frozen_by:
        raise ForbiddenError(
            "Separation of Duties (SoD) violation: approver cannot be the unfreeze requester or freezer",
            code=FINXErrorCode.SOD_VIOLATION,
        )

    # Strict SHA-256 business snapshot consistency check
    if payload.expected_snapshot_sha256.strip().lower() != limit.approval_snapshot_sha256.strip().lower():
        raise ConflictError(
            "Approval business snapshot SHA-256 mismatch; unfreeze payload has drifted",
            code=FINXErrorCode.SNAPSHOT_MISMATCH,
        )

    now = utcnow()
    if payload.decision == "APPROVE":
        limit.status = "ACTIVE"
        limit.freeze_reason = None
        limit.approved_by = identity.user_id
        limit.approved_at = now
        limit.version += 1
        movement_type = "UNFREEZE"
    else:
        limit.unfreeze_requested_by = None
        limit.approval_snapshot_sha256 = None
        movement_type = "UNFREEZE_REJECTED"

    limit.updated_by = identity.user_id
    limit.updated_at = now
    session.add(
        CreditLimitLedger(
            tenant_id=identity.tenant_id,
            credit_limit_id=limit.id,
            customer_code=limit.customer_code,
            currency=limit.currency,
            movement_type=movement_type,
            amount_delta=ZERO6,
            utilized_after=to_decimal6(limit.utilized_amount),
            reserved_after=to_decimal6(limit.reserved_amount),
            available_after=_compute_available(limit),
            reference_type="UNFREEZE_APPROVAL",
            reference_id=str(limit.id),
            actor_id=identity.user_id,
            trace_id=identity.trace_id,
            created_at=now,
        )
    )
    record_audit_event(
        session,
        identity,
        event_type=f"CREDIT_LIMIT_UNFREEZE_{payload.decision}",
        resource_type="credit_limit",
        resource_id=str(limit.id),
        decision=payload.decision,
        details={"comment": payload.comment, "snapshot_sha256": payload.expected_snapshot_sha256},
    )
    await session.commit()
    await session.refresh(limit)
    return serialize_credit_limit(limit)


async def _utilize_under_lock(
    session: AsyncSession,
    identity: FINXIdentity,
    *,
    limit_id: UUID,
    amount: Decimal,
    currency: str,
    reference_type: str,
    reference_id: str,
    idempotency_key: str,
    on_utilized: Any = None,
) -> CreditLimit:
    """Concurrency-safe credit utilization (`SELECT ... FOR UPDATE` + Redis + in-process lock).

    IMPORTANT: Transaction `commit()` is executed INSIDE the lock scope before releasing the lease
    so subsequent concurrent readers always observe committed balances.
    """
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    peek = (
        await session.execute(
            select(CreditLimit).where(CreditLimit.tenant_id == identity.tenant_id, CreditLimit.id == limit_id)
        )
    ).scalar_one_or_none()
    if peek is None:
        raise NotFoundError("Credit limit not found")
    if peek.currency != currency:
        raise BadRequestError(
            f"Drawdown currency {currency} does not match credit limit currency {peek.currency}",
            code=FINXErrorCode.CURRENCY_MISMATCH,
        )
    customer_code = peek.customer_code
    limit_currency = peek.currency

    coord = get_finx_coordinator()
    in_proc_key = f"{identity.tenant_id}:{customer_code}:{limit_currency}"
    in_proc_lock = _get_in_process_lock(in_proc_key)

    async with in_proc_lock:
        lease = await coord.acquire_credit_lock(
            tenant_id=identity.tenant_id,
            customer_code=customer_code,
            currency=limit_currency,
        )
        try:
            # End any prior read snapshot so SQLite/PG16 reads fresh committed state under lock
            await session.rollback()
            await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
            stmt = select(CreditLimit).where(
                CreditLimit.tenant_id == identity.tenant_id,
                CreditLimit.id == limit_id,
            )
            bind = session.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()

            limit = (await session.execute(stmt)).scalar_one_or_none()
            if limit is None:
                raise NotFoundError("Credit limit not found")

            _assert_credit_limit_active(limit)

            available = _compute_available(limit)
            if amount > available:
                FINX_CREDIT_OPERATIONS_TOTAL.labels(operation="UTILIZE", currency=limit.currency, outcome="REJECTED").inc()
                raise ConflictError(
                    f"Insufficient available credit limit ({available:.6f} {limit.currency} < {amount:.6f} {limit.currency})",
                    code=FINXErrorCode.CREDIT_LIMIT_EXCEEDED,
                    details={
                        "available_amount": f"{available:.6f}",
                        "requested_amount": f"{amount:.6f}",
                        "currency": limit.currency,
                    },
                )

            now = utcnow()
            limit.utilized_amount = to_decimal6(limit.utilized_amount) + amount
            limit.version += 1
            limit.updated_by = identity.user_id
            limit.updated_at = now

            new_available = _compute_available(limit)
            session.add(
                CreditLimitLedger(
                    tenant_id=identity.tenant_id,
                    credit_limit_id=limit.id,
                    customer_code=limit.customer_code,
                    currency=limit.currency,
                    movement_type="UTILIZE",
                    amount_delta=amount,
                    utilized_after=limit.utilized_amount,
                    reserved_after=to_decimal6(limit.reserved_amount),
                    available_after=new_available,
                    reference_type=reference_type,
                    reference_id=reference_id,
                    idempotency_key=idempotency_key,
                    actor_id=identity.user_id,
                    trace_id=identity.trace_id,
                    created_at=now,
                )
            )
            if on_utilized is not None:
                await on_utilized(limit, now)
            FINX_CREDIT_OPERATIONS_TOTAL.labels(operation="UTILIZE", currency=limit.currency, outcome="OK").inc()
            await session.commit()
            return limit
        finally:
            await coord.release_lease(lease)


async def create_credit_drawdown(
    session: AsyncSession,
    identity: FINXIdentity,
    limit_id: UUID,
    payload: CreditDrawdownCreateRequest,
    *,
    header_idempotency_key: str | None = None,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    ccy = normalize_currency(payload.currency)
    amt = to_decimal6(payload.amount)
    idemp_key = (header_idempotency_key or payload.idempotency_key or f"dd-{new_uuid().hex[:16]}").strip()[:128]
    req_hash = canonical_sha256(
        {
            "limit_id": str(limit_id),
            "amount": f"{amt:.6f}",
            "currency": ccy,
            "mode": payload.mode,
            "purpose": payload.purpose.strip(),
        }
    )

    existing_dd = (
        await session.execute(
            select(CreditDrawdown).where(
                CreditDrawdown.tenant_id == identity.tenant_id,
                CreditDrawdown.idempotency_key == idemp_key,
            )
        )
    ).scalar_one_or_none()
    if existing_dd is not None:
        if existing_dd.request_payload_hash != req_hash:
            raise ConflictError(
                "Idempotency-Key already used with a different drawdown payload",
                code=FINXErrorCode.IDEMPOTENCY_CONFLICT,
            )
        res = serialize_drawdown(existing_dd)
        res["idempotent_replay"] = True
        return res

    limit = (
        await session.execute(
            select(CreditLimit).where(CreditLimit.tenant_id == identity.tenant_id, CreditLimit.id == limit_id)
        )
    ).scalar_one_or_none()
    if limit is None:
        raise NotFoundError("Credit limit not found")
    if limit.currency != ccy:
        raise BadRequestError(
            f"Currency mismatch: limit is {limit.currency}, drawdown is {ccy}",
            code=FINXErrorCode.CURRENCY_MISMATCH,
        )
    # Block both DRAFT creation and immediate SUBMIT if credit line is FROZEN or REVOKED
    _assert_credit_limit_active(limit)

    now = utcnow()
    dd_id = new_uuid()
    dd_num = f"DD-{now.strftime('%Y%m%d')}-{dd_id.hex[:8].upper()}"

    if payload.mode == "SUBMIT":
        created_dd: dict[str, CreditDrawdown] = {}

        async def _attach_drawdown(updated_limit: CreditLimit, ts: Any) -> None:
            dd_obj = CreditDrawdown(
                id=dd_id,
                tenant_id=identity.tenant_id,
                drawdown_number=dd_num,
                credit_limit_id=updated_limit.id,
                customer_code=updated_limit.customer_code,
                currency=ccy,
                amount=amt,
                status="SUBMITTED",
                idempotency_key=idemp_key,
                request_payload_hash=req_hash,
                purpose=payload.purpose.strip(),
                submitted_at=ts,
                created_by=identity.user_id,
                created_at=ts,
                updated_at=ts,
            )
            session.add(dd_obj)
            record_audit_event(
                session,
                identity,
                event_type="CREDIT_DRAWDOWN_SUBMITTED",
                resource_type="credit_drawdown",
                resource_id=dd_num,
                decision="SUBMITTED",
                details={"amount": f"{amt:.6f}", "currency": ccy, "customer_code": updated_limit.customer_code},
            )
            created_dd["obj"] = dd_obj

        await _utilize_under_lock(
            session,
            identity,
            limit_id=limit_id,
            amount=amt,
            currency=ccy,
            reference_type="DRAWDOWN",
            reference_id=dd_num,
            idempotency_key=idemp_key,
            on_utilized=_attach_drawdown,
        )
        return serialize_drawdown(created_dd["obj"])

    # DRAFT mode: does not consume credit until submitted
    dd = CreditDrawdown(
        id=dd_id,
        tenant_id=identity.tenant_id,
        drawdown_number=dd_num,
        credit_limit_id=limit.id,
        customer_code=limit.customer_code,
        currency=ccy,
        amount=amt,
        status="DRAFT",
        idempotency_key=idemp_key,
        request_payload_hash=req_hash,
        purpose=payload.purpose.strip(),
        submitted_at=None,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(dd)
    await session.commit()
    await session.refresh(dd)
    return serialize_drawdown(dd)


async def submit_credit_drawdown(
    session: AsyncSession,
    identity: FINXIdentity,
    drawdown_id: UUID,
) -> dict[str, Any]:
    """Submit a pre-existing DRAFT drawdown.

    If the parent credit limit was subsequently FROZEN or REVOKED, submission is
    strictly blocked with HTTP 409 FINX_CREDIT_LINE_BLOCKED.
    """
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    dd = (
        await session.execute(
            select(CreditDrawdown).where(
                CreditDrawdown.tenant_id == identity.tenant_id,
                CreditDrawdown.id == drawdown_id,
            )
        )
    ).scalar_one_or_none()
    if dd is None:
        raise NotFoundError("Credit drawdown not found")
    if dd.status != "DRAFT":
        raise ConflictError(
            f"Only DRAFT drawdowns can be submitted (current status: {dd.status})",
            code=FINXErrorCode.INVALID_STATE_TRANSITION,
        )

    dd_limit_id = dd.credit_limit_id
    dd_amount = to_decimal6(dd.amount)
    dd_currency = dd.currency
    dd_number = dd.drawdown_number
    dd_idemp = dd.idempotency_key
    submitted_holder: dict[str, CreditDrawdown] = {}

    async def _mark_submitted(_updated_limit: CreditLimit, ts: Any) -> None:
        fresh_dd = (
            await session.execute(
                select(CreditDrawdown).where(
                    CreditDrawdown.tenant_id == identity.tenant_id,
                    CreditDrawdown.id == drawdown_id,
                )
            )
        ).scalar_one_or_none()
        if fresh_dd is None:
            raise NotFoundError("Credit drawdown not found")
        if fresh_dd.status != "DRAFT":
            raise ConflictError(
                f"Only DRAFT drawdowns can be submitted (current status: {fresh_dd.status})",
                code=FINXErrorCode.INVALID_STATE_TRANSITION,
            )
        fresh_dd.status = "SUBMITTED"
        fresh_dd.submitted_at = ts
        fresh_dd.updated_at = ts
        record_audit_event(
            session,
            identity,
            event_type="CREDIT_DRAWDOWN_DRAFT_SUBMITTED",
            resource_type="credit_drawdown",
            resource_id=dd_number,
            decision="SUBMITTED",
            details={"amount": f"{dd_amount:.6f}", "currency": dd_currency},
        )
        submitted_holder["obj"] = fresh_dd

    await _utilize_under_lock(
        session,
        identity,
        limit_id=dd_limit_id,
        amount=dd_amount,
        currency=dd_currency,
        reference_type="DRAWDOWN_SUBMIT",
        reference_id=dd_number,
        idempotency_key=dd_idemp,
        on_utilized=_mark_submitted,
    )
    return serialize_drawdown(submitted_holder["obj"])


async def release_credit_utilization(
    session: AsyncSession,
    identity: FINXIdentity,
    limit_id: UUID,
    payload: CreditReleaseRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    ccy = normalize_currency(payload.currency)
    amt = to_decimal6(payload.amount)

    peek = (
        await session.execute(
            select(CreditLimit).where(CreditLimit.tenant_id == identity.tenant_id, CreditLimit.id == limit_id)
        )
    ).scalar_one_or_none()
    if peek is None:
        raise NotFoundError("Credit limit not found")
    if peek.currency != ccy:
        raise BadRequestError(
            f"Release currency {ccy} does not match credit limit currency {peek.currency}",
            code=FINXErrorCode.CURRENCY_MISMATCH,
        )

    coord = get_finx_coordinator()
    in_proc_lock = _get_in_process_lock(f"{identity.tenant_id}:{peek.customer_code}:{peek.currency}")
    async with in_proc_lock:
        lease = await coord.acquire_credit_lock(
            tenant_id=identity.tenant_id,
            customer_code=peek.customer_code,
            currency=peek.currency,
        )
        try:
            await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
            stmt = select(CreditLimit).where(CreditLimit.tenant_id == identity.tenant_id, CreditLimit.id == limit_id)
            bind = session.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
            limit = (await session.execute(stmt)).scalar_one_or_none()
            if limit is None:
                raise NotFoundError("Credit limit not found")
            await session.refresh(limit)

            utilized = to_decimal6(limit.utilized_amount)
            if amt > utilized:
                raise ConflictError(
                    f"Cannot release {amt:.6f} {ccy}; current utilized amount is only {utilized:.6f} {ccy}"
                )
            now = utcnow()
            limit.utilized_amount = utilized - amt
            limit.version += 1
            limit.updated_by = identity.user_id
            limit.updated_at = now
            session.add(
                CreditLimitLedger(
                    tenant_id=identity.tenant_id,
                    credit_limit_id=limit.id,
                    customer_code=limit.customer_code,
                    currency=limit.currency,
                    movement_type="RELEASE",
                    amount_delta=-amt,
                    utilized_after=limit.utilized_amount,
                    reserved_after=to_decimal6(limit.reserved_amount),
                    available_after=_compute_available(limit),
                    reference_type="REPAYMENT",
                    reference_id=payload.reference_id.strip() or str(limit.id),
                    idempotency_key=payload.idempotency_key,
                    actor_id=identity.user_id,
                    trace_id=identity.trace_id,
                    created_at=now,
                )
            )
            FINX_CREDIT_OPERATIONS_TOTAL.labels(operation="RELEASE", currency=ccy, outcome="OK").inc()
            await session.commit()
            await session.refresh(limit)
            return serialize_credit_limit(limit)
        finally:
            await coord.release_lease(lease)


async def list_credit_limit_ledger(
    session: AsyncSession,
    identity: FINXIdentity,
    limit_id: UUID,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(CreditLimitLedger).where(CreditLimitLedger.credit_limit_id == limit_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(CreditLimitLedger.tenant_id == identity.tenant_id)
    rows = (await session.execute(stmt.order_by(CreditLimitLedger.created_at.desc()))).scalars().all()
    return [serialize_ledger_entry(r) for r in rows]
