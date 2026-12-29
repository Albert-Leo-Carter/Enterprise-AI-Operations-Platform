"""Router for Domain 1: Suppliers & Master Data Governance (`/api/v1/scx/suppliers`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import SCXIdentity, require_permission
from app.schemas.suppliers import (
    SupplierCreateRequest,
    SupplierQualificationUpdateRequest,
    SupplierStatusTransitionRequest,
)
from app.services import supplier_service

router = APIRouter(prefix="/api/v1/scx/suppliers", tags=["SupplyChainX Suppliers"])


def _envelope(request: Request, data):
    return {"code": "OK", "message": "success", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("", status_code=201)
async def create_supplier(
    request: Request,
    payload: SupplierCreateRequest,
    identity: SCXIdentity = Depends(require_permission("scx:supplier:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await supplier_service.create_supplier(session, identity, payload)
    return _envelope(request, data)


@router.get("")
async def list_suppliers(
    request: Request,
    status: str | None = Query(default=None),
    risk_tier: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: SCXIdentity = Depends(require_permission("scx:supplier:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await supplier_service.list_suppliers(session, identity, status=status, risk_tier=risk_tier, limit=limit)
    return _envelope(request, data)


@router.get("/{supplier_id}")
async def get_supplier(
    request: Request,
    supplier_id: UUID,
    identity: SCXIdentity = Depends(require_permission("scx:supplier:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await supplier_service.get_supplier(session, identity, supplier_id)
    return _envelope(request, data)


@router.patch("/{supplier_id}/qualification")
async def update_supplier_qualification(
    request: Request,
    supplier_id: UUID,
    payload: SupplierQualificationUpdateRequest,
    identity: SCXIdentity = Depends(require_permission("scx:supplier:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await supplier_service.update_supplier_qualification(session, identity, supplier_id, payload)
    return _envelope(request, data)


@router.post("/{supplier_id}/status")
async def transition_supplier_status(
    request: Request,
    supplier_id: UUID,
    payload: SupplierStatusTransitionRequest,
    identity: SCXIdentity = Depends(require_permission("scx:supplier:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await supplier_service.transition_supplier_status(session, identity, supplier_id, payload)
    return _envelope(request, data)
