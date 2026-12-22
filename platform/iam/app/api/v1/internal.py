from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_internal_service
from app.db.session import get_db_session
from app.domains import rbac_service
from app.schemas.common import ApiResponse
from app.schemas.iam import (
    EffectiveAuthzResponse,
    InternalAuthzCheckRequest,
    InternalAuthzCheckResponse,
)

router = APIRouter(prefix="/internal", tags=["Internal Service AuthZ"])


@router.post("/authz/check", response_model=ApiResponse[InternalAuthzCheckResponse])
async def internal_authz_check_endpoint(
    request: Request,
    payload: InternalAuthzCheckRequest,
    caller_app: str = Depends(require_internal_service),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[InternalAuthzCheckResponse]:
    data = await rbac_service.check_internal_authz(session, payload=payload)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/users/{user_id}/effective-authz", response_model=ApiResponse[EffectiveAuthzResponse])
async def internal_effective_authz_endpoint(
    request: Request,
    user_id: UUID,
    tenant_id: UUID = Query(...),
    app_code: str | None = Query(default=None),
    hq_tenant_id: UUID | None = Query(default=None),
    caller_app: str = Depends(require_internal_service),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[EffectiveAuthzResponse]:
    data = await rbac_service.resolve_effective_authz_for_service(
        session,
        tenant_id=tenant_id,
        user_id=user_id,
        app_code=(app_code or caller_app).lower(),
        hq_tenant_id=hq_tenant_id,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)
