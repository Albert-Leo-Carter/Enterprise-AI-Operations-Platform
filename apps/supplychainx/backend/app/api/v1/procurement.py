"""Router for Domain 2: Purchase Orders & 3-Way Match Receipts (`/api/v1/scx/purchase-orders`, `/api/v1/scx/receipts`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import SCXIdentity, require_permission
from app.schemas.procurement import (
    PurchaseOrderApprovalDecisionRequest,
    PurchaseOrderCreateRequest,
    ReceiptCreateRequest,
)
from app.services import procurement_service

router = APIRouter(prefix="/api/v1/scx", tags=["SupplyChainX Procurement & Receipts"])


def _envelope(request: Request, data):
    return {"code": "OK", "message": "success", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/purchase-orders", status_code=201)
async def create_purchase_order(
    request: Request,
    payload: PurchaseOrderCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: SCXIdentity = Depends(require_permission("scx:po:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await procurement_service.create_purchase_order(
        session, identity, payload, idempotency_key_header=idempotency_key
    )
    return _envelope(request, data)


@router.get("/purchase-orders")
async def list_purchase_orders(
    request: Request,
    status: str | None = Query(default=None),
    currency: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: SCXIdentity = Depends(require_permission("scx:po:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await procurement_service.list_purchase_orders(
        session, identity, status=status, currency=currency, limit=limit
    )
    return _envelope(request, data)


@router.get("/purchase-orders/{po_id}")
async def get_purchase_order(
    request: Request,
    po_id: UUID,
    identity: SCXIdentity = Depends(require_permission("scx:po:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await procurement_service.get_purchase_order(session, identity, po_id)
    return _envelope(request, data)


@router.post("/purchase-orders/{po_id}/submit")
async def submit_purchase_order(
    request: Request,
    po_id: UUID,
    identity: SCXIdentity = Depends(require_permission("scx:po:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await procurement_service.submit_purchase_order(session, identity, po_id)
    return _envelope(request, data)


@router.post("/purchase-orders/{po_id}/approval-decision")
async def decide_purchase_order_approval(
    request: Request,
    po_id: UUID,
    payload: PurchaseOrderApprovalDecisionRequest,
    identity: SCXIdentity = Depends(require_permission("scx:po:approve")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await procurement_service.decide_purchase_order_approval(session, identity, po_id, payload)
    return _envelope(request, data)


@router.post("/receipts", status_code=201)
async def create_receipt(
    request: Request,
    payload: ReceiptCreateRequest,
    identity: SCXIdentity = Depends(require_permission("scx:receipt:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await procurement_service.create_receipt_with_three_way_match(session, identity, payload)
    return _envelope(request, data)


@router.get("/receipts")
async def list_receipts(
    request: Request,
    po_id: UUID | None = Query(default=None),
    match_status: str | None = Query(default=None),
    identity: SCXIdentity = Depends(require_permission("scx:receipt:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await procurement_service.list_receipts(session, identity, po_id=po_id, match_status=match_status)
    return _envelope(request, data)
