from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.tenant import TenantContext
from app.schemas.analytics import AnalyticsOverviewResponse
from app.schemas.common import ApiResponse
from app.services.analytics_service import get_analytics_repository

router = APIRouter(prefix="/analytics", tags=["Analytics & Reporting"])


@router.get("/overview", response_model=ApiResponse[AnalyticsOverviewResponse])
async def analytics_overview_endpoint(
    request: Request,
    days: int = Query(default=30, ge=7, le=90),
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[AnalyticsOverviewResponse]:
    perms = set(ctx.permissions)
    include_approvals = (
        "approval:approve_l1" in perms
        or "approval:approve_l2" in perms
        or "audit_log:read" in perms
    )
    repo = get_analytics_repository()
    overview = await repo.get_overview(
        session,
        tenant_id=ctx.tenant_id,
        window_days=days,
        include_approvals=include_approvals,
    )
    return ApiResponse(data=overview, trace_id=request.state.trace_id)
