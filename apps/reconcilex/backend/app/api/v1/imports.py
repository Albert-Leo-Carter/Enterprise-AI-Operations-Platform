from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.config import get_settings
from app.core.exceptions import ReconcileXError
from app.core.security import require_permission
from app.core.tenant import TenantContext
from app.schemas.common import ApiResponse, PaginatedData
from app.schemas.import_batch import (
    ImportBatchResponse,
    ImportRowErrorResponse,
    StandardizedTransactionResponse,
)
from app.services import import_service

_UPLOAD_CHUNK_BYTES = 1024 * 1024


async def read_upload_with_limit(file: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ReconcileXError(
                "FILE_TOO_LARGE_413",
                f"Uploaded file exceeds maximum allowed size ({max_bytes} bytes)",
                status_code=413,
            )
        chunks.append(chunk)
    return b"".join(chunks)

router = APIRouter(prefix="/imports", tags=["Data Imports & Standardization"])


@router.post("/upload", response_model=ApiResponse[ImportBatchResponse])
async def upload_import_batch_endpoint(
    request: Request,
    data_source_id: UUID = Form(...),
    mapping_template_id: UUID = Form(...),
    business_date_start: date = Form(...),
    business_date_end: date = Form(...),
    import_mode: str = Form(default="NORMAL"),
    file: UploadFile = File(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: TenantContext = Depends(require_perm("import:execute")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ImportBatchResponse]:
    if not idempotency_key or not idempotency_key.strip():
        raise ReconcileXError("IDEMPOTENCY_KEY_REQUIRED_400", "Header 'Idempotency-Key' is required", 400)

    if import_mode.upper() == "FORCE_REIMPORT":
        require_permission(set(ctx.permissions), "datasource:manage")

    file_bytes = await read_upload_with_limit(file, get_settings().MAX_UPLOAD_BYTES)
    if not file_bytes:
        raise ReconcileXError("EMPTY_FILE_400", "Uploaded file is empty", 400)

    batch = await import_service.upload_and_import_batch(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        data_source_id=data_source_id,
        mapping_template_id=mapping_template_id,
        business_date_start=business_date_start,
        business_date_end=business_date_end,
        file_name=file.filename or "upload.csv",
        file_bytes=file_bytes,
        idempotency_key=idempotency_key.strip(),
        import_mode=import_mode,
    )
    return ApiResponse(data=ImportBatchResponse.model_validate(batch), trace_id=request.state.trace_id)


@router.get("", response_model=ApiResponse[list[ImportBatchResponse]])
async def list_import_batches_endpoint(
    request: Request,
    data_source_id: UUID | None = Query(default=None),
    limit: int | None = Query(default=None, ge=1, le=500),
    ctx: TenantContext = Depends(require_perm("import:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[list[ImportBatchResponse]]:
    items = await import_service.list_import_batches(
        session, tenant_id=ctx.tenant_id, data_source_id=data_source_id, limit=limit
    )
    return ApiResponse(
        data=[ImportBatchResponse.model_validate(i) for i in items],
        trace_id=request.state.trace_id,
    )


@router.get("/{batch_id}", response_model=ApiResponse[ImportBatchResponse])
async def get_import_batch_endpoint(
    request: Request,
    batch_id: UUID,
    ctx: TenantContext = Depends(require_perm("import:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[ImportBatchResponse]:
    batch = await import_service.get_import_batch(session, tenant_id=ctx.tenant_id, batch_id=batch_id)
    return ApiResponse(data=ImportBatchResponse.model_validate(batch), trace_id=request.state.trace_id)


@router.get("/{batch_id}/transactions", response_model=ApiResponse[PaginatedData[StandardizedTransactionResponse]])
async def list_batch_transactions_endpoint(
    request: Request,
    batch_id: UUID,
    duplicate_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: TenantContext = Depends(require_perm("import:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[StandardizedTransactionResponse]]:
    items, total = await import_service.list_batch_transactions(
        session,
        tenant_id=ctx.tenant_id,
        batch_id=batch_id,
        duplicate_only=duplicate_only,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(
        data=PaginatedData(
            items=[StandardizedTransactionResponse.model_validate(i) for i in items],
            total=total,
            page=page,
            page_size=page_size,
        ),
        trace_id=request.state.trace_id,
    )


@router.get("/{batch_id}/errors", response_model=ApiResponse[PaginatedData[ImportRowErrorResponse]])
async def list_batch_errors_endpoint(
    request: Request,
    batch_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: TenantContext = Depends(require_perm("import:read")),
    session: AsyncSession = Depends(get_tenant_db),
) -> ApiResponse[PaginatedData[ImportRowErrorResponse]]:
    items, total = await import_service.list_batch_errors(
        session,
        tenant_id=ctx.tenant_id,
        batch_id=batch_id,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(
        data=PaginatedData(
            items=[ImportRowErrorResponse.model_validate(i) for i in items],
            total=total,
            page=page,
            page_size=page_size,
        ),
        trace_id=request.state.trace_id,
    )
