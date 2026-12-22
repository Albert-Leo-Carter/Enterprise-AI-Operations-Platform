from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.rls import IdentityContext
from app.domains import audit_service
from app.schemas.common import ApiResponse, PaginatedData
from app.schemas.iam import AuditLogSummary, LoginLogSummary

router = APIRouter(prefix="/audit", tags=["Security Audit & Login Logs"])


@router.get("/login-logs", response_model=ApiResponse[PaginatedData[LoginLogSummary]])
async def list_login_logs_endpoint(
    request: Request,
    event_type: str | None = Query(default=None),
    user_id: UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: IdentityContext = Depends(require_perm("iam:login_log:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[LoginLogSummary]]:
    data = await audit_service.list_login_logs(
        session,
        tenant_id=ctx.tenant_id,
        event_type=event_type,
        user_id=user_id,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/logs", response_model=ApiResponse[PaginatedData[AuditLogSummary]])
async def list_audit_logs_endpoint(
    request: Request,
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: IdentityContext = Depends(require_perm("iam:audit_log:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[AuditLogSummary]]:
    data = await audit_service.list_audit_logs(
        session,
        tenant_id=ctx.tenant_id,
        action=action,
        resource_type=resource_type,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)
