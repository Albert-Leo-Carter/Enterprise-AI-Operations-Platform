"""Domain 3: Multi-Warehouse Real-Time Inventory Ledger & Safety Stock / Slow-Moving Alerts."""

from __future__ import annotations

import asyncio
from datetime import timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, SCXErrorCode
from app.core.iam_auth import SCXIdentity
from app.core.ids import utcnow
from app.core.money import ZERO6, to_decimal6
from app.core.redis_coordinator import get_scx_coordinator
from app.core.rls import bind_rls_context
from app.models.scx_models import InventoryAlert, InventoryBalance, InventoryLedger, Warehouse
from app.schemas.inventory import (
    AlertScanRequest,
    AlertStatusUpdateRequest,
    InventoryMovementRequest,
    InventoryUpsertThresholdRequest,
    WarehouseCreateRequest,
)
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import SCX_ALERTS_DETECTED_TOTAL, SCX_INVENTORY_MOVEMENTS_TOTAL

# Process-local per-(tenant, warehouse, sku) lock to serialize concurrent deductions on SQLite/single-node
_LOCAL_SKU_LOCKS: dict[tuple[str, str, str], asyncio.Lock] = {}


def _get_local_sku_lock(tenant_id: UUID, warehouse_code: str, sku_code: str) -> asyncio.Lock:
    key = (str(tenant_id), warehouse_code.upper(), sku_code.upper())
    lock = _LOCAL_SKU_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _LOCAL_SKU_LOCKS[key] = lock
    return lock


def serialize_warehouse(w: Warehouse) -> dict[str, Any]:
    return {
        "id": str(w.id),
        "tenant_id": str(w.tenant_id),
        "warehouse_code": w.warehouse_code,
        "name": w.name,
        "region": w.region,
        "status": w.status,
        "created_at": w.created_at.isoformat(),
    }


def serialize_balance(b: InventoryBalance) -> dict[str, Any]:
    on_hand = to_decimal6(b.on_hand_qty)
    reserved = to_decimal6(b.reserved_qty)
    available = to_decimal6(on_hand - reserved)
    return {
        "id": str(b.id),
        "tenant_id": str(b.tenant_id),
        "warehouse_code": b.warehouse_code,
        "sku_code": b.sku_code,
        "item_name": b.item_name,
        "on_hand_qty": f"{on_hand:.6f}",
        "reserved_qty": f"{reserved:.6f}",
        "available_qty": f"{available:.6f}",
        "safety_stock_qty": f"{to_decimal6(b.safety_stock_qty):.6f}",
        "reorder_point_qty": f"{to_decimal6(b.reorder_point_qty):.6f}",
        "version": b.version,
        "last_movement_at": b.last_movement_at.isoformat(),
        "updated_at": b.updated_at.isoformat(),
    }


def serialize_ledger(entry: InventoryLedger) -> dict[str, Any]:
    return {
        "id": str(entry.id),
        "tenant_id": str(entry.tenant_id),
        "warehouse_code": entry.warehouse_code,
        "sku_code": entry.sku_code,
        "movement_type": entry.movement_type,
        "qty_delta": f"{to_decimal6(entry.qty_delta):.6f}",
        "balance_after": f"{to_decimal6(entry.balance_after):.6f}",
        "reference_type": entry.reference_type,
        "reference_id": entry.reference_id,
        "actor_id": str(entry.actor_id),
        "trace_id": entry.trace_id,
        "created_at": entry.created_at.isoformat(),
    }


def serialize_alert(a: InventoryAlert) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "tenant_id": str(a.tenant_id),
        "warehouse_code": a.warehouse_code,
        "sku_code": a.sku_code,
        "alert_type": a.alert_type,
        "severity": a.severity,
        "current_qty": f"{to_decimal6(a.current_qty):.6f}",
        "threshold_qty": f"{to_decimal6(a.threshold_qty):.6f}",
        "days_since_movement": a.days_since_movement,
        "status": a.status,
        "message": a.message,
        "detected_at": a.detected_at.isoformat(),
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
    }


async def create_warehouse(
    session: AsyncSession,
    identity: SCXIdentity,
    payload: WarehouseCreateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    now = utcnow()
    wh = Warehouse(
        tenant_id=identity.tenant_id,
        warehouse_code=payload.warehouse_code.strip().upper(),
        name=payload.name.strip(),
        region=payload.region.strip().upper(),
        status="ACTIVE",
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(wh)
    record_audit_event(
        session,
        identity,
        event_type="WAREHOUSE_CREATED",
        resource_type="warehouse",
        resource_id=wh.warehouse_code,
        details={"name": wh.name, "region": wh.region},
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(f"Warehouse '{wh.warehouse_code}' already exists in tenant") from exc
    await session.refresh(wh)
    return serialize_warehouse(wh)


async def list_warehouses(session: AsyncSession, identity: SCXIdentity) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(Warehouse)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(Warehouse.tenant_id == identity.tenant_id)
    rows = (await session.execute(stmt.order_by(Warehouse.warehouse_code.asc()))).scalars().all()
    return [serialize_warehouse(w) for w in rows]


async def upsert_inventory_threshold(
    session: AsyncSession,
    identity: SCXIdentity,
    payload: InventoryUpsertThresholdRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    wh_code = payload.warehouse_code.strip().upper()
    sku_code = payload.sku_code.strip().upper()
    safety_qty = to_decimal6(payload.safety_stock_qty)
    reorder_qty = to_decimal6(payload.reorder_point_qty)
    initial_qty = to_decimal6(payload.initial_inbound_qty)
    now = utcnow()

    stmt = select(InventoryBalance).where(
        InventoryBalance.tenant_id == identity.tenant_id,
        InventoryBalance.warehouse_code == wh_code,
        InventoryBalance.sku_code == sku_code,
    )
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    bal = (await session.execute(stmt)).scalar_one_or_none()
    if bal is None:
        bal = InventoryBalance(
            tenant_id=identity.tenant_id,
            warehouse_code=wh_code,
            sku_code=sku_code,
            item_name=payload.item_name.strip() or sku_code,
            on_hand_qty=initial_qty,
            reserved_qty=ZERO6,
            safety_stock_qty=safety_qty,
            reorder_point_qty=reorder_qty,
            version=1,
            last_movement_at=now,
            updated_at=now,
        )
        session.add(bal)
        if initial_qty > ZERO6:
            session.add(
                InventoryLedger(
                    tenant_id=identity.tenant_id,
                    warehouse_code=wh_code,
                    sku_code=sku_code,
                    movement_type="INBOUND_RECEIPT",
                    qty_delta=initial_qty,
                    balance_after=initial_qty,
                    reference_type="INITIAL_STOCK",
                    reference_id=f"{wh_code}:{sku_code}",
                    actor_id=identity.user_id,
                    trace_id=identity.trace_id,
                    created_at=now,
                )
            )
            SCX_INVENTORY_MOVEMENTS_TOTAL.labels(movement_type="INBOUND_RECEIPT").inc()
    else:
        if payload.item_name.strip():
            bal.item_name = payload.item_name.strip()
        bal.safety_stock_qty = safety_qty
        bal.reorder_point_qty = reorder_qty
        bal.updated_at = now
        bal.version += 1

    await session.commit()
    await session.refresh(bal)
    return serialize_balance(bal)


async def apply_inbound_within_transaction(
    session: AsyncSession,
    identity: SCXIdentity,
    *,
    warehouse_code: str,
    sku_code: str,
    item_name: str,
    quantity: Decimal,
    reference_type: str,
    reference_id: str,
) -> InventoryBalance:
    """Credit inventory balance + append immutable ledger row inside an active transaction."""
    wh_code = warehouse_code.strip().upper()
    sku = sku_code.strip().upper()
    qty = to_decimal6(quantity)
    now = utcnow()

    stmt = select(InventoryBalance).where(
        InventoryBalance.tenant_id == identity.tenant_id,
        InventoryBalance.warehouse_code == wh_code,
        InventoryBalance.sku_code == sku,
    )
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    bal = (await session.execute(stmt)).scalar_one_or_none()
    if bal is None:
        bal = InventoryBalance(
            tenant_id=identity.tenant_id,
            warehouse_code=wh_code,
            sku_code=sku,
            item_name=item_name or sku,
            on_hand_qty=qty,
            reserved_qty=ZERO6,
            safety_stock_qty=ZERO6,
            reorder_point_qty=ZERO6,
            version=1,
            last_movement_at=now,
            updated_at=now,
        )
        session.add(bal)
    else:
        bal.on_hand_qty = to_decimal6(to_decimal6(bal.on_hand_qty) + qty)
        bal.version += 1
        bal.last_movement_at = now
        bal.updated_at = now

    session.add(
        InventoryLedger(
            tenant_id=identity.tenant_id,
            warehouse_code=wh_code,
            sku_code=sku,
            movement_type="INBOUND_RECEIPT",
            qty_delta=qty,
            balance_after=to_decimal6(bal.on_hand_qty),
            reference_type=reference_type,
            reference_id=reference_id,
            actor_id=identity.user_id,
            trace_id=identity.trace_id,
            created_at=now,
        )
    )
    SCX_INVENTORY_MOVEMENTS_TOTAL.labels(movement_type="INBOUND_RECEIPT").inc()
    return bal


async def execute_inventory_movement(
    session: AsyncSession,
    identity: SCXIdentity,
    payload: InventoryMovementRequest,
    *,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Execute real-time inventory movement with `SELECT ... FOR UPDATE` anti-oversell protection."""
    wh_code = payload.warehouse_code.strip().upper()
    sku_code = payload.sku_code.strip().upper()
    qty = to_decimal6(payload.quantity)

    coord = get_scx_coordinator()
    lease = None
    if coord.redis_url:
        lease = await coord.acquire_inventory_lock(
            tenant_id=identity.tenant_id,
            warehouse_code=wh_code,
            sku_code=sku_code,
            ttl_seconds=get_settings().DEFAULT_LEASE_TTL_SECONDS,
        )

    local_lock = _get_local_sku_lock(identity.tenant_id, wh_code, sku_code)
    try:
        async with local_lock:
            await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
            stmt = select(InventoryBalance).where(
                InventoryBalance.tenant_id == identity.tenant_id,
                InventoryBalance.warehouse_code == wh_code,
                InventoryBalance.sku_code == sku_code,
            )
            bind = session.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()

            bal = (await session.execute(stmt)).scalar_one_or_none()
            now = utcnow()

            if bal is None:
                if payload.movement_type in {"INBOUND_RECEIPT", "ADJUSTMENT"}:
                    bal = InventoryBalance(
                        tenant_id=identity.tenant_id,
                        warehouse_code=wh_code,
                        sku_code=sku_code,
                        item_name=sku_code,
                        on_hand_qty=ZERO6,
                        reserved_qty=ZERO6,
                        safety_stock_qty=ZERO6,
                        reorder_point_qty=ZERO6,
                        version=1,
                        last_movement_at=now,
                        updated_at=now,
                    )
                    session.add(bal)
                else:
                    raise NotFoundError(f"Inventory record not found for {wh_code}/{sku_code}")

            on_hand = to_decimal6(bal.on_hand_qty)
            reserved = to_decimal6(bal.reserved_qty)
            available = to_decimal6(on_hand - reserved)

            if payload.movement_type == "INBOUND_RECEIPT":
                new_on_hand = to_decimal6(on_hand + qty)
                qty_delta = qty
                bal.on_hand_qty = new_on_hand
            elif payload.movement_type == "OUTBOUND_DEDUCT":
                if available < qty or on_hand < qty:
                    raise ConflictError(
                        f"Insufficient available inventory for {wh_code}/{sku_code}: "
                        f"requested {qty:.6f}, available {available:.6f}",
                        code=SCXErrorCode.INSUFFICIENT_INVENTORY,
                        details={
                            "warehouse_code": wh_code,
                            "sku_code": sku_code,
                            "requested_qty": f"{qty:.6f}",
                            "available_qty": f"{available:.6f}",
                            "on_hand_qty": f"{on_hand:.6f}",
                        },
                    )
                new_on_hand = to_decimal6(on_hand - qty)
                qty_delta = to_decimal6(-qty)
                bal.on_hand_qty = new_on_hand
            elif payload.movement_type == "RESERVE":
                if available < qty:
                    raise ConflictError(
                        f"Insufficient available inventory to reserve for {wh_code}/{sku_code}: "
                        f"requested {qty:.6f}, available {available:.6f}",
                        code=SCXErrorCode.INSUFFICIENT_INVENTORY,
                    )
                bal.reserved_qty = to_decimal6(reserved + qty)
                new_on_hand = on_hand
                qty_delta = ZERO6
            elif payload.movement_type == "RELEASE":
                if reserved < qty:
                    raise ConflictError(
                        f"Cannot release {qty:.6f}; only {reserved:.6f} is reserved",
                        code=SCXErrorCode.INSUFFICIENT_INVENTORY,
                    )
                bal.reserved_qty = to_decimal6(reserved - qty)
                new_on_hand = on_hand
                qty_delta = ZERO6
            else:  # ADJUSTMENT (positive stock count adjustment)
                new_on_hand = to_decimal6(on_hand + qty)
                qty_delta = qty
                bal.on_hand_qty = new_on_hand

            bal.version += 1
            bal.last_movement_at = now
            bal.updated_at = now

            ledger = InventoryLedger(
                tenant_id=identity.tenant_id,
                warehouse_code=wh_code,
                sku_code=sku_code,
                movement_type=payload.movement_type,
                qty_delta=qty_delta,
                balance_after=new_on_hand,
                reference_type=payload.reference_type.strip().upper(),
                reference_id=payload.reference_id.strip(),
                idempotency_key=idempotency_key,
                actor_id=identity.user_id,
                trace_id=identity.trace_id,
                created_at=now,
            )
            session.add(ledger)
            SCX_INVENTORY_MOVEMENTS_TOTAL.labels(movement_type=payload.movement_type).inc()

            await session.commit()
            await session.refresh(bal)
            await session.refresh(ledger)
            return {"balance": serialize_balance(bal), "ledger_entry": serialize_ledger(ledger)}
    finally:
        if lease is not None:
            await coord.release_lease(lease)


async def list_inventory_balances(
    session: AsyncSession,
    identity: SCXIdentity,
    *,
    warehouse_code: str | None = None,
    sku_code: str | None = None,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(InventoryBalance)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(InventoryBalance.tenant_id == identity.tenant_id)
    if warehouse_code:
        stmt = stmt.where(InventoryBalance.warehouse_code == warehouse_code.strip().upper())
    if sku_code:
        stmt = stmt.where(InventoryBalance.sku_code == sku_code.strip().upper())
    rows = (await session.execute(stmt.order_by(InventoryBalance.warehouse_code.asc(), InventoryBalance.sku_code.asc()))).scalars().all()
    return [serialize_balance(b) for b in rows]


async def list_inventory_ledger(
    session: AsyncSession,
    identity: SCXIdentity,
    *,
    warehouse_code: str | None = None,
    sku_code: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(InventoryLedger)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(InventoryLedger.tenant_id == identity.tenant_id)
    if warehouse_code:
        stmt = stmt.where(InventoryLedger.warehouse_code == warehouse_code.strip().upper())
    if sku_code:
        stmt = stmt.where(InventoryLedger.sku_code == sku_code.strip().upper())
    rows = (
        await session.execute(stmt.order_by(InventoryLedger.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_ledger(r) for r in rows]


async def scan_inventory_alerts(
    session: AsyncSession,
    identity: SCXIdentity,
    payload: AlertScanRequest,
) -> dict[str, Any]:
    """Detect STOCKOUT, BELOW_SAFETY_STOCK, and SLOW_MOVING inventory alerts."""
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    slow_days = payload.slow_moving_days or get_settings().SLOW_MOVING_DAYS_THRESHOLD
    now = utcnow()

    stmt = select(InventoryBalance).where(InventoryBalance.tenant_id == identity.tenant_id)
    if payload.warehouse_code:
        stmt = stmt.where(InventoryBalance.warehouse_code == payload.warehouse_code.strip().upper())
    balances = (await session.execute(stmt)).scalars().all()

    open_alerts = (
        await session.execute(
            select(InventoryAlert).where(
                InventoryAlert.tenant_id == identity.tenant_id,
                InventoryAlert.status == "OPEN",
            )
        )
    ).scalars().all()
    existing_open_keys = {(a.warehouse_code, a.sku_code, a.alert_type) for a in open_alerts}

    created: list[InventoryAlert] = []
    for bal in balances:
        on_hand = to_decimal6(bal.on_hand_qty)
        safety = to_decimal6(bal.safety_stock_qty)
        last_mv = bal.last_movement_at
        if last_mv.tzinfo is None:
            last_mv = last_mv.replace(tzinfo=timezone.utc)
        days_idle = max(0, int((now - last_mv).total_seconds() // 86400))

        candidates: list[tuple[str, str, Decimal, str]] = []
        if on_hand <= ZERO6:
            candidates.append(
                (
                    "STOCKOUT",
                    "CRITICAL",
                    safety,
                    f"SKU {bal.sku_code} in {bal.warehouse_code} is out of stock (on_hand={on_hand:.6f})",
                )
            )
        elif safety > ZERO6 and on_hand < safety:
            candidates.append(
                (
                    "BELOW_SAFETY_STOCK",
                    "WARNING",
                    safety,
                    f"SKU {bal.sku_code} in {bal.warehouse_code} is below safety stock ({on_hand:.6f} < {safety:.6f})",
                )
            )

        if on_hand > ZERO6 and days_idle >= slow_days:
            candidates.append(
                (
                    "SLOW_MOVING",
                    "INFO",
                    ZERO6,
                    f"SKU {bal.sku_code} in {bal.warehouse_code} has been stagnant for {days_idle} days (on_hand={on_hand:.6f})",
                )
            )

        for alert_type, severity, threshold_qty, msg in candidates:
            key = (bal.warehouse_code, bal.sku_code, alert_type)
            if key in existing_open_keys:
                continue
            alert = InventoryAlert(
                tenant_id=identity.tenant_id,
                warehouse_code=bal.warehouse_code,
                sku_code=bal.sku_code,
                alert_type=alert_type,
                severity=severity,
                current_qty=on_hand,
                threshold_qty=threshold_qty,
                days_since_movement=days_idle,
                status="OPEN",
                message=msg,
                detected_at=now,
            )
            session.add(alert)
            created.append(alert)
            existing_open_keys.add(key)
            SCX_ALERTS_DETECTED_TOTAL.labels(alert_type=alert_type, severity=severity).inc()

    await session.commit()
    for a in created:
        await session.refresh(a)

    return {
        "scanned_balances": len(balances),
        "new_alerts_count": len(created),
        "new_alerts": [serialize_alert(a) for a in created],
    }


async def list_alerts(
    session: AsyncSession,
    identity: SCXIdentity,
    *,
    status: str | None = None,
    alert_type: str | None = None,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(InventoryAlert)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(InventoryAlert.tenant_id == identity.tenant_id)
    if status:
        stmt = stmt.where(InventoryAlert.status == status.strip().upper())
    if alert_type:
        stmt = stmt.where(InventoryAlert.alert_type == alert_type.strip().upper())
    rows = (await session.execute(stmt.order_by(InventoryAlert.detected_at.desc()))).scalars().all()
    return [serialize_alert(a) for a in rows]


async def update_alert_status(
    session: AsyncSession,
    identity: SCXIdentity,
    alert_id: UUID,
    payload: AlertStatusUpdateRequest,
) -> dict[str, Any]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    row = (
        await session.execute(
            select(InventoryAlert).where(InventoryAlert.tenant_id == identity.tenant_id, InventoryAlert.id == alert_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"Inventory alert {alert_id} not found")
    row.status = payload.status
    if payload.status == "RESOLVED":
        row.resolved_at = utcnow()
    await session.commit()
    await session.refresh(row)
    return serialize_alert(row)
