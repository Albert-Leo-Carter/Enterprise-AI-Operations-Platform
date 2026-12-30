"""Domain 3: Predictive Maintenance Work Orders, Multi-Currency Spare Parts, Group Approval (SHA-256 + SoD) & Completion Receipt Gate."""

from __future__ import annotations

from decimal import Decimal
import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, INDXErrorCode, NotFoundError
from app.core.iam_auth import INDXIdentity
from app.core.ids import canonical_sha256, new_uuid, utcnow
from app.core.money import Money, normalize_currency, sum_money_by_currency, to_decimal6
from app.core.redis_coordinator import get_indx_coordinator
from app.core.rls import bind_rls_context
from app.models.indx_models import AnomalyAlert, EquipmentAsset, MaintenanceWorkOrder, WorkOrderSparePart
from app.schemas.work_orders import (
    CompletionReceiptAttachRequest,
    SparePartItemRequest,
    WorkOrderApprovalDecisionRequest,
    WorkOrderCloseRequest,
    WorkOrderCreateRequest,
)
from app.services.approval_client import dispatch_group_approval_request
from app.services.audit_service import record_audit_event
from app.services.equipment_service import assert_equipment_not_decommissioned
from app.telemetry.metrics import INDX_WORK_ORDERS_TOTAL

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _serialize_spare_part(part: WorkOrderSparePart) -> dict[str, Any]:
    return {
        "id": str(part.id),
        "work_order_id": str(part.work_order_id),
        "part_code": part.part_code,
        "part_name": part.part_name,
        "cost_category": part.cost_category,
        "quantity": f"{Decimal(str(part.quantity)):.6f}",
        "unit_cost": f"{Decimal(str(part.unit_cost)):.6f}",
        "line_total": f"{Decimal(str(part.line_total)):.6f}",
        "currency": part.currency,
        "created_by": str(part.created_by),
        "created_at": part.created_at.isoformat(),
    }


def _compute_cost_totals_by_currency(parts: list[WorkOrderSparePart]) -> dict[str, str]:
    totals = sum_money_by_currency(Money(Decimal(str(p.line_total)), p.currency) for p in parts)
    return {ccy: f"{amt:.6f}" for ccy, amt in totals.items()}


def serialize_work_order(wo: MaintenanceWorkOrder, parts: list[WorkOrderSparePart]) -> dict[str, Any]:
    return {
        "id": str(wo.id),
        "tenant_id": str(wo.tenant_id),
        "work_order_number": wo.work_order_number,
        "equipment_id": str(wo.equipment_id),
        "equipment_code": wo.equipment_code,
        "alert_id": str(wo.alert_id) if wo.alert_id else None,
        "title": wo.title,
        "description": wo.description,
        "maintenance_type": wo.maintenance_type,
        "priority": wo.priority,
        "requires_line_stoppage": wo.requires_line_stoppage,
        "requires_group_approval": wo.requires_group_approval,
        "status": wo.status,
        "estimated_cost": f"{Decimal(str(wo.estimated_cost)):.6f}",
        "estimated_currency": wo.estimated_currency,
        "spare_parts": [_serialize_spare_part(p) for p in parts],
        "cost_totals_by_currency": _compute_cost_totals_by_currency(parts),
        "submitted_by": str(wo.submitted_by) if wo.submitted_by else None,
        "submitted_at": wo.submitted_at.isoformat() if wo.submitted_at else None,
        "approval_request_id": str(wo.approval_request_id) if wo.approval_request_id else None,
        "approval_snapshot_sha256": wo.approval_snapshot_sha256,
        "approved_by": str(wo.approved_by) if wo.approved_by else None,
        "approved_at": wo.approved_at.isoformat() if wo.approved_at else None,
        "approval_decision_notes": wo.approval_decision_notes,
        "completion_receipt_ref": wo.completion_receipt_ref,
        "completion_receipt_sha256": wo.completion_receipt_sha256,
        "completion_receipt_verified": wo.completion_receipt_verified,
        "completion_verified_by": str(wo.completion_verified_by) if wo.completion_verified_by else None,
        "completion_verified_at": wo.completion_verified_at.isoformat() if wo.completion_verified_at else None,
        "closed_by": str(wo.closed_by) if wo.closed_by else None,
        "closed_at": wo.closed_at.isoformat() if wo.closed_at else None,
        "closure_notes": wo.closure_notes,
        "created_by": str(wo.created_by),
        "created_at": wo.created_at.isoformat(),
        "updated_at": wo.updated_at.isoformat(),
    }


def _build_approval_snapshot(wo: MaintenanceWorkOrder, parts: list[WorkOrderSparePart]) -> dict[str, Any]:
    return {
        "work_order_id": str(wo.id),
        "work_order_number": wo.work_order_number,
        "tenant_id": str(wo.tenant_id),
        "equipment_id": str(wo.equipment_id),
        "equipment_code": wo.equipment_code,
        "maintenance_type": wo.maintenance_type,
        "priority": wo.priority,
        "requires_line_stoppage": wo.requires_line_stoppage,
        "estimated_cost": f"{Decimal(str(wo.estimated_cost)):.6f}",
        "estimated_currency": wo.estimated_currency,
        "cost_totals_by_currency": _compute_cost_totals_by_currency(parts),
    }


async def _load_work_order_and_parts(
    session: AsyncSession,
    identity: INDXIdentity,
    work_order_id: UUID,
    *,
    allow_hq: bool = False,
) -> tuple[MaintenanceWorkOrder, list[WorkOrderSparePart]]:
    stmt = select(MaintenanceWorkOrder).where(MaintenanceWorkOrder.id == work_order_id)
    if not (allow_hq and identity.is_hq_supervisory):
        stmt = stmt.where(MaintenanceWorkOrder.tenant_id == identity.tenant_id)
    wo = (await session.execute(stmt)).scalar_one_or_none()
    if wo is None:
        raise NotFoundError("Maintenance work order not found")

    parts_stmt = select(WorkOrderSparePart).where(WorkOrderSparePart.work_order_id == wo.id)
    if not (allow_hq and identity.is_hq_supervisory):
        parts_stmt = parts_stmt.where(WorkOrderSparePart.tenant_id == identity.tenant_id)
    parts = list((await session.execute(parts_stmt.order_by(WorkOrderSparePart.created_at.asc()))).scalars().all())
    return wo, parts


async def _load_and_check_equipment(
    session: AsyncSession,
    tenant_id: UUID,
    equipment_id: UUID,
) -> EquipmentAsset:
    eq = (
        await session.execute(
            select(EquipmentAsset).where(
                EquipmentAsset.tenant_id == tenant_id,
                EquipmentAsset.id == equipment_id,
            )
        )
    ).scalar_one_or_none()
    if eq is None:
        raise NotFoundError("Referenced equipment asset not found in tenant")
    assert_equipment_not_decommissioned(eq)
    return eq


async def create_work_order(
    session: AsyncSession,
    identity: INDXIdentity,
    payload: WorkOrderCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    eq = await _load_and_check_equipment(session, identity.tenant_id, payload.equipment_id)

    if payload.alert_id is not None:
        alert = (
            await session.execute(
                select(AnomalyAlert).where(
                    AnomalyAlert.tenant_id == identity.tenant_id,
                    AnomalyAlert.id == payload.alert_id,
                )
            )
        ).scalar_one_or_none()
        if alert is None:
            raise NotFoundError("Referenced anomaly alert not found in tenant")

    est_ccy = normalize_currency(payload.estimated_currency)
    est_cost = to_decimal6(payload.estimated_cost)
    requires_approval = bool(payload.requires_line_stoppage or payload.priority == "CRITICAL")
    now = utcnow()
    wo_id = new_uuid()
    wo_num = f"WO-{new_uuid().hex[:10].upper()}"

    wo = MaintenanceWorkOrder(
        id=wo_id,
        tenant_id=identity.tenant_id,
        work_order_number=wo_num,
        equipment_id=eq.id,
        equipment_code=eq.equipment_code,
        alert_id=payload.alert_id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        maintenance_type=payload.maintenance_type,
        priority=payload.priority,
        requires_line_stoppage=payload.requires_line_stoppage,
        requires_group_approval=requires_approval,
        status="DRAFT",
        estimated_cost=est_cost,
        estimated_currency=est_ccy,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(wo)
    await session.flush()

    created_parts: list[WorkOrderSparePart] = []
    for item in payload.spare_parts:
        qty = to_decimal6(item.quantity)
        unit = to_decimal6(item.unit_cost)
        line_total = to_decimal6(qty * unit)
        ccy = normalize_currency(item.currency)
        part = WorkOrderSparePart(
            tenant_id=identity.tenant_id,
            work_order_id=wo.id,
            part_code=item.part_code.strip().upper(),
            part_name=item.part_name.strip(),
            cost_category=item.cost_category,
            quantity=qty,
            unit_cost=unit,
            line_total=line_total,
            currency=ccy,
            created_by=identity.user_id,
            created_at=now,
        )
        session.add(part)
        created_parts.append(part)

    record_audit_event(
        session,
        identity,
        event_type="WORK_ORDER_CREATED",
        resource_type="work_order",
        resource_id=wo.work_order_number,
        work_order_id=wo.id,
        decision="DRAFT",
        details={
            "equipment_code": eq.equipment_code,
            "priority": wo.priority,
            "requires_line_stoppage": wo.requires_line_stoppage,
            "requires_group_approval": wo.requires_group_approval,
        },
    )
    INDX_WORK_ORDERS_TOTAL.labels(action="create", priority=wo.priority).inc()
    await session.commit()
    await session.refresh(wo)
    for p in created_parts:
        await session.refresh(p)
    return serialize_work_order(wo, created_parts)


async def list_work_orders(
    session: AsyncSession,
    identity: INDXIdentity,
    *,
    status: str | None = None,
    equipment_id: UUID | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(MaintenanceWorkOrder)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(MaintenanceWorkOrder.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(MaintenanceWorkOrder.status == status.strip().upper())
    if equipment_id is not None:
        stmt = stmt.where(MaintenanceWorkOrder.equipment_id == equipment_id)
    orders = list(
        (await session.execute(stmt.order_by(MaintenanceWorkOrder.created_at.desc()).limit(min(max(1, limit), 500))))
        .scalars()
        .all()
    )
    if not orders:
        return []
    wo_ids = [o.id for o in orders]
    parts_stmt = select(WorkOrderSparePart).where(WorkOrderSparePart.work_order_id.in_(wo_ids))
    if not identity.is_hq_supervisory:
        parts_stmt = parts_stmt.where(WorkOrderSparePart.tenant_id == identity.tenant_id)
    all_parts = list((await session.execute(parts_stmt)).scalars().all())
    by_wo: dict[UUID, list[WorkOrderSparePart]] = {o.id: [] for o in orders}
    for p in all_parts:
        by_wo.setdefault(p.work_order_id, []).append(p)
    return [serialize_work_order(o, by_wo.get(o.id, [])) for o in orders]


async def get_work_order(
    session: AsyncSession,
    identity: INDXIdentity,
    work_order_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    wo, parts = await _load_work_order_and_parts(session, identity, work_order_id, allow_hq=True)
    return serialize_work_order(wo, parts)


async def add_spare_part(
    session: AsyncSession,
    identity: INDXIdentity,
    work_order_id: UUID,
    payload: SparePartItemRequest,
) -> dict[str, Any]:
    coord = get_indx_coordinator()
    lease = await coord.acquire_resource_lock(
        tenant_id=identity.tenant_id,
        scope="wo",
        resource_id=str(work_order_id),
    )
    try:
        await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
        wo, parts = await _load_work_order_and_parts(session, identity, work_order_id)
        await _load_and_check_equipment(session, identity.tenant_id, wo.equipment_id)
        if wo.status in {"CLOSED", "CANCELLED", "REJECTED"}:
            raise ConflictError(
                f"Cannot add spare parts to work order in status {wo.status}",
                code=INDXErrorCode.INVALID_STATE_TRANSITION,
            )

        qty = to_decimal6(payload.quantity)
        unit = to_decimal6(payload.unit_cost)
        line_total = to_decimal6(qty * unit)
        ccy = normalize_currency(payload.currency)
        now = utcnow()
        part = WorkOrderSparePart(
            tenant_id=identity.tenant_id,
            work_order_id=wo.id,
            part_code=payload.part_code.strip().upper(),
            part_name=payload.part_name.strip(),
            cost_category=payload.cost_category,
            quantity=qty,
            unit_cost=unit,
            line_total=line_total,
            currency=ccy,
            created_by=identity.user_id,
            created_at=now,
        )
        session.add(part)
        wo.updated_at = now
        parts.append(part)
        record_audit_event(
            session,
            identity,
            event_type="WORK_ORDER_SPARE_PART_ADDED",
            resource_type="work_order",
            resource_id=wo.work_order_number,
            work_order_id=wo.id,
            details={
                "part_code": part.part_code,
                "currency": part.currency,
                "line_total": f"{line_total:.6f}",
            },
        )
        await session.commit()
        await session.refresh(wo)
        await session.refresh(part)
        return serialize_work_order(wo, parts)
    finally:
        await coord.release_lease(lease)


async def submit_work_order(
    session: AsyncSession,
    identity: INDXIdentity,
    work_order_id: UUID,
) -> dict[str, Any]:
    """Submit a DRAFT work order. Re-verifies equipment is NOT decommissioned; dispatches Group Approval if high-risk."""
    coord = get_indx_coordinator()
    lease = await coord.acquire_resource_lock(
        tenant_id=identity.tenant_id,
        scope="wo",
        resource_id=str(work_order_id),
    )
    snapshot_payload: dict[str, Any] | None = None
    snapshot_sha256: str | None = None
    need_dispatch = False
    wo_title = ""
    wo_num = ""

    try:
        await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
        wo, parts = await _load_work_order_and_parts(session, identity, work_order_id)
        # Re-verify equipment is NOT decommissioned (blocks old DRAFT work orders!)
        await _load_and_check_equipment(session, identity.tenant_id, wo.equipment_id)

        if wo.status != "DRAFT":
            raise ConflictError(
                f"Only DRAFT work orders can be submitted (current status: {wo.status})",
                code=INDXErrorCode.INVALID_STATE_TRANSITION,
            )

        now = utcnow()
        wo.submitted_by = identity.user_id
        wo.submitted_at = now
        wo.updated_at = now

        if wo.requires_group_approval:
            snapshot_payload = _build_approval_snapshot(wo, parts)
            snapshot_sha256 = canonical_sha256(snapshot_payload)
            wo.approval_snapshot_sha256 = snapshot_sha256
            wo.status = "PENDING_APPROVAL"
            need_dispatch = True
            wo_title = f"[IndustrialX Line-Stoppage Maintenance] {wo.work_order_number}: {wo.title}"
            wo_num = wo.work_order_number
        else:
            wo.status = "APPROVED"
            wo.approved_by = identity.user_id
            wo.approved_at = now

        record_audit_event(
            session,
            identity,
            event_type="WORK_ORDER_SUBMITTED",
            resource_type="work_order",
            resource_id=wo.work_order_number,
            work_order_id=wo.id,
            decision=wo.status,
            details={
                "requires_group_approval": wo.requires_group_approval,
                "approval_snapshot_sha256": wo.approval_snapshot_sha256,
            },
        )
        INDX_WORK_ORDERS_TOTAL.labels(action="submit", priority=wo.priority).inc()
        # Short transaction commit BEFORE any outbound HTTP call to Group Approval Center
        await session.commit()

        if need_dispatch and snapshot_payload is not None and snapshot_sha256 is not None:
            approval_req_id = await dispatch_group_approval_request(
                identity,
                business_type="INDX_LINE_STOPPAGE_MAINTENANCE",
                business_id=wo_num,
                title=wo_title,
                snapshot_payload=snapshot_payload,
                expected_snapshot_sha256=snapshot_sha256,
            )
            if approval_req_id is not None:
                await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
                wo, parts = await _load_work_order_and_parts(session, identity, work_order_id)
                wo.approval_request_id = approval_req_id
                wo.updated_at = utcnow()
                await session.commit()

        await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
        wo, parts = await _load_work_order_and_parts(session, identity, work_order_id)
        return serialize_work_order(wo, parts)
    finally:
        await coord.release_lease(lease)


async def decide_work_order_approval(
    session: AsyncSession,
    identity: INDXIdentity,
    work_order_id: UUID,
    payload: WorkOrderApprovalDecisionRequest,
) -> dict[str, Any]:
    """Group Approval decision enforcing SoD (403) and SHA-256 snapshot consistency (409)."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    wo, parts = await _load_work_order_and_parts(session, identity, work_order_id)
    await _load_and_check_equipment(session, identity.tenant_id, wo.equipment_id)

    if wo.status != "PENDING_APPROVAL":
        raise ConflictError(
            f"Work order is not awaiting approval (current status: {wo.status})",
            code=INDXErrorCode.INVALID_STATE_TRANSITION,
        )

    # Mandatory SoD: approver must be different from creator and submitter
    if identity.user_id in {wo.created_by, wo.submitted_by}:
        raise ForbiddenError(
            "Segregation of Duties (SoD) violation: requester cannot approve their own high-risk maintenance work order",
            code=INDXErrorCode.SOD_VIOLATION,
            details={"work_order_id": str(wo.id), "actor_id": str(identity.user_id)},
        )

    # Mandatory SHA-256 snapshot consistency check
    current_sha = canonical_sha256(_build_approval_snapshot(wo, parts))
    expected_sha = payload.expected_snapshot_sha256.strip().lower()
    if expected_sha != wo.approval_snapshot_sha256 or current_sha != wo.approval_snapshot_sha256:
        raise ConflictError(
            "Work order approval snapshot SHA-256 mismatch; payload has changed since submission",
            code=INDXErrorCode.SNAPSHOT_MISMATCH,
            details={
                "stored_sha256": wo.approval_snapshot_sha256,
                "current_sha256": current_sha,
                "provided_sha256": expected_sha,
            },
        )

    now = utcnow()
    wo.approved_by = identity.user_id
    wo.approved_at = now
    wo.approval_decision_notes = payload.notes.strip()
    wo.status = "APPROVED" if payload.decision == "APPROVE" else "REJECTED"
    wo.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="WORK_ORDER_APPROVAL_DECIDED",
        resource_type="work_order",
        resource_id=wo.work_order_number,
        work_order_id=wo.id,
        decision=wo.status,
        details={"notes": wo.approval_decision_notes, "snapshot_sha256": wo.approval_snapshot_sha256},
    )
    INDX_WORK_ORDERS_TOTAL.labels(action=payload.decision.lower(), priority=wo.priority).inc()
    await session.commit()
    await session.refresh(wo)
    return serialize_work_order(wo, parts)


async def start_work_order(
    session: AsyncSession,
    identity: INDXIdentity,
    work_order_id: UUID,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    wo, parts = await _load_work_order_and_parts(session, identity, work_order_id)
    await _load_and_check_equipment(session, identity.tenant_id, wo.equipment_id)

    if wo.status != "APPROVED":
        raise ConflictError(
            f"Only APPROVED work orders can be started (current status: {wo.status})",
            code=INDXErrorCode.INVALID_STATE_TRANSITION,
        )

    wo.status = "IN_PROGRESS"
    wo.updated_at = utcnow()
    record_audit_event(
        session,
        identity,
        event_type="WORK_ORDER_STARTED",
        resource_type="work_order",
        resource_id=wo.work_order_number,
        work_order_id=wo.id,
        decision="IN_PROGRESS",
    )
    INDX_WORK_ORDERS_TOTAL.labels(action="start", priority=wo.priority).inc()
    await session.commit()
    await session.refresh(wo)
    return serialize_work_order(wo, parts)


async def attach_completion_receipt(
    session: AsyncSession,
    identity: INDXIdentity,
    work_order_id: UUID,
    payload: CompletionReceiptAttachRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    wo, parts = await _load_work_order_and_parts(session, identity, work_order_id)
    await _load_and_check_equipment(session, identity.tenant_id, wo.equipment_id)

    if wo.status not in {"APPROVED", "IN_PROGRESS"}:
        raise ConflictError(
            f"Completion receipt can only be attached to APPROVED or IN_PROGRESS work orders (current: {wo.status})",
            code=INDXErrorCode.INVALID_STATE_TRANSITION,
        )

    receipt_sha = payload.receipt_sha256.strip().lower()
    if not _HEX64_RE.match(receipt_sha):
        raise ConflictError(
            "Completion receipt SHA-256 digest must be a valid 64-character lowercase hex string",
            code=INDXErrorCode.COMPLETION_RECEIPT_MISMATCH,
        )

    now = utcnow()
    wo.completion_receipt_ref = payload.receipt_ref.strip()
    wo.completion_receipt_sha256 = receipt_sha
    wo.completion_receipt_verified = True
    wo.completion_verified_by = identity.user_id
    wo.completion_verified_at = now
    wo.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="WORK_ORDER_COMPLETION_RECEIPT_VERIFIED",
        resource_type="work_order",
        resource_id=wo.work_order_number,
        work_order_id=wo.id,
        decision="VERIFIED",
        details={
            "receipt_ref": wo.completion_receipt_ref,
            "receipt_sha256": wo.completion_receipt_sha256,
            "inspector_notes": payload.inspector_notes.strip(),
        },
    )
    await session.commit()
    await session.refresh(wo)
    return serialize_work_order(wo, parts)


async def close_work_order(
    session: AsyncSession,
    identity: INDXIdentity,
    work_order_id: UUID,
    payload: WorkOrderCloseRequest,
) -> dict[str, Any]:
    """Close work order; STRICTLY blocks closing without a verified completion acceptance receipt (409)."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    wo, parts = await _load_work_order_and_parts(session, identity, work_order_id)
    await _load_and_check_equipment(session, identity.tenant_id, wo.equipment_id)

    if wo.status not in {"APPROVED", "IN_PROGRESS"}:
        raise ConflictError(
            f"Work order cannot be closed from status {wo.status}",
            code=INDXErrorCode.INVALID_STATE_TRANSITION,
        )

    if not wo.completion_receipt_verified or not wo.completion_receipt_ref or not wo.completion_receipt_sha256:
        raise ConflictError(
            "Verified completion acceptance receipt is mandatory before closing maintenance work order",
            code=INDXErrorCode.COMPLETION_RECEIPT_REQUIRED,
            details={"work_order_id": str(wo.id), "work_order_number": wo.work_order_number},
        )

    now = utcnow()
    wo.status = "CLOSED"
    wo.closed_by = identity.user_id
    wo.closed_at = now
    wo.closure_notes = payload.closure_notes.strip()
    wo.updated_at = now

    record_audit_event(
        session,
        identity,
        event_type="WORK_ORDER_CLOSED",
        resource_type="work_order",
        resource_id=wo.work_order_number,
        work_order_id=wo.id,
        decision="CLOSED",
        details={
            "completion_receipt_ref": wo.completion_receipt_ref,
            "cost_totals_by_currency": _compute_cost_totals_by_currency(parts),
        },
    )
    INDX_WORK_ORDERS_TOTAL.labels(action="close", priority=wo.priority).inc()
    await session.commit()
    await session.refresh(wo)
    return serialize_work_order(wo, parts)
