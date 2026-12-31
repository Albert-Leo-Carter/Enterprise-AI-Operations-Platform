from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.tenant import TenantContext
from app.schemas.batch_ops import (
    AiClusterRunResponse,
    BatchResolutionCreate,
    BatchResolutionResponse,
)
from app.schemas.common import ApiResponse, PaginatedData
from app.schemas.exception import (
    AiAnalysisRunResponse,
    ExceptionDetailResponse,
    ExceptionResolutionResponse,
    ReconciliationExceptionResponse,
    ResolutionCreate,
    ResolutionVoidRequest,
    ReverificationRunResponse,
)
from app.services import batch_ops_service, exception_service

router = APIRouter(prefix="/exceptions", tags=["Exceptions, AI Attribution & Resolutions"])


def _extract_bearer_token(request: Request) -> str | None:
    """Extract raw Bearer token from Authorization header strictly for in-memory M3 passthrough."""
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        return token or None
    return None


@router.get("", response_model=ApiResponse[PaginatedData[ReconciliationExceptionResponse]])
async def list_exceptions_endpoint(
    request: Request,
    job_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    exception_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    business_key: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[ReconciliationExceptionResponse]]:
    items, total = await exception_service.list_exceptions(
        session,
        tenant_id=ctx.tenant_id,
        job_id=job_id,
        status=status,
        exception_type=exception_type,
        severity=severity,
        business_key=business_key,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(
        data=PaginatedData(
            items=[ReconciliationExceptionResponse.model_validate(i) for i in items],
            total=total,
            page=page,
            page_size=page_size,
        ),
        trace_id=request.state.trace_id,
    )


@router.get("/batch-resolutions", response_model=ApiResponse[list[BatchResolutionResponse]])
async def list_batch_resolutions_endpoint(
    request: Request,
    job_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[BatchResolutionResponse]]:
    items = await batch_ops_service.list_batch_resolutions(
        session,
        tenant_id=ctx.tenant_id,
        job_id=job_id,
        status=status,
        limit=limit,
    )
    return ApiResponse(data=items, trace_id=request.state.trace_id)


@router.get("/{exception_id}", response_model=ApiResponse[ExceptionDetailResponse])
async def get_exception_detail_endpoint(
    request: Request,
    exception_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ExceptionDetailResponse]:
    detail = await exception_service.get_exception_detail(
        session, tenant_id=ctx.tenant_id, exception_id=exception_id
    )
    return ApiResponse(data=detail, trace_id=request.state.trace_id)


@router.post("/{exception_id}/ai-analyze", response_model=ApiResponse[AiAnalysisRunResponse])
async def trigger_ai_analysis_endpoint(
    request: Request,
    exception_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:ai_analyze")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[AiAnalysisRunResponse]:
    run = await exception_service.trigger_ai_analysis(
        session,
        tenant_id=ctx.tenant_id,
        exception_id=exception_id,
        trace_id=request.state.trace_id,
        bearer_token=_extract_bearer_token(request),
    )
    return ApiResponse(data=run, trace_id=request.state.trace_id)


@router.get("/{exception_id}/ai-analyses", response_model=ApiResponse[list[AiAnalysisRunResponse]])
async def list_ai_analyses_endpoint(
    request: Request,
    exception_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[AiAnalysisRunResponse]]:
    items = await exception_service.list_ai_analyses(
        session, tenant_id=ctx.tenant_id, exception_id=exception_id
    )
    return ApiResponse(data=items, trace_id=request.state.trace_id)


@router.post("/{exception_id}/resolutions", response_model=ApiResponse[ExceptionResolutionResponse])
async def propose_resolution_endpoint(
    request: Request,
    exception_id: UUID,
    payload: ResolutionCreate,
    ctx: TenantContext = Depends(require_perm("resolution:propose")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ExceptionResolutionResponse]:
    res = await exception_service.propose_resolution(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        exception_id=exception_id,
        payload=payload,
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.post(
    "/{exception_id}/resolutions/{resolution_id}/void",
    response_model=ApiResponse[ExceptionResolutionResponse],
)
async def void_resolution_endpoint(
    request: Request,
    exception_id: UUID,
    resolution_id: UUID,
    payload: ResolutionVoidRequest | None = None,
    ctx: TenantContext = Depends(require_perm("resolution:propose")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ExceptionResolutionResponse]:
    res = await exception_service.void_resolution(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        exception_id=exception_id,
        resolution_id=resolution_id,
        reason=payload.reason if payload else "Voided by operator",
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.post("/{exception_id}/reverify", response_model=ApiResponse[ReverificationRunResponse])
async def reverify_exception_endpoint(
    request: Request,
    exception_id: UUID,
    ctx: TenantContext = Depends(require_perm("recon_job:run")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ReverificationRunResponse]:
    run = await exception_service.reverify_exception(
        session, tenant_id=ctx.tenant_id, user_id=ctx.user_id, exception_id=exception_id
    )
    return ApiResponse(data=run, trace_id=request.state.trace_id)


@router.post("/clusters/{cluster_id}/ai-analyze", response_model=ApiResponse[AiClusterRunResponse])
async def trigger_cluster_ai_analysis_endpoint(
    request: Request,
    cluster_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:ai_analyze")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[AiClusterRunResponse]:
    run = await batch_ops_service.trigger_cluster_ai_analysis(
        session,
        tenant_id=ctx.tenant_id,
        cluster_id=cluster_id,
        trace_id=request.state.trace_id,
        bearer_token=_extract_bearer_token(request),
    )
    return ApiResponse(data=run, trace_id=request.state.trace_id)


@router.get("/clusters/{cluster_id}/ai-analyses", response_model=ApiResponse[list[AiClusterRunResponse]])
async def list_cluster_ai_analyses_endpoint(
    request: Request,
    cluster_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[AiClusterRunResponse]]:
    items = await batch_ops_service.list_cluster_ai_analyses(
        session, tenant_id=ctx.tenant_id, cluster_id=cluster_id
    )
    return ApiResponse(data=items, trace_id=request.state.trace_id)


@router.post("/batch-resolutions", response_model=ApiResponse[BatchResolutionResponse])
async def propose_batch_resolution_endpoint(
    request: Request,
    payload: BatchResolutionCreate,
    ctx: TenantContext = Depends(require_perm("resolution:propose")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[BatchResolutionResponse]:
    res = await batch_ops_service.propose_batch_resolution(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        payload=payload,
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.post("/batch-resolutions/{batch_id}/reverify", response_model=ApiResponse[BatchResolutionResponse])
async def reverify_batch_resolution_endpoint(
    request: Request,
    batch_id: UUID,
    ctx: TenantContext = Depends(require_perm("recon_job:run")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[BatchResolutionResponse]:
    res = await batch_ops_service.reverify_batch_resolution_async(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        batch_id=batch_id,
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)


@router.get("/batch-resolutions/{batch_id}", response_model=ApiResponse[BatchResolutionResponse])
async def get_batch_resolution_endpoint(
    request: Request,
    batch_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[BatchResolutionResponse]:
    res = await batch_ops_service.get_batch_resolution(
        session,
        tenant_id=ctx.tenant_id,
        batch_id=batch_id,
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)
