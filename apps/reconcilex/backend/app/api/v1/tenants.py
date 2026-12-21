from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.config import get_settings
from app.core.exceptions import ForbiddenError
from app.core.tenant import TenantContext
from app.db.session import get_db_session
from app.schemas.auth import ApprovalPolicyUpdate, BootstrapTenantRequest, TenantRegistrationReceipt
from app.schemas.common import ApiResponse
from app.services import auth_service

router = APIRouter(prefix="/tenants", tags=["Tenant Registration & Policy"])


@router.post("/register", response_model=ApiResponse[TenantRegistrationReceipt])
async def register_tenant_endpoint(
    request: Request,
    payload: BootstrapTenantRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[TenantRegistrationReceipt]:
    settings = get_settings()
    if not settings.ALLOW_SELF_SERVICE_TENANT_REGISTRATION:
        raise ForbiddenError(
            "Self-service tenant registration is disabled",
            code="REGISTRATION_DISABLED_403",
        )
    receipt = await auth_service.register_tenant(session, payload)
    return ApiResponse(data=receipt, trace_id=request.state.trace_id)


@router.put("/me/approval-policy", response_model=ApiResponse[dict[str, str]])
async def update_approval_policy_endpoint(
    request: Request,
    payload: ApprovalPolicyUpdate,
    ctx: TenantContext = Depends(require_perm("tenant:manage_users")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, str]]:
    policy = await auth_service.update_tenant_approval_policy(
        session, tenant_id=ctx.tenant_id, payload=payload
    )
    return ApiResponse(data=policy, trace_id=request.state.trace_id)
