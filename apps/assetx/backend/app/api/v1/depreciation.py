"""API v1 Router: Deterministic Depreciation Engine (`/api/v1/assetx/depreciation`)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import AssetXIdentity, require_permission
from app.schemas.depreciation import DepreciationRunRequest
from app.services import depreciation_service

router = APIRouter(prefix="/api/v1/assetx/depreciation", tags=["Depreciation"])


@router.post("/run")
async def run_depreciation(
    payload: DepreciationRunRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: AssetXIdentity = Depends(require_permission("assetx:depreciation:run")),
    session: AsyncSession = Depends(get_db_session),
) -> JSONResponse:
    status_code, data = await depreciation_service.run_monthly_depreciation(
        session,
        identity,
        payload,
        header_idempotency_key=idempotency_key,
    )
    return JSONResponse(
        status_code=status_code,
        content={"code": "OK", "data": data, "trace_id": identity.trace_id},
    )


@router.get("/entries")
async def list_depreciation_entries(
    fiscal_period: str | None = Query(default=None),
    currency: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    identity: AssetXIdentity = Depends(require_permission("assetx:depreciation:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    data = await depreciation_service.list_depreciation_entries(
        session,
        identity,
        fiscal_period=fiscal_period,
        currency=currency,
        limit=limit,
    )
    return {"code": "OK", "data": data, "trace_id": identity.trace_id}
