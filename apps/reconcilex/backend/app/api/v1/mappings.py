from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.api.v1.imports import read_upload_with_limit
from app.core.config import get_settings
from app.core.tenant import TenantContext
from app.schemas.common import ApiResponse
from app.schemas.mapping import (
    MappingPreviewResponse,
    MappingTemplateCreate,
    MappingTemplateResponse,
    MappingTemplateUpdate,
)
from app.services import data_source_service

router = APIRouter(prefix="/mapping-templates", tags=["Field Mapping Templates"])


@router.post("", response_model=ApiResponse[MappingTemplateResponse])
async def create_mapping_template_endpoint(
    request: Request,
    payload: MappingTemplateCreate,
    ctx: TenantContext = Depends(require_perm("datasource:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[MappingTemplateResponse]:
    tpl = await data_source_service.create_mapping_template(
        session, tenant_id=ctx.tenant_id, payload=payload
    )
    return ApiResponse(data=MappingTemplateResponse.model_validate(tpl), trace_id=request.state.trace_id)


@router.get("", response_model=ApiResponse[list[MappingTemplateResponse]])
async def list_mapping_templates_endpoint(
    request: Request,
    data_source_id: UUID | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    ctx: TenantContext = Depends(require_perm("datasource:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[MappingTemplateResponse]]:
    items = await data_source_service.list_mapping_templates(
        session,
        tenant_id=ctx.tenant_id,
        data_source_id=data_source_id,
        include_inactive=include_inactive,
    )
    return ApiResponse(
        data=[MappingTemplateResponse.model_validate(i) for i in items],
        trace_id=request.state.trace_id,
    )


@router.patch("/{template_id}", response_model=ApiResponse[MappingTemplateResponse])
async def update_mapping_template_endpoint(
    request: Request,
    template_id: UUID,
    payload: MappingTemplateUpdate,
    ctx: TenantContext = Depends(require_perm("datasource:manage")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[MappingTemplateResponse]:
    tpl = await data_source_service.update_mapping_template(
        session,
        tenant_id=ctx.tenant_id,
        template_id=template_id,
        payload=payload,
    )
    return ApiResponse(data=MappingTemplateResponse.model_validate(tpl), trace_id=request.state.trace_id)


@router.post("/{template_id}/preview", response_model=ApiResponse[MappingPreviewResponse])
async def preview_mapping_template_endpoint(
    request: Request,
    template_id: UUID,
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_perm("import:execute")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[MappingPreviewResponse]:
    file_bytes = await read_upload_with_limit(file, get_settings().MAX_UPLOAD_BYTES)
    preview = await data_source_service.preview_mapping_template(
        session,
        tenant_id=ctx.tenant_id,
        template_id=template_id,
        file_bytes=file_bytes,
    )
    return ApiResponse(data=preview, trace_id=request.state.trace_id)
