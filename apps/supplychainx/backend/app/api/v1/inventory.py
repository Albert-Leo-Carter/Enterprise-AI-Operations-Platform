"""Router for Domain 3: Multi-Warehouse Inventory & Safety Stock / Slow-Moving Alerts."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import SCXIdentity, require_permission
from app.schemas.inventory import (
    AlertScanRequest,
    AlertStatusUpdateRequest,
    InventoryMovementRequest,
    InventoryUpsertThresholdRequest,
    WarehouseCreateRequest,
)
from app.services import inventory_service

router = APIRouter(prefix="/api/v1/scx", tags=["SupplyChainX Inventory & Alerts"])


def _envelope(request: Request, data):
    return {"code": "OK", "message": "success", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/inventory/warehouses", status_code=201)
async def create_warehouse(
    request: Request,
    payload: WarehouseCreateRequest,
    identity: SCXIdentity = Depends(require_permission("scx:inventory:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.create_warehouse(session, identity, payload)
    return _envelope(request, data)


@router.get("/inventory/warehouses")
async def list_warehouses(
    request: Request,
    identity: SCXIdentity = Depends(require_permission("scx:inventory:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.list_warehouses(session, identity)
    return _envelope(request, data)


@router.post("/inventory/thresholds", status_code=201)
async def upsert_inventory_threshold(
    request: Request,
    payload: InventoryUpsertThresholdRequest,
    identity: SCXIdentity = Depends(require_permission("scx:inventory:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.upsert_inventory_threshold(session, identity, payload)
    return _envelope(request, data)


@router.post("/inventory/movements", status_code=201)
async def execute_inventory_movement(
    request: Request,
    payload: InventoryMovementRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: SCXIdentity = Depends(require_permission("scx:inventory:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.execute_inventory_movement(
        session, identity, payload, idempotency_key=idempotency_key
    )
    return _envelope(request, data)


@router.get("/inventory")
async def list_inventory_balances(
    request: Request,
    warehouse_code: str | None = Query(default=None),
    sku_code: str | None = Query(default=None),
    identity: SCXIdentity = Depends(require_permission("scx:inventory:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.list_inventory_balances(
        session, identity, warehouse_code=warehouse_code, sku_code=sku_code
    )
    return _envelope(request, data)


@router.get("/inventory/ledger")
async def list_inventory_ledger(
    request: Request,
    warehouse_code: str | None = Query(default=None),
    sku_code: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: SCXIdentity = Depends(require_permission("scx:inventory:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.list_inventory_ledger(
        session, identity, warehouse_code=warehouse_code, sku_code=sku_code, limit=limit
    )
    return _envelope(request, data)


@router.post("/alerts/scan", status_code=201)
async def scan_inventory_alerts(
    request: Request,
    payload: AlertScanRequest,
    identity: SCXIdentity = Depends(require_permission("scx:alert:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.scan_inventory_alerts(session, identity, payload)
    return _envelope(request, data)


@router.get("/alerts")
async def list_alerts(
    request: Request,
    status: str | None = Query(default=None),
    alert_type: str | None = Query(default=None),
    identity: SCXIdentity = Depends(require_permission("scx:alert:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.list_alerts(session, identity, status=status, alert_type=alert_type)
    return _envelope(request, data)


@router.patch("/alerts/{alert_id}")
async def update_alert_status(
    request: Request,
    alert_id: UUID,
    payload: AlertStatusUpdateRequest,
    identity: SCXIdentity = Depends(require_permission("scx:alert:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await inventory_service.update_alert_status(session, identity, alert_id, payload)
    return _envelope(request, data)
