"""Domain 1: Fixed & Intangible Asset Lifecycle Ledger (`/api/v1/assetx/assets`).

State machine: IN_USE | IDLE | MAINTENANCE | DISPOSED.
`DISPOSED` is a strictly irreversible terminal state; once disposed, all new assignments/checkouts,
transfers, disposals, old draft submissions, and depreciation accruals are blocked with 409 `ASSETX_ASSET_DISPOSED`.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AssetXErrorCode, BadRequestError, ConflictError, NotFoundError
from app.core.iam_auth import AssetXIdentity
from app.core.ids import utcnow
from app.core.money import ZERO6, normalize_currency, to_decimal6
from app.core.rls import bind_rls_context
from app.models.assetx_models import AssetAssignment, EnterpriseAsset
from app.schemas.assets import AssetAssignRequest, AssetCreateRequest, AssetTransitionRequest
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import ASSETX_ASSET_TRANSITIONS_TOTAL

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "IN_USE": frozenset({"IDLE", "MAINTENANCE", "DISPOSED"}),
    "IDLE": frozenset({"IN_USE", "MAINTENANCE", "DISPOSED"}),
    "MAINTENANCE": frozenset({"IN_USE", "IDLE", "DISPOSED"}),
    "DISPOSED": frozenset(),  # Irreversible terminal state
}


def ensure_asset_not_disposed(asset: EnterpriseAsset, *, action: str = "operate on") -> None:
    """Enforce irreversible `DISPOSED` terminal guard across all AssetX domains."""
    if asset.status == "DISPOSED":
        raise ConflictError(
            f"Asset '{asset.asset_code}' is DISPOSED (irreversible terminal state) and cannot {action}",
            code=AssetXErrorCode.ASSET_DISPOSED,
            details={"asset_id": str(asset.id), "asset_code": asset.asset_code, "status": asset.status},
        )


def serialize_asset(a: EnterpriseAsset) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "tenant_id": str(a.tenant_id),
        "asset_code": a.asset_code,
        "barcode": a.barcode,
        "asset_name": a.asset_name,
        "asset_type": a.asset_type,
        "asset_category": a.asset_category,
        "department_code": a.department_code,
        "location": a.location,
        "custodian_name": a.custodian_name,
        "custodian_email": a.custodian_email,
        "custodian_phone": a.custodian_phone,
        "currency": a.currency,
        "acquisition_cost": f"{to_decimal6(a.acquisition_cost):.6f}",
        "salvage_rate": f"{to_decimal6(a.salvage_rate):.6f}",
        "salvage_value": f"{to_decimal6(a.salvage_value):.6f}",
        "useful_life_months": a.useful_life_months,
        "depreciation_method": a.depreciation_method,
        "accumulated_depreciation": f"{to_decimal6(a.accumulated_depreciation):.6f}",
        "net_book_value": f"{to_decimal6(a.net_book_value):.6f}",
        "status": a.status,
        "disposal_reason": a.disposal_reason,
        "disposed_by": str(a.disposed_by) if a.disposed_by else None,
        "disposed_at": a.disposed_at.isoformat() if a.disposed_at else None,
        "version": a.version,
        "metadata": a.metadata_json,
        "created_by": str(a.created_by),
        "updated_by": str(a.updated_by),
        "created_at": a.created_at.isoformat(),
        "updated_at": a.updated_at.isoformat(),
    }


def serialize_assignment(asn: AssetAssignment) -> dict[str, Any]:
    return {
        "id": str(asn.id),
        "tenant_id": str(asn.tenant_id),
        "asset_id": str(asn.asset_id),
        "asset_code": asn.asset_code,
        "department_code": asn.department_code,
        "custodian_name": asn.custodian_name,
        "custodian_email": asn.custodian_email,
        "purpose": asn.purpose,
        "status": asn.status,
        "assigned_by": str(asn.assigned_by),
        "assigned_at": asn.assigned_at.isoformat(),
        "returned_at": asn.returned_at.isoformat() if asn.returned_at else None,
    }


async def create_asset(
    session: AsyncSession,
    identity: AssetXIdentity,
    payload: AssetCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    currency = normalize_currency(payload.currency)
    acq_cost = to_decimal6(payload.acquisition_cost)
    if acq_cost <= ZERO6:
        raise BadRequestError("acquisition_cost must be strictly positive")

    salvage_rate = to_decimal6(payload.salvage_rate)
    if salvage_rate < ZERO6 or salvage_rate >= Decimal("1.000000"):
        raise BadRequestError("salvage_rate must be within [0, 1)")

    salvage_value = to_decimal6(acq_cost * salvage_rate)
    now = utcnow()
    asset = EnterpriseAsset(
        tenant_id=identity.tenant_id,
        asset_code=payload.asset_code.strip().upper(),
        barcode=payload.barcode.strip().upper(),
        asset_name=payload.asset_name.strip(),
        asset_type=payload.asset_type,
        asset_category=payload.asset_category.strip().upper(),
        department_code=payload.department_code.strip().upper(),
        location=payload.location.strip(),
        custodian_name=payload.custodian_name.strip(),
        custodian_email=payload.custodian_email.strip(),
        custodian_phone=payload.custodian_phone.strip(),
        currency=currency,
        acquisition_cost=acq_cost,
        salvage_rate=salvage_rate,
        salvage_value=salvage_value,
        useful_life_months=payload.useful_life_months,
        depreciation_method=payload.depreciation_method,
        accumulated_depreciation=ZERO6,
        net_book_value=acq_cost,
        status=payload.status,
        metadata_json=dict(payload.metadata),
        created_by=identity.user_id,
        updated_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(asset)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(
            f"Asset code '{asset.asset_code}' or barcode '{asset.barcode}' already exists in tenant"
        ) from exc

    record_audit_event(
        session,
        identity,
        event_type="ASSET_CREATED",
        resource_type="asset",
        resource_id=str(asset.id),
        decision="CREATED",
        details={
            "asset_code": asset.asset_code,
            "barcode": asset.barcode,
            "asset_type": asset.asset_type,
            "currency": asset.currency,
            "acquisition_cost": f"{asset.acquisition_cost:.6f}",
            "depreciation_method": asset.depreciation_method,
        },
    )
    await session.commit()
    await session.refresh(asset)
    return serialize_asset(asset)


async def list_assets(
    session: AsyncSession,
    identity: AssetXIdentity,
    *,
    status: str | None = None,
    asset_type: str | None = None,
    department_code: str | None = None,
    currency: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(EnterpriseAsset)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(EnterpriseAsset.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(EnterpriseAsset.status == status.strip().upper())
    if asset_type:
        stmt = stmt.where(EnterpriseAsset.asset_type == asset_type.strip().upper())
    if department_code:
        stmt = stmt.where(EnterpriseAsset.department_code == department_code.strip().upper())
    if currency:
        stmt = stmt.where(EnterpriseAsset.currency == normalize_currency(currency))
    rows = (
        await session.execute(stmt.order_by(EnterpriseAsset.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_asset(r) for r in rows]


async def get_asset(
    session: AsyncSession,
    identity: AssetXIdentity,
    asset_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(EnterpriseAsset).where(EnterpriseAsset.id == asset_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(EnterpriseAsset.tenant_id == identity.tenant_id)
    asset = (await session.execute(stmt)).scalar_one_or_none()
    if asset is None:
        raise NotFoundError(f"Asset '{asset_id}' not found")
    return serialize_asset(asset)


async def transition_asset(
    session: AsyncSession,
    identity: AssetXIdentity,
    asset_id: UUID,
    payload: AssetTransitionRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    asset = (
        await session.execute(
            select(EnterpriseAsset).where(
                EnterpriseAsset.tenant_id == identity.tenant_id,
                EnterpriseAsset.id == asset_id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundError(f"Asset '{asset_id}' not found")

    if asset.status == "DISPOSED":
        raise ConflictError(
            f"Asset '{asset.asset_code}' is DISPOSED (irreversible terminal state) and cannot transition to {payload.target_status}",
            code=AssetXErrorCode.ASSET_DISPOSED,
            details={"asset_id": str(asset.id), "status": asset.status, "target_status": payload.target_status},
        )

    from_status = asset.status
    target = payload.target_status
    if target == from_status:
        raise ConflictError(
            f"Asset '{asset.asset_code}' is already in status {from_status}",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )
    if target not in ALLOWED_TRANSITIONS.get(from_status, frozenset()):
        raise ConflictError(
            f"Invalid asset state transition: {from_status} -> {target}",
            code=AssetXErrorCode.INVALID_STATE_TRANSITION,
        )

    now = utcnow()
    asset.status = target
    asset.version += 1
    asset.updated_by = identity.user_id
    asset.updated_at = now
    if target == "DISPOSED":
        asset.disposal_reason = payload.reason.strip() or "Direct asset disposal"
        asset.disposed_by = identity.user_id
        asset.disposed_at = now

    record_audit_event(
        session,
        identity,
        event_type="ASSET_STATUS_TRANSITIONED",
        resource_type="asset",
        resource_id=str(asset.id),
        decision=f"{from_status}->{target}",
        details={"asset_code": asset.asset_code, "from_status": from_status, "to_status": target, "reason": payload.reason},
    )
    ASSETX_ASSET_TRANSITIONS_TOTAL.labels(from_status=from_status, to_status=target).inc()
    await session.commit()
    await session.refresh(asset)
    return serialize_asset(asset)


async def assign_asset(
    session: AsyncSession,
    identity: AssetXIdentity,
    asset_id: UUID,
    payload: AssetAssignRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    asset = (
        await session.execute(
            select(EnterpriseAsset).where(
                EnterpriseAsset.tenant_id == identity.tenant_id,
                EnterpriseAsset.id == asset_id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundError(f"Asset '{asset_id}' not found")

    ensure_asset_not_disposed(asset, action="be assigned/checked out")

    now = utcnow()
    # Close any previous active assignment
    prev_active = (
        await session.execute(
            select(AssetAssignment).where(
                AssetAssignment.tenant_id == identity.tenant_id,
                AssetAssignment.asset_id == asset.id,
                AssetAssignment.status == "ACTIVE",
            )
        )
    ).scalars().all()
    for prev in prev_active:
        prev.status = "RETURNED"
        prev.returned_at = now

    asn = AssetAssignment(
        tenant_id=identity.tenant_id,
        asset_id=asset.id,
        asset_code=asset.asset_code,
        department_code=payload.department_code.strip().upper(),
        custodian_name=payload.custodian_name.strip(),
        custodian_email=payload.custodian_email.strip(),
        purpose=payload.purpose.strip(),
        status="ACTIVE",
        assigned_by=identity.user_id,
        assigned_at=now,
    )
    session.add(asn)

    asset.department_code = asn.department_code
    asset.custodian_name = asn.custodian_name
    if asn.custodian_email:
        asset.custodian_email = asn.custodian_email
    if asset.status == "IDLE":
        asset.status = "IN_USE"
    asset.version += 1
    asset.updated_by = identity.user_id
    asset.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="ASSET_ASSIGNED",
        resource_type="asset",
        resource_id=str(asset.id),
        decision="ASSIGNED",
        details={
            "asset_code": asset.asset_code,
            "department_code": asn.department_code,
            "custodian_name": asn.custodian_name,
            "custodian_email": asn.custodian_email,
        },
    )
    await session.commit()
    await session.refresh(asn)
    return serialize_assignment(asn)


async def list_asset_assignments(
    session: AsyncSession,
    identity: AssetXIdentity,
    asset_id: UUID,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(AssetAssignment).where(AssetAssignment.asset_id == asset_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(AssetAssignment.tenant_id == identity.tenant_id)
    rows = (await session.execute(stmt.order_by(AssetAssignment.assigned_at.desc()))).scalars().all()
    return [serialize_assignment(r) for r in rows]
