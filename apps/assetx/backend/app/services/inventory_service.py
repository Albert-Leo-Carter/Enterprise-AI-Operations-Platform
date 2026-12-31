"""Domain 4A: Physical Inventory Counts & Surplus/Shortage Discrepancies (`/api/v1/assetx/inventories`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.iam_auth import AssetXIdentity
from app.core.ids import utcnow
from app.core.money import normalize_currency, to_decimal6
from app.core.rls import bind_rls_context
from app.models.assetx_models import EnterpriseAsset, InventoryCount
from app.schemas.inventories import InventoryCountCreateRequest
from app.services.audit_service import record_audit_event


def serialize_inventory_count(c: InventoryCount) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "tenant_id": str(c.tenant_id),
        "count_number": c.count_number,
        "fiscal_period": c.fiscal_period,
        "location": c.location,
        "asset_id": str(c.asset_id) if c.asset_id else None,
        "asset_code": c.asset_code,
        "barcode": c.barcode,
        "expected_status": c.expected_status,
        "observed_status": c.observed_status,
        "discrepancy_type": c.discrepancy_type,
        "book_value": f"{to_decimal6(c.book_value):.6f}",
        "currency": c.currency,
        "notes": c.notes,
        "reconciled": c.reconciled,
        "counted_by": str(c.counted_by),
        "counted_at": c.counted_at.isoformat(),
        "reconciled_by": str(c.reconciled_by) if c.reconciled_by else None,
        "reconciled_at": c.reconciled_at.isoformat() if c.reconciled_at else None,
        "created_at": c.created_at.isoformat(),
    }


async def create_inventory_count(
    session: AsyncSession,
    identity: AssetXIdentity,
    payload: InventoryCountCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    asset_code = payload.asset_code.strip().upper()
    barcode = payload.barcode.strip().upper()
    expected_status = payload.expected_status.strip().upper()
    book_value = to_decimal6(payload.book_value)
    currency = normalize_currency(payload.currency)

    if payload.asset_id is not None:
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
        asset_code = asset.asset_code
        barcode = asset.barcode
        expected_status = asset.status
        book_value = to_decimal6(asset.net_book_value)
        currency = asset.currency

    now = utcnow()
    rec = InventoryCount(
        tenant_id=identity.tenant_id,
        count_number=payload.count_number.strip().upper(),
        fiscal_period=payload.fiscal_period,
        location=payload.location.strip(),
        asset_id=payload.asset_id,
        asset_code=asset_code,
        barcode=barcode,
        expected_status=expected_status,
        observed_status=payload.observed_status.strip().upper(),
        discrepancy_type=payload.discrepancy_type,
        book_value=book_value,
        currency=currency,
        notes=payload.notes.strip(),
        reconciled=(payload.discrepancy_type == "MATCHED"),
        counted_by=identity.user_id,
        counted_at=now,
        reconciled_by=identity.user_id if payload.discrepancy_type == "MATCHED" else None,
        reconciled_at=now if payload.discrepancy_type == "MATCHED" else None,
        created_at=now,
    )
    session.add(rec)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Inventory count number '{rec.count_number}' already exists in tenant") from exc

    record_audit_event(
        session,
        identity,
        event_type="INVENTORY_COUNT_RECORDED",
        resource_type="inventory_count",
        resource_id=str(rec.id),
        decision=rec.discrepancy_type,
        details={
            "count_number": rec.count_number,
            "fiscal_period": rec.fiscal_period,
            "asset_code": rec.asset_code,
            "discrepancy_type": rec.discrepancy_type,
        },
    )
    await session.commit()
    await session.refresh(rec)
    return serialize_inventory_count(rec)


async def list_inventory_counts(
    session: AsyncSession,
    identity: AssetXIdentity,
    *,
    fiscal_period: str | None = None,
    discrepancy_type: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(InventoryCount)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(InventoryCount.tenant_id == identity.tenant_id)
    if fiscal_period:
        stmt = stmt.where(InventoryCount.fiscal_period == fiscal_period.strip())
    if discrepancy_type:
        stmt = stmt.where(InventoryCount.discrepancy_type == discrepancy_type.strip().upper())
    rows = (
        await session.execute(stmt.order_by(InventoryCount.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_inventory_count(r) for r in rows]


async def reconcile_inventory_count(
    session: AsyncSession,
    identity: AssetXIdentity,
    count_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    rec = (
        await session.execute(
            select(InventoryCount).where(
                InventoryCount.tenant_id == identity.tenant_id,
                InventoryCount.id == count_id,
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise NotFoundError(f"Inventory count '{count_id}' not found")

    now = utcnow()
    rec.reconciled = True
    rec.reconciled_by = identity.user_id
    rec.reconciled_at = now

    record_audit_event(
        session,
        identity,
        event_type="INVENTORY_COUNT_RECONCILED",
        resource_type="inventory_count",
        resource_id=str(rec.id),
        decision="RECONCILED",
        details={"count_number": rec.count_number, "discrepancy_type": rec.discrepancy_type},
    )
    await session.commit()
    await session.refresh(rec)
    return serialize_inventory_count(rec)
