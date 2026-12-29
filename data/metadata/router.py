"""FastAPI router for `data/metadata/` (`/api/v1/data/metadata/*`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import DataIdentity, require_permission
from metadata import service
from metadata.schemas import AssetCreateRequest, AssetUpdateRequest

router = APIRouter(prefix="/api/v1/data/metadata", tags=["Unified Metadata"])


@router.post("/assets")
async def create_asset(
    req: AssetCreateRequest,
    identity: DataIdentity = Depends(require_permission("data:metadata:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.create_asset(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/assets")
async def search_assets(
    keyword: str | None = Query(default=None),
    domain: str | None = Query(default=None),
    pii_level: str | None = Query(default=None),
    business_owner: str | None = Query(default=None),
    identity: DataIdentity = Depends(require_permission("data:metadata:read")),
    session: AsyncSession = Depends(get_db_session),
):
    items = await service.search_assets(
        session,
        identity,
        keyword=keyword,
        domain=domain,
        pii_level=pii_level,
        business_owner=business_owner,
    )
    return {"code": "OK", "data": [i.model_dump(mode="json") for i in items], "trace_id": identity.trace_id}


@router.get("/assets/{asset_id}")
async def get_asset(
    asset_id: UUID,
    identity: DataIdentity = Depends(require_permission("data:metadata:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.get_asset(session, identity, asset_id)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.put("/assets/{asset_id}")
async def update_asset(
    asset_id: UUID,
    req: AssetUpdateRequest,
    identity: DataIdentity = Depends(require_permission("data:metadata:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.update_asset(session, identity, asset_id, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/assets/{asset_id}/versions")
async def list_asset_versions(
    asset_id: UUID,
    identity: DataIdentity = Depends(require_permission("data:metadata:read")),
    session: AsyncSession = Depends(get_db_session),
):
    items = await service.list_asset_versions(session, identity, asset_id)
    return {"code": "OK", "data": [i.model_dump(mode="json") for i in items], "trace_id": identity.trace_id}
