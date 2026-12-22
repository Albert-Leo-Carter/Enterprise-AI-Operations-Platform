from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_identity, get_tenant_db
from app.core.rls import IdentityContext
from app.db.session import get_db_session
from app.domains import auth_service
from app.schemas.common import ApiResponse
from app.schemas.iam import (
    ChangePasswordRequest,
    IAMUserProfile,
    LoginRequest,
    RefreshRequest,
    SessionSummary,
    SwitchTenantRequest,
    TokenPairResponse,
)

router = APIRouter(prefix="/auth", tags=["Authentication & Sessions"])


@router.post("/login", response_model=ApiResponse[TokenPairResponse])
async def login_endpoint(
    request: Request,
    payload: LoginRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[TokenPairResponse]:
    data = await auth_service.authenticate_user(
        session,
        payload=payload,
        client_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
        trace_id=request.state.trace_id,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/refresh", response_model=ApiResponse[TokenPairResponse])
async def refresh_endpoint(
    request: Request,
    payload: RefreshRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[TokenPairResponse]:
    data = await auth_service.refresh_access_token(
        session,
        payload=payload,
        client_ip=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
        trace_id=request.state.trace_id,
    )
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/logout", response_model=ApiResponse[dict[str, bool]])
async def logout_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(get_current_identity),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, bool]]:
    data = await auth_service.logout_current_session(session, ctx=ctx)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/logout-all", response_model=ApiResponse[dict[str, int]])
async def logout_all_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(get_current_identity),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, int]]:
    data = await auth_service.logout_all_sessions(session, ctx=ctx)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.post("/switch-tenant", response_model=ApiResponse[TokenPairResponse])
async def switch_tenant_endpoint(
    request: Request,
    payload: SwitchTenantRequest,
    ctx: IdentityContext = Depends(get_current_identity),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[TokenPairResponse]:
    data = await auth_service.switch_tenant(session, ctx=ctx, payload=payload)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/me", response_model=ApiResponse[IAMUserProfile])
async def me_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(get_current_identity),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[IAMUserProfile]:
    data = await auth_service.get_current_profile(session, ctx=ctx)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.put("/me/password", response_model=ApiResponse[dict[str, bool]])
async def change_password_endpoint(
    request: Request,
    payload: ChangePasswordRequest,
    ctx: IdentityContext = Depends(get_current_identity),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, bool]]:
    data = await auth_service.change_own_password(session, ctx=ctx, payload=payload)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.get("/me/sessions", response_model=ApiResponse[list[SessionSummary]])
async def list_sessions_endpoint(
    request: Request,
    ctx: IdentityContext = Depends(get_current_identity),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[SessionSummary]]:
    data = await auth_service.list_own_sessions(session, ctx=ctx)
    return ApiResponse(data=data, trace_id=request.state.trace_id)


@router.delete("/me/sessions/{sid}", response_model=ApiResponse[dict[str, bool]])
async def revoke_session_endpoint(
    request: Request,
    sid: UUID,
    ctx: IdentityContext = Depends(get_current_identity),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[dict[str, bool]]:
    data = await auth_service.revoke_own_session(session, ctx=ctx, sid=sid)
    return ApiResponse(data=data, trace_id=request.state.trace_id)
