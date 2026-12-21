from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_context, get_tenant_db
from app.core.exceptions import ForbiddenError
from app.core.tenant import TenantContext
from app.schemas.batch_ops import BatchResolutionResponse
from app.schemas.common import ApiResponse
from app.schemas.exception import ApprovalDecisionRequest, ExceptionResolutionResponse
from app.services import batch_ops_service, exception_service

router = APIRouter(prefix="/approvals", tags=["Tiered Approvals & SoD"])


def _require_any_approver(ctx: TenantContext) -> None:
    if "approval:approve_l1" not in ctx.permissions and "approval:approve_l2" not in ctx.permissions:
        raise ForbiddenError("Missing approver permission (approval:approve_l1 or approval:approve_l2)")


def _require_approval_viewer(ctx: TenantContext) -> None:
    if (
        "approval:approve_l1" not in ctx.permissions
        and "approval:approve_l2" not in ctx.permissions
        and "audit_log:read" not in ctx.permissions
    ):
        raise ForbiddenError(
            "Missing approval queue read permission (approval:approve_l1, approval:approve_l2, or audit_log:read)"
        )


@router.get("/pending", response_model=ApiResponse[list[ExceptionResolutionResponse]])
async def list_pending_approvals_endpoint(
    request: Request,
    ctx: TenantContext = Depends(get_current_context),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[ExceptionResolutionResponse]]:
    _require_approval_viewer(ctx)
    items = await exception_service.list_pending_approvals(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        permissions=set(ctx.permissions),
    )
    return ApiResponse(data=items, trace_id=request.state.trace_id)


@router.post("/{resolution_id}/decision", response_model=ApiResponse[ExceptionResolutionResponse])
async def decide_approval_endpoint(
    request: Request,
    resolution_id: UUID,
    payload: ApprovalDecisionRequest,
    ctx: TenantContext = Depends(get_current_context),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ExceptionResolutionResponse]:
    _require_any_approver(ctx)
    res = await exception_service.decide_approval(
        session,
        tenant_id=ctx.tenant_id,
        approver_id=ctx.user_id,
        permissions=set(ctx.permissions),
        resolution_id=resolution_id,
        payload=payload,
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.get("/batches/pending", response_model=ApiResponse[list[BatchResolutionResponse]])
async def list_pending_batch_approvals_endpoint(
    request: Request,
    ctx: TenantContext = Depends(get_current_context),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[BatchResolutionResponse]]:
    _require_approval_viewer(ctx)
    items = await batch_ops_service.list_pending_batch_approvals(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        permissions=set(ctx.permissions),
    )
    return ApiResponse(data=items, trace_id=request.state.trace_id)


@router.post("/batches/{batch_id}/decision", response_model=ApiResponse[BatchResolutionResponse])
async def decide_batch_approval_endpoint(
    request: Request,
    batch_id: UUID,
    payload: ApprovalDecisionRequest,
    ctx: TenantContext = Depends(get_current_context),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[BatchResolutionResponse]:
    _require_any_approver(ctx)
    res = await batch_ops_service.decide_batch_approval(
        session,
        tenant_id=ctx.tenant_id,
        approver_id=ctx.user_id,
        permissions=set(ctx.permissions),
        batch_id=batch_id,
        payload=payload,
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)
