"""Domain 3: Risk Cases, Alerts, Mandatory Receipt Verification & Group Approval Contract.

Guarantees:
- Closing any risk case REQUIRES a verified intercept / write-off / release receipt (`receipt_verified == True`);
  attempting to close without a verified receipt returns HTTP 409 `FINX_RECEIPT_REQUIRED`.
- High-risk override release dispatches to EAOP Group Approval Center with a canonical SHA-256 business snapshot,
  and approval decisions enforce BOTH SoD (`identity.user_id != submitted_by`, 403 `FINX_SOD_VIOLATION`)
  and SHA-256 snapshot consistency (409 `FINX_SNAPSHOT_MISMATCH`).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import BadRequestError, ConflictError, FINXErrorCode, ForbiddenError, NotFoundError
from app.core.iam_auth import FINXIdentity
from app.core.ids import canonical_sha256, utcnow
from app.core.money import normalize_currency, to_decimal6
from app.core.rls import bind_rls_context
from app.models.finx_models import RiskAlert, RiskCase
from app.schemas.cases import (
    CaseApprovalDecisionRequest,
    CaseAttachReceiptRequest,
    CaseCloseRequest,
    CaseReleaseRequest,
)
from app.services.approval_client import dispatch_group_approval_request
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import FINX_CASES_TOTAL


def serialize_alert(a: RiskAlert) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "tenant_id": str(a.tenant_id),
        "alert_number": a.alert_number,
        "alert_type": a.alert_type,
        "severity": a.severity,
        "status": a.status,
        "transaction_eval_id": str(a.transaction_eval_id) if a.transaction_eval_id else None,
        "customer_code": a.customer_code,
        "currency": a.currency,
        "amount": f"{to_decimal6(a.amount):.6f}",
        "message": a.message,
        "detected_at": a.detected_at.isoformat(),
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
    }


def serialize_case(c: RiskCase) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "tenant_id": str(c.tenant_id),
        "case_number": c.case_number,
        "transaction_eval_id": str(c.transaction_eval_id) if c.transaction_eval_id else None,
        "alert_id": str(c.alert_id) if c.alert_id else None,
        "customer_code": c.customer_code,
        "currency": c.currency,
        "amount": f"{to_decimal6(c.amount):.6f}",
        "risk_score": f"{Decimal(str(c.risk_score)):.2f}",
        "severity": c.severity,
        "status": c.status,
        "disposition_action": c.disposition_action,
        "receipt_type": c.receipt_type,
        "receipt_reference": c.receipt_reference,
        "receipt_verified": c.receipt_verified,
        "receipt_payload": c.receipt_payload_json,
        "requires_approval": c.requires_approval,
        "approval_request_id": str(c.approval_request_id) if c.approval_request_id else None,
        "approval_snapshot_sha256": c.approval_snapshot_sha256,
        "submitted_by": str(c.submitted_by) if c.submitted_by else None,
        "approved_by": str(c.approved_by) if c.approved_by else None,
        "approved_at": c.approved_at.isoformat() if c.approved_at else None,
        "resolution_notes": c.resolution_notes,
        "created_by": str(c.created_by),
        "created_at": c.created_at.isoformat(),
        "updated_at": c.updated_at.isoformat(),
    }


def _case_release_snapshot(c: RiskCase, justification: str) -> tuple[dict[str, Any], str]:
    snap = {
        "case_id": str(c.id),
        "case_number": c.case_number,
        "tenant_id": str(c.tenant_id),
        "customer_code": c.customer_code,
        "currency": c.currency,
        "amount": f"{to_decimal6(c.amount):.6f}",
        "risk_score": f"{Decimal(str(c.risk_score)):.2f}",
        "severity": c.severity,
        "action": "OVERRIDE_RELEASE",
        "justification": justification.strip(),
    }
    return snap, canonical_sha256(snap)


async def list_alerts(
    session: AsyncSession,
    identity: FINXIdentity,
    *,
    status: str | None = None,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(RiskAlert)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(RiskAlert.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(RiskAlert.status == status.strip().upper())
    rows = (await session.execute(stmt.order_by(RiskAlert.detected_at.desc()))).scalars().all()
    return [serialize_alert(a) for a in rows]


async def acknowledge_alert(session: AsyncSession, identity: FINXIdentity, alert_id: UUID) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    alert = (
        await session.execute(
            select(RiskAlert).where(RiskAlert.tenant_id == identity.tenant_id, RiskAlert.id == alert_id)
        )
    ).scalar_one_or_none()
    if alert is None:
        raise NotFoundError("Risk alert not found")
    if alert.status == "OPEN":
        alert.status = "ACKNOWLEDGED"
    await session.commit()
    await session.refresh(alert)
    return serialize_alert(alert)


async def list_cases(
    session: AsyncSession,
    identity: FINXIdentity,
    *,
    status: str | None = None,
    severity: str | None = None,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(RiskCase)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(RiskCase.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(RiskCase.status == status.strip().upper())
    if severity:
        stmt = stmt.where(RiskCase.severity == severity.strip().upper())
    rows = (await session.execute(stmt.order_by(RiskCase.created_at.desc()))).scalars().all()
    return [serialize_case(c) for c in rows]


async def get_case(session: AsyncSession, identity: FINXIdentity, case_id: UUID) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(RiskCase).where(RiskCase.id == case_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(RiskCase.tenant_id == identity.tenant_id)
    c = (await session.execute(stmt)).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Risk case not found")
    return serialize_case(c)


async def attach_case_receipt(
    session: AsyncSession,
    identity: FINXIdentity,
    case_id: UUID,
    payload: CaseAttachReceiptRequest,
) -> dict[str, Any]:
    """Attach and verify a real intercept/write-off/release receipt before case closure."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    settings = get_settings()
    c = (
        await session.execute(select(RiskCase).where(RiskCase.tenant_id == identity.tenant_id, RiskCase.id == case_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Risk case not found")
    if c.status == "CLOSED":
        raise ConflictError("Case is already CLOSED", code=FINXErrorCode.INVALID_STATE_TRANSITION)

    ccy = normalize_currency(payload.receipt_currency)
    if ccy != c.currency:
        raise ConflictError(
            f"Receipt currency {ccy} does not match case currency {c.currency}",
            code=FINXErrorCode.RECEIPT_MISMATCH,
        )

    rec_amt = to_decimal6(payload.receipt_amount)
    case_amt = to_decimal6(c.amount)
    variance = abs(rec_amt - case_amt)
    if variance > settings.RECEIPT_AMOUNT_TOLERANCE:
        raise ConflictError(
            f"Receipt amount {rec_amt:.6f} {ccy} deviates from case amount {case_amt:.6f} {ccy} beyond tolerance",
            code=FINXErrorCode.RECEIPT_MISMATCH,
            details={"receipt_amount": f"{rec_amt:.6f}", "case_amount": f"{case_amt:.6f}"},
        )

    # Validate 64-char hex SHA-256 format
    sha = payload.receipt_sha256.strip().lower()
    if len(sha) != 64 or any(ch not in "0123456789abcdef" for ch in sha):
        raise BadRequestError("receipt_sha256 must be a valid 64-character lowercase hex SHA-256 digest")

    now = utcnow()
    c.receipt_type = payload.receipt_type
    c.receipt_reference = payload.receipt_reference.strip()
    c.receipt_verified = True
    c.receipt_payload_json = {
        "receipt_type": payload.receipt_type,
        "receipt_reference": c.receipt_reference,
        "receipt_currency": ccy,
        "receipt_amount": f"{rec_amt:.6f}",
        "issuer_system": payload.issuer_system.strip(),
        "receipt_sha256": sha,
        "notes": payload.notes.strip(),
        "verified_at": now.isoformat(),
        "verified_by": str(identity.user_id),
    }
    if c.status == "OPEN":
        c.status = "INVESTIGATING"
    c.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="CASE_RECEIPT_VERIFIED",
        resource_type="risk_case",
        resource_id=c.case_number,
        decision="VERIFIED",
        details={
            "receipt_type": payload.receipt_type,
            "receipt_reference": c.receipt_reference,
            "receipt_sha256": sha,
        },
    )
    await session.commit()
    await session.refresh(c)
    return serialize_case(c)


async def request_case_release_approval(
    session: AsyncSession,
    identity: FINXIdentity,
    case_id: UUID,
    payload: CaseReleaseRequest,
) -> dict[str, Any]:
    """Submit a high-risk case for Group Approval Center override release (SHA-256 snapshot)."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    c = (
        await session.execute(select(RiskCase).where(RiskCase.tenant_id == identity.tenant_id, RiskCase.id == case_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Risk case not found")
    if c.status in {"CLOSED", "PENDING_APPROVAL"}:
        raise ConflictError(
            f"Cannot request release approval for case in status {c.status}",
            code=FINXErrorCode.INVALID_STATE_TRANSITION,
        )

    snap_payload, snap_sha = _case_release_snapshot(c, payload.justification)
    now = utcnow()
    c.status = "PENDING_APPROVAL"
    c.requires_approval = True
    c.submitted_by = identity.user_id
    c.approval_snapshot_sha256 = snap_sha
    c.resolution_notes = payload.justification.strip()
    c.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="CASE_RELEASE_APPROVAL_REQUESTED",
        resource_type="risk_case",
        resource_id=c.case_number,
        decision="PENDING_APPROVAL",
        details={"snapshot_sha256": snap_sha},
    )
    FINX_CASES_TOTAL.labels(action="RELEASE_REQUESTED", severity=c.severity).inc()
    # Commit short transaction BEFORE outbound Group Approval Center call
    await session.commit()
    await session.refresh(c)

    approval_req_id = await dispatch_group_approval_request(
        identity,
        business_type="FINX_HIGH_RISK_RELEASE",
        business_id=str(c.id),
        title=f"Override Release Risk Case {c.case_number} ({c.customer_code})",
        snapshot_payload=snap_payload,
        expected_snapshot_sha256=snap_sha,
    )
    if approval_req_id is not None:
        await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
        c.approval_request_id = approval_req_id
        await session.commit()
        await session.refresh(c)

    return serialize_case(c)


async def decide_case_approval(
    session: AsyncSession,
    identity: FINXIdentity,
    case_id: UUID,
    payload: CaseApprovalDecisionRequest,
) -> dict[str, Any]:
    """Enforce Group Approval SoD (403) + SHA-256 business snapshot consistency (409)."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    c = (
        await session.execute(select(RiskCase).where(RiskCase.tenant_id == identity.tenant_id, RiskCase.id == case_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Risk case not found")
    if c.status != "PENDING_APPROVAL" or not c.approval_snapshot_sha256:
        raise ConflictError(
            f"Case {c.case_number} is not pending approval (status: {c.status})",
            code=FINXErrorCode.INVALID_STATE_TRANSITION,
        )

    # Strict SoD check: approver cannot be the release submitter
    if identity.user_id == c.submitted_by:
        raise ForbiddenError(
            "Separation of Duties (SoD) violation: approver cannot be the same user who submitted the release request",
            code=FINXErrorCode.SOD_VIOLATION,
        )

    # Strict SHA-256 snapshot integrity check
    if payload.expected_snapshot_sha256.strip().lower() != c.approval_snapshot_sha256.strip().lower():
        raise ConflictError(
            "Approval business snapshot SHA-256 mismatch; case context has changed since submission",
            code=FINXErrorCode.SNAPSHOT_MISMATCH,
        )

    now = utcnow()
    if payload.decision == "APPROVE":
        c.status = "APPROVED_RELEASE"
        c.disposition_action = "OVERRIDE_RELEASE"
        c.approved_by = identity.user_id
        c.approved_at = now
    else:
        c.status = "BLOCKED_CONFIRMED"
        c.disposition_action = "BLOCK_CONFIRMED"
        c.approved_by = identity.user_id
        c.approved_at = now
    if payload.comment.strip():
        c.resolution_notes = f"{c.resolution_notes} | Approval: {payload.comment.strip()}".strip(" |")
    c.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type=f"CASE_APPROVAL_{payload.decision}",
        resource_type="risk_case",
        resource_id=c.case_number,
        decision=payload.decision,
        details={"snapshot_sha256": payload.expected_snapshot_sha256, "comment": payload.comment},
    )
    FINX_CASES_TOTAL.labels(action=f"APPROVAL_{payload.decision}", severity=c.severity).inc()
    await session.commit()
    await session.refresh(c)
    return serialize_case(c)


async def close_case(
    session: AsyncSession,
    identity: FINXIdentity,
    case_id: UUID,
    payload: CaseCloseRequest,
) -> dict[str, Any]:
    """Close a risk case. STRICTLY FORBIDS closing without a verified receipt (409 FINX_RECEIPT_REQUIRED)."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    c = (
        await session.execute(select(RiskCase).where(RiskCase.tenant_id == identity.tenant_id, RiskCase.id == case_id))
    ).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Risk case not found")
    if c.status == "CLOSED":
        raise ConflictError("Risk case is already CLOSED", code=FINXErrorCode.INVALID_STATE_TRANSITION)

    # Mandatory real receipt verification gate
    if not c.receipt_verified or not c.receipt_reference:
        raise ConflictError(
            "Cannot close risk case without a verified intercept or write-off receipt; attach a valid receipt first",
            code=FINXErrorCode.RECEIPT_REQUIRED,
            details={"case_number": c.case_number},
        )

    # If closing as OVERRIDE_RELEASE on a case that requires approval, ensure approval was granted
    if payload.disposition_action == "OVERRIDE_RELEASE" and c.requires_approval and c.approved_by is None:
        raise ConflictError(
            "High-risk OVERRIDE_RELEASE requires Group Approval Center sign-off before closing",
            code=FINXErrorCode.INVALID_STATE_TRANSITION,
        )

    now = utcnow()
    c.status = "CLOSED"
    c.disposition_action = payload.disposition_action
    c.resolution_notes = payload.resolution_notes.strip()
    c.updated_at = now

    if c.alert_id is not None:
        alert = (
            await session.execute(
                select(RiskAlert).where(RiskAlert.tenant_id == identity.tenant_id, RiskAlert.id == c.alert_id)
            )
        ).scalar_one_or_none()
        if alert is not None and alert.status != "RESOLVED":
            alert.status = "RESOLVED"
            alert.resolved_at = now

    record_audit_event(
        session,
        identity,
        event_type="CASE_CLOSED",
        resource_type="risk_case",
        resource_id=c.case_number,
        decision=payload.disposition_action,
        details={"receipt_reference": c.receipt_reference, "receipt_type": c.receipt_type or ""},
    )
    FINX_CASES_TOTAL.labels(action="CLOSED", severity=c.severity).inc()
    await session.commit()
    await session.refresh(c)
    return serialize_case(c)
