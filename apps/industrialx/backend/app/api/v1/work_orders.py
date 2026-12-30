"""API routes for Domain 3: Predictive Maintenance Work Orders (`/api/v1/indx/work-orders`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import INDXIdentity, require_permission
from app.schemas.work_orders import (
    CompletionReceiptAttachRequest,
    SparePartItemRequest,
    WorkOrderApprovalDecisionRequest,
    WorkOrderCloseRequest,
    WorkOrderCreateRequest,
)
from app.services.work_order_service import (
    add_spare_part,
    attach_completion_receipt,
    close_work_order,
    create_work_order,
    decide_work_order_approval,
    get_work_order,
    list_work_orders,
    start_work_order,
    submit_work_order,
)

router = APIRouter(prefix="/api/v1/indx/work-orders", tags=["IndustrialX Work Orders"])


@router.post("", status_code=201)
async def api_create_work_order(
    payload: WorkOrderCreateRequest,
    identity: INDXIdentity = Depends(require_permission("indx:workorder:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await create_work_order(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("")
async def api_list_work_orders(
    status: str | None = Query(default=None),
    equipment_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: INDXIdentity = Depends(require_permission("indx:workorder:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    items = await list_work_orders(session, identity, status=status, equipment_id=equipment_id, limit=limit)
    return {"code": "OK", "data": {"items": items, "count": len(items)}, "trace_id": identity.trace_id}


@router.get("/{work_order_id}")
async def api_get_work_order(
    work_order_id: UUID,
    identity: INDXIdentity = Depends(require_permission("indx:workorder:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await get_work_order(session, identity, work_order_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{work_order_id}/spare-parts", status_code=201)
async def api_add_spare_part(
    work_order_id: UUID,
    payload: SparePartItemRequest,
    identity: INDXIdentity = Depends(require_permission("indx:workorder:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await add_spare_part(session, identity, work_order_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{work_order_id}/submit")
async def api_submit_work_order(
    work_order_id: UUID,
    identity: INDXIdentity = Depends(require_permission("indx:workorder:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await submit_work_order(session, identity, work_order_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{work_order_id}/approval-decision")
async def api_decide_work_order_approval(
    work_order_id: UUID,
    payload: WorkOrderApprovalDecisionRequest,
    identity: INDXIdentity = Depends(require_permission("indx:workorder:approve")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await decide_work_order_approval(session, identity, work_order_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{work_order_id}/start")
async def api_start_work_order(
    work_order_id: UUID,
    identity: INDXIdentity = Depends(require_permission("indx:workorder:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await start_work_order(session, identity, work_order_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{work_order_id}/attach-completion-receipt")
async def api_attach_completion_receipt(
    work_order_id: UUID,
    payload: CompletionReceiptAttachRequest,
    identity: INDXIdentity = Depends(require_permission("indx:workorder:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await attach_completion_receipt(session, identity, work_order_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{work_order_id}/close")
async def api_close_work_order(
    work_order_id: UUID,
    payload: WorkOrderCloseRequest,
    identity: INDXIdentity = Depends(require_permission("indx:workorder:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await close_work_order(session, identity, work_order_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
