"""Domain 3B: Asset Disposals & Retirement (`/api/v1/assetx/disposals`).

Governance controls:
- Irreversible `DISPOSED` asset guard across create, submit (old drafts!), approve, and complete -> 409 `ASSETX_ASSET_DISPOSED`.
- Multi-currency proceeds vs NBV arithmetic strictly uses `Money` (cross-currency raises 400 `ASSETX_CURRENCY_MISMATCH`).
- Group Approval Center integration with short-txn `commit()`, SHA-256 snapshot check (`409 ASSETX_SNAPSHOT_MISMATCH`), and SoD (`403 ASSETX_SOD_VIOLATION`).
- Mandatory physical disposal receipt gate before completion -> 409 `ASSETX_HANDOVER_RECEIPT_REQUIRED`.
- Upon `COMPLETED`, permanently transitions the asset to irreversible `DISPOSED`.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AssetXErrorCode, ConflictError, ForbiddenError, NotFoundError
from app.core.iam_auth import AssetXIdentity
from app.core.ids import canonical_sha256, utcnow
from app.core.money import Money, normalize_currency, to_decimal6
from app.core.rls import bind_rls_context
from app.models.assetx_models import AssetDisposal, EnterpriseAsset
from app.schemas.disposals import (
    DisposalApprovalDecisionRequest,
    DisposalCompleteRequest,
    DisposalCreateRequest,
    DisposalReceiptRequest,
)
from app.services.approval_client import dispatch_group_approval_request
from app.services.asset_service import ensure_asset_not_disposed
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import ASSETX_ASSET_TRANSITIONS_TOTAL, ASSETX_DISPOSALS_TOTAL

_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _disposal_snapshot(d: AssetDisposal) -> dict[str, Any]:
    return {
        "disposal_id": str(d.id),
        "disposal_number": d.disposal_number,
        "asset_id": str(d.asset_id),
        "asset_code": d.asset_code,
        "disposal_type": d.disposal_type,
        "disposal_reason": d.disposal_reason,
        "net_book_value_snapshot": f"{to_decimal6(d.net_book_value_snapshot):.6f}",
        "proceeds_amount": f"{to_decimal6(d.proceeds_amount):.6f}",
        "gain_loss_amount": f"{to_decimal6(d.gain_loss_amount):.6f}",
        "currency": d.currency,
    }


def serialize_disposal(d: AssetDisposal) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "tenant_id": str(d.tenant_id),
        "disposal_number": d.disposal_number,
        "asset_id": str(d.asset_id),
        "asset_code": d.asset_code,
        "disposal_type": d.disposal_type,
        "disposal_reason": d.disposal_reason,
        "net_book_value_snapshot": f"{to_decimal6(d.net_book_value_snapshot):.6f}",
        "proceeds_amount": f"{to_decimal6(d.proceeds_amount):.6f}",
        "gain_loss_amount": f"{to_decimal6(d.gain_loss_amount):.6f}",
        "currency": d.currency,
        "requires_group_approval": d.requires_group_approval,
        "status": d.status,
        "submitted_by": str(d.submitted_by) if d.submitted_by else None,
        "submitted_at": d.submitted_at.isoformat() if d.submitted_at else None,
        "approval_request_id": str(d.approval_request_id) if d.approval_request_id else None,
        "approval_snapshot_sha256": d.approval_snapshot_sha256,
        "approved_by": str(d.approved_by) if d.approved_by else None,
        "approved_at": d.approved_at.isoformat() if d.approved_at else None,
        "approval_decision_notes": d.approval_decision_notes,
        "disposal_receipt_ref": d.disposal_receipt_ref,
        "disposal_receipt_sha256": d.disposal_receipt_sha256,
        "disposal_receipt_verified": d.disposal_receipt_verified,
        "disposal_verified_by": str(d.disposal_verified_by) if d.disposal_verified_by else None,
        "disposal_verified_at": d.disposal_verified_at.isoformat() if d.disposal_verified_at else None,
        "completed_by": str(d.completed_by) if d.completed_by else None,
        "completed_at": d.completed_at.isoformat() if d.completed_at else None,
        "completion_notes": d.completion_notes,
        "created_by": str(d.created_by),
        "created_at": d.created_at.isoformat(),
        "updated_at": d.updated_at.isoformat(),
    }


async def _load_disposal_and_asset(
    session: AsyncSession,
    identity: AssetXIdentity,
    disposal_id: UUID,
) -> tuple[AssetDisposal, EnterpriseAsset]:
    d = (
        await session.execute(
            select(AssetDisposal).where(
                AssetDisposal.tenant_id == identity.tenant_id,
                AssetDisposal.id == disposal_id,
            )
        )
    ).scalar_one_or_none()
    if d is None:
        raise NotFoundError(f"Asset disposal '{disposal_id}' not found")

    asset = (
        await session.execute(
            select(EnterpriseAsset).where(
                EnterpriseAsset.tenant_id == identity.tenant_id,
                EnterpriseAsset.id == d.asset_id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundError(f"Asset '{d.asset_id}' not found")
    return d, asset


async def create_disposal(
    session: AsyncSession,
    identity: AssetXIdentity,
    payload: DisposalCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    asset = (
        await session.execute(
            select(EnterpriseAsset).where(
                EnterpriseAsset.tenant_id == identity.tenant_id,
                EnterpriseAsset.id == payload.asset_id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundError(f"Asset '{payload.asset_id}' not found")
    ensure_asset_not_disposed(asset, action="create a disposal order")

    proceeds_ccy = normalize_currency(payload.proceeds_currency) if payload.proceeds_currency else asset.currency
    nbv_money = Money(asset.net_book_value, asset.currency)
    proceeds_money = Money(payload.proceeds_amount, proceeds_ccy)
    # Cross-currency subtraction automatically raises 400 ASSETX_CURRENCY_MISMATCH
    gain_loss_money = proceeds_money - nbv_money

    now = utcnow()
    disposal = AssetDisposal(
        tenant_id=identity.tenant_id,
        disposal_number=payload.disposal_number.strip().upper(),
        asset_id=asset.id,
        asset_code=asset.asset_code,
        disposal_type=payload.disposal_type,
        disposal_reason=payload.disposal_reason.strip(),
        net_book_value_snapshot=nbv_money.amount,
        proceeds_amount=proceeds_money.amount,
        gain_loss_amount=gain_loss_money.amount,
        currency=asset.currency,
        requires_group_approval=payload.requires_group_approval,
        status="DRAFT",
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(disposal)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Disposal number '{disposal.disposal_number}' already exists in tenant") from exc

    record_audit_event(
        session,
        identity,
        event_type="DISPOSAL_CREATED",
        resource_type="disposal",
        resource_id=str(disposal.id),
        decision="DRAFT",
        details={
            "disposal_number": disposal.disposal_number,
            "asset_code": disposal.asset_code,
            "disposal_type": disposal.disposal_type,
            "currency": disposal.currency,
            "gain_loss_amount": f"{disposal.gain_loss_amount:.6f}",
        },
    )
    ASSETX_DISPOSALS_TOTAL.labels(action="created").inc()
    await session.commit()
    await session.refresh(disposal)
    return serialize_disposal(disposal)


async def list_disposals(
    session: AsyncSession,
    identity: AssetXIdentity,
    *,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AssetDisposal)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AssetDisposal.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(AssetDisposal.status == status.strip().upper())
    rows = (
        await session.execute(stmt.order_by(AssetDisposal.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_disposal(r) for r in rows]


async def get_disposal(
    session: AsyncSession,
    identity: AssetXIdentity,
    disposal_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AssetDisposal).where(AssetDisposal.id == disposal_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AssetDisposal.tenant_id == identity.tenant_id)
    d = (await session.execute(stmt)).scalar_one_or_none()
    if d is None:
        raise NotFoundError(f"Asset disposal '{disposal_id}' not found")
    return serialize_disposal(d)


async def submit_disposal(
    session: AsyncSession,
    identity: AssetXIdentity,
    disposal_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    d, asset = await _load_disposal_and_asset(session, identity, disposal_id)
    ensure_asset_not_disposed(asset, action="submit a disposal order")

    if d.status != "DRAFT":
        raise ConflictError(
            f"Only DRAFT disposals can be submitted (current status: {d.status})",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    now = utcnow()
    d.submitted_by = identity.user_id
    d.submitted_at = now
    d.updated_at = now

    snapshot_payload = _disposal_snapshot(d)
    snapshot_sha = canonical_sha256(snapshot_payload)
    d.approval_snapshot_sha256 = snapshot_sha

    if d.requires_group_approval:
        d.status = "PENDING_APPROVAL"
    else:
        d.status = "APPROVED"
        d.approved_by = identity.user_id
        d.approved_at = now

    record_audit_event(
        session,
        identity,
        event_type="DISPOSAL_SUBMITTED",
        resource_type="disposal",
        resource_id=str(d.id),
        decision=d.status,
        details={"disposal_number": d.disposal_number, "approval_snapshot_sha256": snapshot_sha},
    )
    ASSETX_DISPOSALS_TOTAL.labels(action="submitted").inc()
    await session.commit()

    if d.requires_group_approval:
        approval_req_id = await dispatch_group_approval_request(
            identity,
            business_type="ASSET_DISPOSAL",
            business_id=str(d.id),
            title=f"Asset Disposal {d.disposal_number} ({d.asset_code} - {d.disposal_type})",
            snapshot_payload=snapshot_payload,
            expected_snapshot_sha256=snapshot_sha,
        )
        if approval_req_id is not None:
            await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
            d.approval_request_id = approval_req_id
            d.updated_at = utcnow()
            await session.commit()

    await session.refresh(d)
    return serialize_disposal(d)


async def decide_disposal_approval(
    session: AsyncSession,
    identity: AssetXIdentity,
    disposal_id: UUID,
    payload: DisposalApprovalDecisionRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    d, asset = await _load_disposal_and_asset(session, identity, disposal_id)
    ensure_asset_not_disposed(asset, action="approve a disposal order")

    if d.status != "PENDING_APPROVAL":
        raise ConflictError(
            f"Disposal '{d.disposal_number}' is not PENDING_APPROVAL (current status: {d.status})",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    if identity.user_id == d.created_by or identity.user_id == d.submitted_by:
        raise ForbiddenError(
            "Segregation of Duties (SoD) violation: approver cannot be the disposal creator or submitter",
            code=AssetXErrorCode.SOD_VIOLATION,
            details={"disposal_id": str(d.id), "actor_id": str(identity.user_id)},
        )

    if payload.expected_snapshot_sha256.lower() != (d.approval_snapshot_sha256 or "").lower():
        raise ConflictError(
            "Approval snapshot SHA-256 mismatch: disposal payload has drifted or expected hash is invalid",
            code=AssetXErrorCode.SNAPSHOT_MISMATCH,
            details={
                "expected_snapshot_sha256": payload.expected_snapshot_sha256,
                "stored_snapshot_sha256": d.approval_snapshot_sha256,
            },
        )

    now = utcnow()
    d.status = payload.decision
    d.approved_by = identity.user_id
    d.approved_at = now
    d.approval_decision_notes = payload.notes.strip()
    d.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="DISPOSAL_APPROVAL_DECIDED",
        resource_type="disposal",
        resource_id=str(d.id),
        decision=payload.decision,
        details={"disposal_number": d.disposal_number, "notes": d.approval_decision_notes},
    )
    ASSETX_DISPOSALS_TOTAL.labels(action=payload.decision.lower()).inc()
    await session.commit()
    await session.refresh(d)
    return serialize_disposal(d)


async def attach_disposal_receipt(
    session: AsyncSession,
    identity: AssetXIdentity,
    disposal_id: UUID,
    payload: DisposalReceiptRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    d, asset = await _load_disposal_and_asset(session, identity, disposal_id)
    ensure_asset_not_disposed(asset, action="attach disposal receipt")

    if d.status != "APPROVED":
        raise ConflictError(
            f"Disposal receipt can only be attached to APPROVED disposals (current status: {d.status})",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    sha = payload.receipt_sha256.strip().lower()
    if not _HEX64_RE.match(sha):
        raise ConflictError(
            "Disposal receipt SHA-256 must be a valid 64-character hex digest",
            code=AssetXErrorCode.HANDOVER_RECEIPT_MISMATCH,
        )

    now = utcnow()
    d.disposal_receipt_ref = payload.receipt_ref.strip()
    d.disposal_receipt_sha256 = sha
    d.disposal_receipt_verified = True
    d.disposal_verified_by = identity.user_id
    d.disposal_verified_at = now
    d.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="DISPOSAL_RECEIPT_VERIFIED",
        resource_type="disposal",
        resource_id=str(d.id),
        decision="VERIFIED",
        details={"disposal_number": d.disposal_number, "receipt_ref": d.disposal_receipt_ref},
    )
    await session.commit()
    await session.refresh(d)
    return serialize_disposal(d)


async def complete_disposal(
    session: AsyncSession,
    identity: AssetXIdentity,
    disposal_id: UUID,
    payload: DisposalCompleteRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    d, asset = await _load_disposal_and_asset(session, identity, disposal_id)
    ensure_asset_not_disposed(asset, action="complete a disposal order")

    if d.status != "APPROVED":
        raise ConflictError(
            f"Only APPROVED disposals can be completed (current status: {d.status})",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    # Mandatory physical disposal receipt gate
    if not d.disposal_receipt_verified or not d.disposal_receipt_ref or not d.disposal_receipt_sha256:
        raise ConflictError(
            f"Disposal '{d.disposal_number}' cannot be completed without a verified physical disposal receipt",
            code=AssetXErrorCode.HANDOVER_RECEIPT_REQUIRED,
            details={"disposal_id": str(d.id), "disposal_number": d.disposal_number},
        )

    now = utcnow()
    d.status = "COMPLETED"
    d.completed_by = identity.user_id
    d.completed_at = now
    d.completion_notes = payload.completion_notes.strip()
    d.updated_at = now

    # Permanently transition master asset to irreversible DISPOSED terminal state
    from_status = asset.status
    asset.status = "DISPOSED"
    asset.disposal_reason = d.disposal_reason
    asset.disposed_by = identity.user_id
    asset.disposed_at = now
    asset.version += 1
    asset.updated_by = identity.user_id
    asset.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="DISPOSAL_COMPLETED",
        resource_type="disposal",
        resource_id=str(d.id),
        decision="COMPLETED",
        details={
            "disposal_number": d.disposal_number,
            "asset_code": d.asset_code,
            "receipt_ref": d.disposal_receipt_ref,
        },
    )
    ASSETX_DISPOSALS_TOTAL.labels(action="completed").inc()
    ASSETX_ASSET_TRANSITIONS_TOTAL.labels(from_status=from_status, to_status="DISPOSED").inc()
    await session.commit()
    await session.refresh(d)
    return serialize_disposal(d)
