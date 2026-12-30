"""API v1 Router: Physical Inventory Counts & Discrepancies (`/api/v1/assetx/inventories`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import AssetXIdentity, require_permission
from app.schemas.inventories import InventoryCountCreateRequest
from app.services import inventory_service

router = APIRouter(prefix="/api/v1/assetx/inventories", tags=["Inventories"])


@router.post("", status_code=201)
async def create_inventory_count(
    payload: InventoryCountCreateRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:inventory:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await inventory_service.create_inventory_count(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("")
async def list_inventory_counts(
    fiscal_period: str | None = Query(default=None),
    discrepancy_type: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: AssetXIdentity = Depends(require_permission("assetx:inventory:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await inventory_service.list_inventory_counts(
        session,
        identity,
        fiscal_period=fiscal_period,
        discrepancy_type=discrepancy_type,
        limit=limit,
    )
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{count_id}/reconcile")
async def reconcile_inventory_count(
    count_id: UUID,
    identity: AssetXIdentity = Depends(require_permission("assetx:inventory:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await inventory_service.reconcile_inventory_count(session, identity, count_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
