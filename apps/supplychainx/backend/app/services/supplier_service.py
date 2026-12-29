"""Domain 1: Supplier & Master Data Governance service."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, SCXErrorCode
from app.core.iam_auth import SCXIdentity
from app.core.ids import utcnow
from app.core.money import normalize_currency
from app.core.rls import bind_rls_context
from app.models.scx_models import Supplier
from app.schemas.suppliers import (
    SupplierCreateRequest,
    SupplierQualificationUpdateRequest,
    SupplierStatusTransitionRequest,
)
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import SCX_SUPPLIER_TRANSITIONS_TOTAL

# Strict supplier lifecycle state machine (BLACKLISTED/DEACTIVATED cannot return to ACTIVE)
ALLOWED_SUPPLIER_TRANSITIONS: dict[str, frozenset[str]] = {
    "PENDING_REVIEW": frozenset({"ACTIVE", "DEACTIVATED"}),
    "ACTIVE": frozenset({"SUSPENDED", "BLACKLISTED", "DEACTIVATED"}),
    "SUSPENDED": frozenset({"ACTIVE", "BLACKLISTED", "DEACTIVATED"}),
    "BLACKLISTED": frozenset({"DEACTIVATED"}),
    "DEACTIVATED": frozenset(),
}


def _score_to_risk_tier(score: Decimal) -> str:
    if score >= Decimal("80.00"):
        return "LOW"
    if score >= Decimal("60.00"):
        return "MEDIUM"
    if score >= Decimal("40.00"):
        return "HIGH"
    return "CRITICAL"


def serialize_supplier(s: Supplier) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "tenant_id": str(s.tenant_id),
        "supplier_code": s.supplier_code,
        "name": s.name,
        "category": s.category,
        "status": s.status,
        "qualification_score": f"{Decimal(str(s.qualification_score)):.2f}",
        "risk_tier": s.risk_tier,
        "country_code": s.country_code,
        "default_currency": s.default_currency,
        "contact_name": s.contact_name,
        "contact_email": s.contact_email,
        "contact_phone": s.contact_phone,
        "blacklist_reason": s.blacklist_reason,
        "blacklisted_at": s.blacklisted_at.isoformat() if s.blacklisted_at else None,
        "deactivated_at": s.deactivated_at.isoformat() if s.deactivated_at else None,
        "metadata_json": s.metadata_json,
        "created_at": s.created_at.isoformat(),
        "updated_at": s.updated_at.isoformat(),
    }


async def assert_supplier_active_for_po(
    session: AsyncSession,
    tenant_id: UUID,
    supplier_id: UUID,
) -> Supplier:
    """Verify supplier exists in tenant and is strictly ACTIVE (blocks DEACTIVATED/BLACKLISTED/SUSPENDED)."""
    row = (
        await session.execute(
            select(Supplier).where(Supplier.tenant_id == tenant_id, Supplier.id == supplier_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"Supplier {supplier_id} not found")
    if row.status != "ACTIVE":
        raise ConflictError(
            f"Supplier '{row.supplier_code}' is in status '{row.status}' and is blocked from purchase order operations",
            code=SCXErrorCode.SUPPLIER_BLOCKED,
            details={"supplier_id": str(row.id), "supplier_code": row.supplier_code, "status": row.status},
        )
    return row


async def create_supplier(
    session: AsyncSession,
    identity: SCXIdentity,
    payload: SupplierCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    now = utcnow()
    ccy = normalize_currency(payload.default_currency)
    score = Decimal(str(payload.qualification_score)).quantize(Decimal("0.01"))
    supplier = Supplier(
        tenant_id=identity.tenant_id,
        supplier_code=payload.supplier_code.strip().upper(),
        name=payload.name.strip(),
        category=payload.category.strip().upper(),
        status=payload.status,
        qualification_score=score,
        risk_tier=payload.risk_tier,
        country_code=payload.country_code.strip().upper(),
        default_currency=ccy,
        contact_name=payload.contact_name.strip(),
        contact_email=payload.contact_email.strip(),
        contact_phone=payload.contact_phone.strip(),
        bank_account=payload.bank_account.strip(),
        metadata_json=payload.metadata_json,
        created_by=identity.user_id,
        updated_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(supplier)
    record_audit_event(
        session,
        identity,
        event_type="SUPPLIER_CREATED",
        resource_type="supplier",
        resource_id=supplier.supplier_code,
        details={"status": supplier.status, "qualification_score": str(score), "risk_tier": supplier.risk_tier},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Supplier code '{supplier.supplier_code}' already exists in tenant") from exc
    await session.refresh(supplier)
    return serialize_supplier(supplier)


async def list_suppliers(
    session: AsyncSession,
    identity: SCXIdentity,
    *,
    status: str | None = None,
    risk_tier: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(Supplier)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(Supplier.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(Supplier.status == status.strip().upper())
    if risk_tier:
        stmt = stmt.where(Supplier.risk_tier == risk_tier.strip().upper())
    stmt = stmt.order_by(Supplier.created_at.desc()).limit(min(max(1, limit), 500))
    rows = (await session.execute(stmt)).scalars().all()
    return [serialize_supplier(r) for r in rows]


async def get_supplier(session: AsyncSession, identity: SCXIdentity, supplier_id: UUID) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(Supplier).where(Supplier.id == supplier_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(Supplier.tenant_id == identity.tenant_id)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"Supplier {supplier_id} not found")
    return serialize_supplier(row)


async def update_supplier_qualification(
    session: AsyncSession,
    identity: SCXIdentity,
    supplier_id: UUID,
    payload: SupplierQualificationUpdateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    row = (
        await session.execute(
            select(Supplier).where(Supplier.tenant_id == identity.tenant_id, Supplier.id == supplier_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"Supplier {supplier_id} not found")

    old_score = str(row.qualification_score)
    new_score = Decimal(str(payload.qualification_score)).quantize(Decimal("0.01"))
    row.qualification_score = new_score
    row.risk_tier = payload.risk_tier or _score_to_risk_tier(new_score)
    row.updated_by = identity.user_id
    row.updated_at = utcnow()

    record_audit_event(
        session,
        identity,
        event_type="SUPPLIER_QUALIFICATION_UPDATED",
        resource_type="supplier",
        resource_id=str(row.id),
        details={
            "supplier_code": row.supplier_code,
            "old_score": old_score,
            "new_score": str(new_score),
            "risk_tier": row.risk_tier,
            "reason": payload.reason,
        },
    )
    await session.commit()
    await session.refresh(row)
    return serialize_supplier(row)


async def transition_supplier_status(
    session: AsyncSession,
    identity: SCXIdentity,
    supplier_id: UUID,
    payload: SupplierStatusTransitionRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    row = (
        await session.execute(
            select(Supplier).where(Supplier.tenant_id == identity.tenant_id, Supplier.id == supplier_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"Supplier {supplier_id} not found")

    from_status = row.status
    to_status = payload.target_status
    allowed = ALLOWED_SUPPLIER_TRANSITIONS.get(from_status, frozenset())
    if to_status not in allowed:
        raise ConflictError(
            f"Invalid supplier status transition: {from_status} -> {to_status}",
            code=SCXErrorCode.INVALID_STATE_TRANSITION,
            details={"from_status": from_status, "to_status": to_status, "allowed": sorted(allowed)},
        )

    now = utcnow()
    row.status = to_status
    row.updated_by = identity.user_id
    row.updated_at = now
    if to_status == "BLACKLISTED":
        row.blacklist_reason = payload.reason.strip()
        row.blacklisted_at = now
        row.risk_tier = "CRITICAL"
    elif to_status == "DEACTIVATED":
        row.deactivated_at = now

    SCX_SUPPLIER_TRANSITIONS_TOTAL.labels(from_status=from_status, to_status=to_status).inc()
    record_audit_event(
        session,
        identity,
        event_type="SUPPLIER_STATUS_TRANSITIONED",
        resource_type="supplier",
        resource_id=str(row.id),
        details={
            "supplier_code": row.supplier_code,
            "from_status": from_status,
            "to_status": to_status,
            "reason": payload.reason,
        },
    )
    await session.commit()
    await session.refresh(row)
    return serialize_supplier(row)
