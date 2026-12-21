from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.exceptions import ReconcileXError
from app.core.tenant import TenantContext
from app.schemas.batch_ops import ExceptionClusterResponse
from app.schemas.common import ApiResponse, PaginatedData
from app.schemas.exception import ReverificationRunResponse
from app.schemas.reconciliation import (
    JobSummaryReport,
    ReconciliationJobCreate,
    ReconciliationJobResponse,
    ReconciliationMatchResponse,
    ReconciliationRuleCreate,
    ReconciliationRuleResponse,
    ReconciliationRuleUpdate,
)
from app.services import batch_ops_service, exception_service, recon_service

router = APIRouter(prefix="/reconciliation", tags=["Reconciliation Rules & Jobs"])


@router.post("/rules", response_model=ApiResponse[ReconciliationRuleResponse])
async def create_rule_endpoint(
    request: Request,
    payload: ReconciliationRuleCreate,
    ctx: TenantContext = Depends(require_perm("rule:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ReconciliationRuleResponse]:
    rule = await recon_service.create_rule(session, tenant_id=ctx.tenant_id, payload=payload)
    return ApiResponse(data=ReconciliationRuleResponse.model_validate(rule), trace_id=request.state.trace_id)


@router.get("/rules", response_model=ApiResponse[list[ReconciliationRuleResponse]])
async def list_rules_endpoint(
    request: Request,
    include_inactive: bool = Query(default=False),
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[ReconciliationRuleResponse]]:
    items = await recon_service.list_rules(
        session, tenant_id=ctx.tenant_id, include_inactive=include_inactive
    )
    return ApiResponse(
        data=[ReconciliationRuleResponse.model_validate(r) for r in items],
        trace_id=request.state.trace_id,
    )


@router.patch("/rules/{rule_id}", response_model=ApiResponse[ReconciliationRuleResponse])
async def update_rule_endpoint(
    request: Request,
    rule_id: UUID,
    payload: ReconciliationRuleUpdate,
    ctx: TenantContext = Depends(require_perm("rule:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ReconciliationRuleResponse]:
    rule = await recon_service.update_rule(
        session, tenant_id=ctx.tenant_id, rule_id=rule_id, payload=payload
    )
    return ApiResponse(data=ReconciliationRuleResponse.model_validate(rule), trace_id=request.state.trace_id)


@router.post("/jobs", response_model=ApiResponse[ReconciliationJobResponse])
async def create_job_endpoint(
    request: Request,
    payload: ReconciliationJobCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: TenantContext = Depends(require_perm("recon_job:run")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ReconciliationJobResponse]:
    if not idempotency_key or not idempotency_key.strip():
        raise ReconcileXError("IDEMPOTENCY_KEY_REQUIRED_400", "Header 'Idempotency-Key' is required", 400)
    job = await recon_service.create_and_run_job(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        payload=payload,
        idempotency_key=idempotency_key.strip(),
    )
    return ApiResponse(data=ReconciliationJobResponse.model_validate(job), trace_id=request.state.trace_id)


@router.get("/jobs", response_model=ApiResponse[list[ReconciliationJobResponse]])
async def list_jobs_endpoint(
    request: Request,
    limit: int | None = Query(default=None, ge=1, le=500),
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[ReconciliationJobResponse]]:
    items = await recon_service.list_jobs(session, tenant_id=ctx.tenant_id, limit=limit)
    return ApiResponse(
        data=[ReconciliationJobResponse.model_validate(j) for j in items],
        trace_id=request.state.trace_id,
    )


@router.get("/jobs/{job_id}", response_model=ApiResponse[ReconciliationJobResponse])
async def get_job_endpoint(
    request: Request,
    job_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ReconciliationJobResponse]:
    job = await recon_service.get_job(session, tenant_id=ctx.tenant_id, job_id=job_id)
    return ApiResponse(data=ReconciliationJobResponse.model_validate(job), trace_id=request.state.trace_id)


@router.post("/jobs/{job_id}/resume", response_model=ApiResponse[ReconciliationJobResponse])
async def resume_job_endpoint(
    request: Request,
    job_id: UUID,
    ctx: TenantContext = Depends(require_perm("recon_job:run")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ReconciliationJobResponse]:
    job = await recon_service.resume_job(session, tenant_id=ctx.tenant_id, job_id=job_id)
    return ApiResponse(data=ReconciliationJobResponse.model_validate(job), trace_id=request.state.trace_id)


@router.get("/jobs/{job_id}/matches", response_model=ApiResponse[PaginatedData[ReconciliationMatchResponse]])
async def list_job_matches_endpoint(
    request: Request,
    job_id: UUID,
    match_relation: str | None = Query(default=None),
    match_status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[ReconciliationMatchResponse]]:
    items, total = await recon_service.list_job_matches(
        session,
        tenant_id=ctx.tenant_id,
        job_id=job_id,
        match_relation=match_relation,
        match_status=match_status,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(
        data=PaginatedData(items=items, total=total, page=page, page_size=page_size),
        trace_id=request.state.trace_id,
    )


@router.get("/jobs/{job_id}/report")
async def get_job_report_endpoint(
    request: Request,
    job_id: UUID,
    format: str = Query(default="json", pattern="^(json|csv)$"),
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
):
    if format == "csv":
        csv_text = await recon_service.export_job_exceptions_csv(
            session, tenant_id=ctx.tenant_id, job_id=job_id
        )
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="reconcilex_exceptions_{job_id}.csv"'},
        )
    report: JobSummaryReport = await recon_service.build_job_report(
        session, tenant_id=ctx.tenant_id, job_id=job_id
    )
    return ApiResponse(data=report, trace_id=request.state.trace_id)


@router.post("/jobs/{job_id}/reverify", response_model=ApiResponse[list[ReverificationRunResponse]])
async def reverify_job_endpoint(
    request: Request,
    job_id: UUID,
    ctx: TenantContext = Depends(require_perm("recon_job:run")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[ReverificationRunResponse]]:
    results = await exception_service.reverify_job(
        session, tenant_id=ctx.tenant_id, user_id=ctx.user_id, job_id=job_id
    )
    return ApiResponse(data=results, trace_id=request.state.trace_id)


@router.post("/jobs/{job_id}/clusters/compute", response_model=ApiResponse[list[ExceptionClusterResponse]])
async def compute_job_clusters_endpoint(
    request: Request,
    job_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[ExceptionClusterResponse]]:
    items = await batch_ops_service.compute_job_clusters(session, tenant_id=ctx.tenant_id, job_id=job_id)
    return ApiResponse(data=items, trace_id=request.state.trace_id)


@router.get("/jobs/{job_id}/clusters", response_model=ApiResponse[list[ExceptionClusterResponse]])
async def list_job_clusters_endpoint(
    request: Request,
    job_id: UUID,
    ctx: TenantContext = Depends(require_perm("exception:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[ExceptionClusterResponse]]:
    items = await batch_ops_service.list_job_clusters(session, tenant_id=ctx.tenant_id, job_id=job_id)
    return ApiResponse(data=items, trace_id=request.state.trace_id)
