"""Domain 1: Production Lines & Equipment Asset Ledger + State Machine (`RUNNING|MAINTENANCE|STOPPED|DECOMMISSIONED`)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, INDXErrorCode, NotFoundError
from app.core.iam_auth import INDXIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.models.indx_models import EquipmentAsset, ProductionLine
from app.schemas.equipment import (
    EquipmentCreateRequest,
    EquipmentTransitionRequest,
    ProductionLineCreateRequest,
)
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import INDX_EQUIPMENT_TRANSITIONS_TOTAL

ALLOWED_EQUIPMENT_TRANSITIONS: dict[str, frozenset[str]] = {
    "RUNNING": frozenset({"MAINTENANCE", "STOPPED", "DECOMMISSIONED"}),
    "MAINTENANCE": frozenset({"RUNNING", "STOPPED", "DECOMMISSIONED"}),
    "STOPPED": frozenset({"RUNNING", "MAINTENANCE", "DECOMMISSIONED"}),
    "DECOMMISSIONED": frozenset(),  # Terminal & irreversible
}


def serialize_production_line(line: ProductionLine) -> dict[str, Any]:
    return {
        "id": str(line.id),
        "tenant_id": str(line.tenant_id),
        "line_code": line.line_code,
        "line_name": line.line_name,
        "plant_code": line.plant_code,
        "status": line.status,
        "oee_target_pct": f"{Decimal(str(line.oee_target_pct)):.2f}",
        "metadata": line.metadata_json,
        "created_by": str(line.created_by),
        "updated_by": str(line.updated_by),
        "created_at": line.created_at.isoformat(),
        "updated_at": line.updated_at.isoformat(),
    }


def serialize_equipment(eq: EquipmentAsset) -> dict[str, Any]:
    return {
        "id": str(eq.id),
        "tenant_id": str(eq.tenant_id),
        "line_id": str(eq.line_id) if eq.line_id else None,
        "equipment_code": eq.equipment_code,
        "equipment_name": eq.equipment_name,
        "asset_type": eq.asset_type,
        "manufacturer": eq.manufacturer,
        "serial_number": eq.serial_number,
        "status": eq.status,
        "health_score": f"{Decimal(str(eq.health_score)):.2f}",
        "decommission_reason": eq.decommission_reason,
        "decommissioned_by": str(eq.decommissioned_by) if eq.decommissioned_by else None,
        "decommissioned_at": eq.decommissioned_at.isoformat() if eq.decommissioned_at else None,
        "version": eq.version,
        "metadata": eq.metadata_json,
        "created_by": str(eq.created_by),
        "updated_by": str(eq.updated_by),
        "created_at": eq.created_at.isoformat(),
        "updated_at": eq.updated_at.isoformat(),
    }


def assert_equipment_not_decommissioned(eq: EquipmentAsset) -> None:
    """Enforce full-lifecycle block whenever equipment is DECOMMISSIONED."""
    if eq.status == "DECOMMISSIONED":
        raise ConflictError(
            f"Equipment '{eq.equipment_code}' is DECOMMISSIONED; work orders and telemetry operations are blocked",
            code=INDXErrorCode.EQUIPMENT_DECOMMISSIONED,
            details={"equipment_id": str(eq.id), "equipment_code": eq.equipment_code, "status": eq.status},
        )


async def create_production_line(
    session: AsyncSession,
    identity: INDXIdentity,
    payload: ProductionLineCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    now = utcnow()
    line = ProductionLine(
        tenant_id=identity.tenant_id,
        line_code=payload.line_code.strip().upper(),
        line_name=payload.line_name.strip(),
        plant_code=payload.plant_code.strip().upper(),
        status="RUNNING",
        oee_target_pct=Decimal(str(payload.oee_target_pct)).quantize(Decimal("0.01")),
        metadata_json=payload.metadata,
        created_by=identity.user_id,
        updated_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(line)
    record_audit_event(
        session,
        identity,
        event_type="PRODUCTION_LINE_CREATED",
        resource_type="production_line",
        resource_id=line.line_code,
        details={"line_name": line.line_name, "plant_code": line.plant_code},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Production line '{line.line_code}' already exists in tenant") from exc
    await session.refresh(line)
    return serialize_production_line(line)


async def list_production_lines(
    session: AsyncSession,
    identity: INDXIdentity,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(ProductionLine)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(ProductionLine.tenant_id == identity.tenant_id)
    rows = (
        await session.execute(stmt.order_by(ProductionLine.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_production_line(r) for r in rows]


async def create_equipment(
    session: AsyncSession,
    identity: INDXIdentity,
    payload: EquipmentCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    if payload.line_id is not None:
        line = (
            await session.execute(
                select(ProductionLine).where(
                    ProductionLine.tenant_id == identity.tenant_id,
                    ProductionLine.id == payload.line_id,
                )
            )
        ).scalar_one_or_none()
        if line is None:
            raise NotFoundError("Referenced production line not found in tenant")

    now = utcnow()
    eq = EquipmentAsset(
        tenant_id=identity.tenant_id,
        line_id=payload.line_id,
        equipment_code=payload.equipment_code.strip().upper(),
        equipment_name=payload.equipment_name.strip(),
        asset_type=payload.asset_type.strip().upper(),
        manufacturer=payload.manufacturer.strip(),
        serial_number=payload.serial_number.strip(),
        status=payload.status,
        health_score=Decimal(str(payload.health_score)).quantize(Decimal("0.01")),
        operator_email=payload.operator_email.strip(),
        operator_phone=payload.operator_phone.strip(),
        plc_credentials_ref=payload.plc_credentials_ref.strip(),
        version=1,
        metadata_json=payload.metadata,
        created_by=identity.user_id,
        updated_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(eq)
    record_audit_event(
        session,
        identity,
        event_type="EQUIPMENT_REGISTERED",
        resource_type="equipment",
        resource_id=eq.equipment_code,
        details={"asset_type": eq.asset_type, "status": eq.status, "health_score": str(eq.health_score)},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Equipment '{eq.equipment_code}' already exists in tenant") from exc
    await session.refresh(eq)
    return serialize_equipment(eq)


async def list_equipment(
    session: AsyncSession,
    identity: INDXIdentity,
    *,
    status: str | None = None,
    line_id: UUID | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(EquipmentAsset)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(EquipmentAsset.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(EquipmentAsset.status == status.strip().upper())
    if line_id is not None:
        stmt = stmt.where(EquipmentAsset.line_id == line_id)
    rows = (
        await session.execute(stmt.order_by(EquipmentAsset.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_equipment(r) for r in rows]


async def get_equipment(
    session: AsyncSession,
    identity: INDXIdentity,
    equipment_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(EquipmentAsset).where(EquipmentAsset.id == equipment_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(EquipmentAsset.tenant_id == identity.tenant_id)
    eq = (await session.execute(stmt)).scalar_one_or_none()
    if eq is None:
        raise NotFoundError("Equipment asset not found")
    return serialize_equipment(eq)


async def transition_equipment_status(
    session: AsyncSession,
    identity: INDXIdentity,
    equipment_id: UUID,
    payload: EquipmentTransitionRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    eq = (
        await session.execute(
            select(EquipmentAsset).where(
                EquipmentAsset.tenant_id == identity.tenant_id,
                EquipmentAsset.id == equipment_id,
            )
        )
    ).scalar_one_or_none()
    if eq is None:
        raise NotFoundError("Equipment asset not found")

    from_status = eq.status
    to_status = payload.target_status

    if from_status == "DECOMMISSIONED":
        raise ConflictError(
            f"Equipment '{eq.equipment_code}' is already DECOMMISSIONED (terminal irreversible state)",
            code=INDXErrorCode.EQUIPMENT_DECOMMISSIONED,
            details={"equipment_id": str(eq.id), "from_status": from_status, "to_status": to_status},
        )
    if to_status == from_status:
        raise ConflictError(
            f"Equipment '{eq.equipment_code}' is already in status {from_status}",
            code=INDXErrorCode.INVALID_STATE_TRANSITION,
        )
    allowed = ALLOWED_EQUIPMENT_TRANSITIONS.get(from_status, frozenset())
    if to_status not in allowed:
        raise ConflictError(
            f"Invalid equipment state transition from {from_status} to {to_status}",
            code=INDXErrorCode.INVALID_STATE_TRANSITION,
        )

    now = utcnow()
    eq.status = to_status
    if payload.health_score is not None:
        eq.health_score = Decimal(str(payload.health_score)).quantize(Decimal("0.01"))
    if to_status == "DECOMMISSIONED":
        eq.decommission_reason = payload.reason.strip() or "End-of-life decommission"
        eq.decommissioned_by = identity.user_id
        eq.decommissioned_at = now
        eq.health_score = Decimal("0.00")
    eq.version += 1
    eq.updated_by = identity.user_id
    eq.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="EQUIPMENT_STATE_TRANSITION",
        resource_type="equipment",
        resource_id=eq.equipment_code,
        decision=to_status,
        details={
            "equipment_id": str(eq.id),
            "from_status": from_status,
            "to_status": to_status,
            "reason": payload.reason.strip(),
        },
    )
    INDX_EQUIPMENT_TRANSITIONS_TOTAL.labels(from_status=from_status, to_status=to_status).inc()
    await session.commit()
    await session.refresh(eq)
    return serialize_equipment(eq)
