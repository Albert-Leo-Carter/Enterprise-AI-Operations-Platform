"""API v1 Router: Asset Disposals & Retirement (`/api/v1/assetx/disposals`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import AssetXIdentity, require_permission
from app.schemas.disposals import (
    DisposalApprovalDecisionRequest,
    DisposalCompleteRequest,
    DisposalCreateRequest,
    DisposalReceiptRequest,
)
from app.services import disposal_service

router = APIRouter(prefix="/api/v1/assetx/disposals", tags=["Disposals"])


@router.post("", status_code=201)
async def create_disposal(
    payload: DisposalCreateRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:disposal:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await disposal_service.create_disposal(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("")
async def list_disposals(
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: AssetXIdentity = Depends(require_permission("assetx:disposal:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await disposal_service.list_disposals(session, identity, status=status, limit=limit)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("/{disposal_id}")
async def get_disposal(
    disposal_id: UUID,
    identity: AssetXIdentity = Depends(require_permission("assetx:disposal:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await disposal_service.get_disposal(session, identity, disposal_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{disposal_id}/submit")
async def submit_disposal(
    disposal_id: UUID,
    identity: AssetXIdentity = Depends(require_permission("assetx:disposal:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await disposal_service.submit_disposal(session, identity, disposal_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{disposal_id}/approval-decision")
async def decide_disposal_approval(
    disposal_id: UUID,
    payload: DisposalApprovalDecisionRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:disposal:approve")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await disposal_service.decide_disposal_approval(session, identity, disposal_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{disposal_id}/disposal-receipt")
async def attach_disposal_receipt(
    disposal_id: UUID,
    payload: DisposalReceiptRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:disposal:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await disposal_service.attach_disposal_receipt(session, identity, disposal_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{disposal_id}/complete")
async def complete_disposal(
    disposal_id: UUID,
    payload: DisposalCompleteRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:disposal:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await disposal_service.complete_disposal(session, identity, disposal_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
