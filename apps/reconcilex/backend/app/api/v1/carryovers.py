from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.tenant import TenantContext
from app.models.reconciliation import ReconciliationJob
from app.schemas.carryover import (
    CarryoverReopenRequest,
    CarryoverSummaryResponse,
    CrossPeriodCarryoverResponse,
)
from app.schemas.common import ApiResponse, PaginatedData
from app.services import carryover_service

router = APIRouter(prefix="/carryovers", tags=["Cross-Period Rollovers"])


@router.get("", response_model=ApiResponse[PaginatedData[CrossPeriodCarryoverResponse]])
async def list_carryovers_endpoint(
    request: Request,
    status: str | None = Query(default=None),
    rule_id: UUID | None = Query(default=None),
    business_key: str | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[CrossPeriodCarryoverResponse]]:
    items, total = await carryover_service.list_carryovers(
        session,
        tenant_id=ctx.tenant_id,
        status=status,
        rule_id=rule_id,
        business_key=business_key,
        overdue_only=overdue_only,
        page=page,
        page_size=page_size,
    )
    settled_job_ids = {i.settled_job_id for i in items if i.settled_job_id is not None}
    job_biz_dates: dict[UUID, object] = {}
    if settled_job_ids:
        rows = (
            await session.execute(
                select(ReconciliationJob.id, ReconciliationJob.biz_date_end).where(
                    ReconciliationJob.tenant_id == ctx.tenant_id,
                    ReconciliationJob.id.in_(settled_job_ids),
                )
            )
        ).all()
        job_biz_dates = {jid: bdate for jid, bdate in rows}

    serialized: list[CrossPeriodCarryoverResponse] = []
    for item in items:
        dto = CrossPeriodCarryoverResponse.model_validate(item)
        if item.settled_job_id is not None and item.settled_job_id in job_biz_dates:
            dto = dto.model_copy(update={"settled_biz_date": job_biz_dates[item.settled_job_id]})
        serialized.append(dto)

    return ApiResponse(
        data=PaginatedData(
            items=serialized,
            total=total,
            page=page,
            page_size=page_size,
        ),
        trace_id=request.state.trace_id,
    )


@router.get("/summary", response_model=ApiResponse[CarryoverSummaryResponse])
async def summarize_carryovers_endpoint(
    request: Request,
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[CarryoverSummaryResponse]:
    summary = await carryover_service.summarize_carryovers(session, tenant_id=ctx.tenant_id)
    return ApiResponse(data=summary, trace_id=request.state.trace_id)


@router.post("/{carryover_id}/reopen", response_model=ApiResponse[CrossPeriodCarryoverResponse])
async def reopen_carryover_endpoint(
    request: Request,
    carryover_id: UUID,
    payload: CarryoverReopenRequest,
    ctx: TenantContext = Depends(require_perm("resolution:propose")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[CrossPeriodCarryoverResponse]:
    co = await carryover_service.reopen_carryover_to_exception(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        carryover_id=carryover_id,
        reason=payload.reason,
    )
    return ApiResponse(data=CrossPeriodCarryoverResponse.model_validate(co), trace_id=request.state.trace_id)
