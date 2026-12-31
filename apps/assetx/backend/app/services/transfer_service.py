"""Domain 3A: Cross-Department Asset Transfers (`/api/v1/assetx/transfers`).

Governance controls:
- Irreversible `DISPOSED` asset guard across create, submit (including old drafts!), approve, and complete -> 409 `ASSETX_ASSET_DISPOSED`.
- High-value transfers (NBV >= HIGH_VALUE_APPROVAL_THRESHOLD or `force_group_approval=True`) route through Group Approval Center:
  - Short-txn `commit()` BEFORE outbound HTTP call to `platform/approval`.
  - SHA-256 canonical snapshot consistency check -> 409 `ASSETX_SNAPSHOT_MISMATCH`.
  - Segregation of Duties (SoD): approver cannot be creator or submitter -> 403 `ASSETX_SOD_VIOLATION`.
- Mandatory physical handover receipt verification gate before completion -> 409 `ASSETX_HANDOVER_RECEIPT_REQUIRED`.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AssetXErrorCode, ConflictError, ForbiddenError, NotFoundError
from app.core.iam_auth import AssetXIdentity
from app.core.ids import canonical_sha256, utcnow
from app.core.money import to_decimal6
from app.core.rls import bind_rls_context
from app.models.assetx_models import AssetTransfer, EnterpriseAsset
from app.schemas.transfers import (
    HandoverReceiptRequest,
    TransferApprovalDecisionRequest,
    TransferCompleteRequest,
    TransferCreateRequest,
)
from app.services.approval_client import dispatch_group_approval_request
from app.services.asset_service import ensure_asset_not_disposed
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import ASSETX_TRANSFERS_TOTAL

_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _transfer_snapshot(tr: AssetTransfer) -> dict[str, Any]:
    return {
        "transfer_id": str(tr.id),
        "transfer_number": tr.transfer_number,
        "asset_id": str(tr.asset_id),
        "asset_code": tr.asset_code,
        "from_department": tr.from_department,
        "to_department": tr.to_department,
        "from_custodian": tr.from_custodian,
        "to_custodian": tr.to_custodian,
        "asset_nbv_snapshot": f"{to_decimal6(tr.asset_nbv_snapshot):.6f}",
        "currency": tr.currency,
    }


def serialize_transfer(tr: AssetTransfer) -> dict[str, Any]:
    return {
        "id": str(tr.id),
        "tenant_id": str(tr.tenant_id),
        "transfer_number": tr.transfer_number,
        "asset_id": str(tr.asset_id),
        "asset_code": tr.asset_code,
        "from_department": tr.from_department,
        "to_department": tr.to_department,
        "from_custodian": tr.from_custodian,
        "to_custodian": tr.to_custodian,
        "reason": tr.reason,
        "asset_nbv_snapshot": f"{to_decimal6(tr.asset_nbv_snapshot):.6f}",
        "currency": tr.currency,
        "requires_group_approval": tr.requires_group_approval,
        "status": tr.status,
        "submitted_by": str(tr.submitted_by) if tr.submitted_by else None,
        "submitted_at": tr.submitted_at.isoformat() if tr.submitted_at else None,
        "approval_request_id": str(tr.approval_request_id) if tr.approval_request_id else None,
        "approval_snapshot_sha256": tr.approval_snapshot_sha256,
        "approved_by": str(tr.approved_by) if tr.approved_by else None,
        "approved_at": tr.approved_at.isoformat() if tr.approved_at else None,
        "approval_decision_notes": tr.approval_decision_notes,
        "handover_receipt_ref": tr.handover_receipt_ref,
        "handover_receipt_sha256": tr.handover_receipt_sha256,
        "handover_receipt_verified": tr.handover_receipt_verified,
        "handover_verified_by": str(tr.handover_verified_by) if tr.handover_verified_by else None,
        "handover_verified_at": tr.handover_verified_at.isoformat() if tr.handover_verified_at else None,
        "completed_by": str(tr.completed_by) if tr.completed_by else None,
        "completed_at": tr.completed_at.isoformat() if tr.completed_at else None,
        "completion_notes": tr.completion_notes,
        "created_by": str(tr.created_by),
        "created_at": tr.created_at.isoformat(),
        "updated_at": tr.updated_at.isoformat(),
    }


async def _load_transfer_and_asset(
    session: AsyncSession,
    identity: AssetXIdentity,
    transfer_id: UUID,
) -> tuple[AssetTransfer, EnterpriseAsset]:
    tr = (
        await session.execute(
            select(AssetTransfer).where(
                AssetTransfer.tenant_id == identity.tenant_id,
                AssetTransfer.id == transfer_id,
            )
        )
    ).scalar_one_or_none()
    if tr is None:
        raise NotFoundError(f"Asset transfer '{transfer_id}' not found")

    asset = (
        await session.execute(
            select(EnterpriseAsset).where(
                EnterpriseAsset.tenant_id == identity.tenant_id,
                EnterpriseAsset.id == tr.asset_id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundError(f"Asset '{tr.asset_id}' not found")
    return tr, asset


async def create_transfer(
    session: AsyncSession,
    identity: AssetXIdentity,
    payload: TransferCreateRequest,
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
    ensure_asset_not_disposed(asset, action="create a transfer order")

    threshold = to_decimal6(get_settings().HIGH_VALUE_APPROVAL_THRESHOLD)
    nbv = to_decimal6(asset.net_book_value)
    requires_approval = bool(payload.force_group_approval or nbv >= threshold)

    now = utcnow()
    tr = AssetTransfer(
        tenant_id=identity.tenant_id,
        transfer_number=payload.transfer_number.strip().upper(),
        asset_id=asset.id,
        asset_code=asset.asset_code,
        from_department=asset.department_code,
        to_department=payload.to_department.strip().upper(),
        from_custodian=asset.custodian_name,
        to_custodian=payload.to_custodian.strip(),
        reason=payload.reason.strip(),
        asset_nbv_snapshot=nbv,
        currency=asset.currency,
        requires_group_approval=requires_approval,
        status="DRAFT",
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(tr)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Transfer number '{tr.transfer_number}' already exists in tenant") from exc

    record_audit_event(
        session,
        identity,
        event_type="TRANSFER_CREATED",
        resource_type="transfer",
        resource_id=str(tr.id),
        decision="DRAFT",
        details={
            "transfer_number": tr.transfer_number,
            "asset_code": tr.asset_code,
            "from_department": tr.from_department,
            "to_department": tr.to_department,
            "requires_group_approval": tr.requires_group_approval,
        },
    )
    ASSETX_TRANSFERS_TOTAL.labels(action="created").inc()
    await session.commit()
    await session.refresh(tr)
    return serialize_transfer(tr)


async def list_transfers(
    session: AsyncSession,
    identity: AssetXIdentity,
    *,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AssetTransfer)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AssetTransfer.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(AssetTransfer.status == status.strip().upper())
    rows = (
        await session.execute(stmt.order_by(AssetTransfer.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_transfer(r) for r in rows]


async def get_transfer(
    session: AsyncSession,
    identity: AssetXIdentity,
    transfer_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AssetTransfer).where(AssetTransfer.id == transfer_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AssetTransfer.tenant_id == identity.tenant_id)
    tr = (await session.execute(stmt)).scalar_one_or_none()
    if tr is None:
        raise NotFoundError(f"Asset transfer '{transfer_id}' not found")
    return serialize_transfer(tr)


async def submit_transfer(
    session: AsyncSession,
    identity: AssetXIdentity,
    transfer_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    tr, asset = await _load_transfer_and_asset(session, identity, transfer_id)
    # Re-check irreversible DISPOSED guard on submit (blocks old drafts created before disposal!)
    ensure_asset_not_disposed(asset, action="submit a transfer order")

    if tr.status != "DRAFT":
        raise ConflictError(
            f"Only DRAFT transfers can be submitted (current status: {tr.status})",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    now = utcnow()
    tr.submitted_by = identity.user_id
    tr.submitted_at = now
    tr.updated_at = now

    snapshot_payload = _transfer_snapshot(tr)
    snapshot_sha = canonical_sha256(snapshot_payload)
    tr.approval_snapshot_sha256 = snapshot_sha

    if tr.requires_group_approval:
        tr.status = "PENDING_APPROVAL"
    else:
        tr.status = "APPROVED"
        tr.approved_by = identity.user_id
        tr.approved_at = now

    record_audit_event(
        session,
        identity,
        event_type="TRANSFER_SUBMITTED",
        resource_type="transfer",
        resource_id=str(tr.id),
        decision=tr.status,
        details={"transfer_number": tr.transfer_number, "approval_snapshot_sha256": snapshot_sha},
    )
    ASSETX_TRANSFERS_TOTAL.labels(action="submitted").inc()
    # Short-txn commit BEFORE outbound HTTP dispatch to Group Approval Center
    await session.commit()

    if tr.requires_group_approval:
        approval_req_id = await dispatch_group_approval_request(
            identity,
            business_type="ASSET_TRANSFER",
            business_id=str(tr.id),
            title=f"Asset Transfer {tr.transfer_number} ({tr.asset_code}: {tr.from_department}->{tr.to_department})",
            snapshot_payload=snapshot_payload,
            expected_snapshot_sha256=snapshot_sha,
        )
        if approval_req_id is not None:
            await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
            tr.approval_request_id = approval_req_id
            tr.updated_at = utcnow()
            await session.commit()

    await session.refresh(tr)
    return serialize_transfer(tr)


async def decide_transfer_approval(
    session: AsyncSession,
    identity: AssetXIdentity,
    transfer_id: UUID,
    payload: TransferApprovalDecisionRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    tr, asset = await _load_transfer_and_asset(session, identity, transfer_id)
    ensure_asset_not_disposed(asset, action="approve a transfer order")

    if tr.status != "PENDING_APPROVAL":
        raise ConflictError(
            f"Transfer '{tr.transfer_number}' is not PENDING_APPROVAL (current status: {tr.status})",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    # Strict SoD: approver MUST NOT be creator or submitter
    if identity.user_id == tr.created_by or identity.user_id == tr.submitted_by:
        raise ForbiddenError(
            "Segregation of Duties (SoD) violation: approver cannot be the transfer creator or submitter",
            code=AssetXErrorCode.SOD_VIOLATION,
            details={"transfer_id": str(tr.id), "actor_id": str(identity.user_id)},
        )

    # Strict SHA-256 snapshot consistency check
    if payload.expected_snapshot_sha256.lower() != (tr.approval_snapshot_sha256 or "").lower():
        raise ConflictError(
            "Approval snapshot SHA-256 mismatch: transfer payload has drifted or expected hash is invalid",
            code=AssetXErrorCode.SNAPSHOT_MISMATCH,
            details={
                "expected_snapshot_sha256": payload.expected_snapshot_sha256,
                "stored_snapshot_sha256": tr.approval_snapshot_sha256,
            },
        )

    now = utcnow()
    tr.status = payload.decision
    tr.approved_by = identity.user_id
    tr.approved_at = now
    tr.approval_decision_notes = payload.notes.strip()
    tr.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="TRANSFER_APPROVAL_DECIDED",
        resource_type="transfer",
        resource_id=str(tr.id),
        decision=payload.decision,
        details={"transfer_number": tr.transfer_number, "notes": tr.approval_decision_notes},
    )
    ASSETX_TRANSFERS_TOTAL.labels(action=payload.decision.lower()).inc()
    await session.commit()
    await session.refresh(tr)
    return serialize_transfer(tr)


async def attach_transfer_handover_receipt(
    session: AsyncSession,
    identity: AssetXIdentity,
    transfer_id: UUID,
    payload: HandoverReceiptRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    tr, asset = await _load_transfer_and_asset(session, identity, transfer_id)
    ensure_asset_not_disposed(asset, action="attach handover receipt")

    if tr.status not in ("APPROVED",):
        raise ConflictError(
            f"Handover receipt can only be attached to APPROVED transfers (current status: {tr.status})",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    sha = payload.receipt_sha256.strip().lower()
    if not _HEX64_RE.match(sha):
        raise ConflictError(
            "Handover receipt SHA-256 must be a valid 64-character hex digest",
            code=AssetXErrorCode.HANDOVER_RECEIPT_MISMATCH,
        )

    now = utcnow()
    tr.handover_receipt_ref = payload.receipt_ref.strip()
    tr.handover_receipt_sha256 = sha
    tr.handover_receipt_verified = True
    tr.handover_verified_by = identity.user_id
    tr.handover_verified_at = now
    tr.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="TRANSFER_HANDOVER_RECEIPT_VERIFIED",
        resource_type="transfer",
        resource_id=str(tr.id),
        decision="VERIFIED",
        details={"transfer_number": tr.transfer_number, "receipt_ref": tr.handover_receipt_ref},
    )
    await session.commit()
    await session.refresh(tr)
    return serialize_transfer(tr)


async def complete_transfer(
    session: AsyncSession,
    identity: AssetXIdentity,
    transfer_id: UUID,
    payload: TransferCompleteRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    tr, asset = await _load_transfer_and_asset(session, identity, transfer_id)
    ensure_asset_not_disposed(asset, action="complete a transfer order")

    if tr.status != "APPROVED":
        raise ConflictError(
            f"Only APPROVED transfers can be completed (current status: {tr.status})",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    # Mandatory physical handover receipt gate
    if not tr.handover_receipt_verified or not tr.handover_receipt_ref or not tr.handover_receipt_sha256:
        raise ConflictError(
            f"Transfer '{tr.transfer_number}' cannot be completed without a verified physical handover receipt",
            code=AssetXErrorCode.HANDOVER_RECEIPT_REQUIRED,
            details={"transfer_id": str(tr.id), "transfer_number": tr.transfer_number},
        )

    now = utcnow()
    tr.status = "COMPLETED"
    tr.completed_by = identity.user_id
    tr.completed_at = now
    tr.completion_notes = payload.completion_notes.strip()
    tr.updated_at = now

    # Apply department & custodian transfer to master asset
    asset.department_code = tr.to_department
    if tr.to_custodian:
        asset.custodian_name = tr.to_custodian
    asset.version += 1
    asset.updated_by = identity.user_id
    asset.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="TRANSFER_COMPLETED",
        resource_type="transfer",
        resource_id=str(tr.id),
        decision="COMPLETED",
        details={
            "transfer_number": tr.transfer_number,
            "asset_code": tr.asset_code,
            "to_department": tr.to_department,
            "receipt_ref": tr.handover_receipt_ref,
        },
    )
    ASSETX_TRANSFERS_TOTAL.labels(action="completed").inc()
    await session.commit()
    await session.refresh(tr)
    return serialize_transfer(tr)
