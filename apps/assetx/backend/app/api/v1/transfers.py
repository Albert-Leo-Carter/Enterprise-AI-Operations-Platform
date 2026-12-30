"""API v1 Router: Cross-Department Asset Transfers (`/api/v1/assetx/transfers`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import AssetXIdentity, require_permission
from app.schemas.transfers import (
    HandoverReceiptRequest,
    TransferApprovalDecisionRequest,
    TransferCompleteRequest,
    TransferCreateRequest,
)
from app.services import transfer_service

router = APIRouter(prefix="/api/v1/assetx/transfers", tags=["Transfers"])


@router.post("", status_code=201)
async def create_transfer(
    payload: TransferCreateRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:transfer:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await transfer_service.create_transfer(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("")
async def list_transfers(
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: AssetXIdentity = Depends(require_permission("assetx:transfer:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await transfer_service.list_transfers(session, identity, status=status, limit=limit)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("/{transfer_id}")
async def get_transfer(
    transfer_id: UUID,
    identity: AssetXIdentity = Depends(require_permission("assetx:transfer:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await transfer_service.get_transfer(session, identity, transfer_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{transfer_id}/submit")
async def submit_transfer(
    transfer_id: UUID,
    identity: AssetXIdentity = Depends(require_permission("assetx:transfer:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await transfer_service.submit_transfer(session, identity, transfer_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{transfer_id}/approval-decision")
async def decide_transfer_approval(
    transfer_id: UUID,
    payload: TransferApprovalDecisionRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:transfer:approve")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await transfer_service.decide_transfer_approval(session, identity, transfer_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{transfer_id}/handover-receipt")
async def attach_transfer_handover_receipt(
    transfer_id: UUID,
    payload: HandoverReceiptRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:transfer:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await transfer_service.attach_transfer_handover_receipt(session, identity, transfer_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{transfer_id}/complete")
async def complete_transfer(
    transfer_id: UUID,
    payload: TransferCompleteRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:transfer:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await transfer_service.complete_transfer(session, identity, transfer_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
