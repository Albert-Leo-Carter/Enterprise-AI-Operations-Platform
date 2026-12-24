"""Read-only analytics, multi-currency cost billing, model health, and Append-Only audit log endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import GatewayIdentity, require_gateway_permission
from app.core.rls import apply_async_ai_rls_context
from app.models.gateway import AIKeyAccessAudit
from app.schemas.gateway import ApiResponse
from app.services import analytics_service

router = APIRouter(prefix="/ai", tags=["Model Gateway Analytics & Audit"])


@router.get("/analytics/usage-cost", response_model=ApiResponse[dict[str, object]])
async def get_usage_cost_analytics(
    request: Request,
    days: int = Query(default=30, ge=1, le=365),
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:observability:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    data = await analytics_service.get_usage_and_cost_analytics(session, tenant_id=identity.tenant_id, days=days)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/health-monitor", response_model=ApiResponse[dict[str, object]])
async def get_health_monitor(
    request: Request,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    data = await analytics_service.get_health_monitoring_snapshot(session, tenant_id=identity.tenant_id)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/call-logs", response_model=ApiResponse[dict[str, object]])
async def get_call_logs(
    request: Request,
    model_name: str | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:observability:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    data = await analytics_service.list_call_logs(
        session,
        tenant_id=identity.tenant_id,
        model_name=model_name,
        status=status,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/key-audits", response_model=ApiResponse[list[dict[str, object]]])
async def get_key_access_audits(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:observability:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AIKeyAccessAudit)
            .where(AIKeyAccessAudit.tenant_id == identity.tenant_id)
            .order_by(AIKeyAccessAudit.created_at.desc())
            .limit(limit)
        )
    ).all()
    return ApiResponse(
        data=[
            {
                "id": str(r.id),
                "provider_id": str(r.provider_id),
                "api_key_id": str(r.api_key_id),
                "actor_user_id": str(r.actor_user_id),
                "action": r.action,
                "request_id": r.request_id,
                "detail": r.detail,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        trace_id=request.state.trace_id,
    )
