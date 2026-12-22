from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.rls import IdentityContext
from app.domains import personnel_change_service
from app.schemas.common import ApiResponse
from app.schemas.iam import (
    CreatePersonnelChangeRequest,
    PersonnelChangeSummary,
    ReviewPersonnelChangeRequest,
)

router = APIRouter(prefix="/personnel-changes", tags=["Group HQ <-> Subsidiary Personnel Changes"])


@router.get("", response_model=ApiResponse[list[PersonnelChangeSummary]])
async def list_personnel_changes_endpoint(
    request: Request,
    status: str | None = Query(default=None),
    ctx: IdentityContext = Depends(require_perm("iam:personnel_change:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[PersonnelChangeSummary]]:
    data = await personnel_change_service.list_personnel_change_requests(
        session, ctx=ctx, status=status
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("", response_model=ApiResponse[PersonnelChangeSummary])
async def submit_personnel_change_endpoint(
    request: Request,
    payload: CreatePersonnelChangeRequest,
    ctx: IdentityContext = Depends(require_perm("iam:personnel_change:submit")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PersonnelChangeSummary]:
    data = await personnel_change_service.submit_personnel_change_request(
        session, ctx=ctx, payload=payload
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/{request_id}/review", response_model=ApiResponse[PersonnelChangeSummary])
async def review_personnel_change_endpoint(
    request: Request,
    request_id: UUID,
    payload: ReviewPersonnelChangeRequest,
    ctx: IdentityContext = Depends(require_perm("iam:personnel_change:approve")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PersonnelChangeSummary]:
    data = await personnel_change_service.review_personnel_change_request(
        session, ctx=ctx, request_id=request_id, payload=payload
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)
