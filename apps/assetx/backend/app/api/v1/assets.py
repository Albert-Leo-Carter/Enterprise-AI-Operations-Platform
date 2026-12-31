"""API v1 Router: Fixed & Intangible Asset Lifecycle Ledger (`/api/v1/assetx/assets`)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import AssetXIdentity, require_permission
from app.schemas.assets import AssetAssignRequest, AssetCreateRequest, AssetTransitionRequest
from app.services import asset_service

router = APIRouter(prefix="/api/v1/assetx/assets", tags=["Assets"])


@router.post("", status_code=201)
async def create_asset(
    payload: AssetCreateRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:asset:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await asset_service.create_asset(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("")
async def list_assets(
    status: str | None = Query(default=None),
    asset_type: str | None = Query(default=None),
    department_code: str | None = Query(default=None),
    currency: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: AssetXIdentity = Depends(require_permission("assetx:asset:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await asset_service.list_assets(
        session,
        identity,
        status=status,
        asset_type=asset_type,
        department_code=department_code,
        currency=currency,
        limit=limit,
    )
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("/{asset_id}")
async def get_asset(
    asset_id: UUID,
    identity: AssetXIdentity = Depends(require_permission("assetx:asset:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await asset_service.get_asset(session, identity, asset_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{asset_id}/transition")
async def transition_asset(
    asset_id: UUID,
    payload: AssetTransitionRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:asset:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await asset_service.transition_asset(session, identity, asset_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.post("/{asset_id}/assign", status_code=201)
async def assign_asset(
    asset_id: UUID,
    payload: AssetAssignRequest,
    identity: AssetXIdentity = Depends(require_permission("assetx:asset:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await asset_service.assign_asset(session, identity, asset_id, payload)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}


@router.get("/{asset_id}/assignments")
async def list_asset_assignments(
    asset_id: UUID,
    identity: AssetXIdentity = Depends(require_permission("assetx:asset:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await asset_service.list_asset_assignments(session, identity, asset_id)
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
