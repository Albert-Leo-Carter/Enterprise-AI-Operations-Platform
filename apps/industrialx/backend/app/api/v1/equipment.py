"""API routes for Domain 1: Production Lines & Equipment Asset Ledger (`/api/v1/indx/equipment`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import INDXIdentity, require_permission
from app.schemas.equipment import (
    EquipmentCreateRequest,
    EquipmentTransitionRequest,
    ProductionLineCreateRequest,
)
from app.services.equipment_service import (
    create_equipment,
    create_production_line,
    get_equipment,
    list_equipment,
    list_production_lines,
    transition_equipment_status,
)

router = APIRouter(prefix="/api/v1/indx/equipment", tags=["IndustrialX Equipment"])


@router.post("/lines", status_code=201)
async def api_create_production_line(
    payload: ProductionLineCreateRequest,
    identity: INDXIdentity = Depends(require_permission("indx:equipment:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await create_production_line(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("/lines")
async def api_list_production_lines(
    limit: int = Query(default=100, ge=1, le=500),
    identity: INDXIdentity = Depends(require_permission("indx:equipment:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await list_production_lines(session, identity, limit=limit)
    return {"code": "OK", "data": {"items": items, "count": len(items)}, "trace_id": identity.trace_id}


@router.post("", status_code=201)
async def api_create_equipment(
    payload: EquipmentCreateRequest,
    identity: INDXIdentity = Depends(require_permission("indx:equipment:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await create_equipment(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("")
async def api_list_equipment(
    status: str | None = Query(default=None),
    line_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: INDXIdentity = Depends(require_permission("indx:equipment:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await list_equipment(session, identity, status=status, line_id=line_id, limit=limit)
    return {"code": "OK", "data": {"items": items, "count": len(items)}, "trace_id": identity.trace_id}


@router.get("/{equipment_id}")
async def api_get_equipment(
    equipment_id: UUID,
    identity: INDXIdentity = Depends(require_permission("indx:equipment:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await get_equipment(session, identity, equipment_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{equipment_id}/transition")
async def api_transition_equipment(
    equipment_id: UUID,
    payload: EquipmentTransitionRequest,
    identity: INDXIdentity = Depends(require_permission("indx:equipment:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await transition_equipment_status(session, identity, equipment_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
