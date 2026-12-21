"""Cold Parquet archive ledger & verification endpoints (V1.2.1)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_tenant_db, require_perm
from app.core.config import get_settings
from app.core.decimal_utils import format_money
from app.core.metrics import (
    CELERY_QUEUE_NAMES,
    collect_celery_queue_depths,
    collect_db_pool_stats,
)
from app.core.security import check_redis_health
from app.core.tenant import TenantContext
from app.db.session import SyncSessionLocal, async_engine
from app.models.archive import ColdArchiveRecord
from app.models.ingestion import ImportBatch
from app.schemas.archive import (
    ColdArchiveListResponse,
    ColdArchiveRecordResponse,
    ColdArchiveRunRequest,
    ColdArchiveRunResponse,
    ColdArchiveVerifyResponse,
    OpsArchivePolicySnapshot,
    OpsHealthSnapshotResponse,
    OpsTenantArchiveSummary,
)
from app.schemas.common import ApiResponse
from app.services.archive_service import run_tenant_cold_archive_sync, verify_archive_record_sync

router = APIRouter(prefix="/archives", tags=["Cold Archives"])


def _to_record_response(rec: ColdArchiveRecord) -> ColdArchiveRecordResponse:
    saved = max(int(rec.source_file_bytes) - int(rec.archived_file_bytes), 0)
    ratio = (
        round(float(rec.source_file_bytes) / max(float(rec.archived_file_bytes), 1.0), 2)
        if rec.archived_file_bytes > 0
        else 0.0
    )
    return ColdArchiveRecordResponse(
        id=rec.id,
        batch_id=rec.batch_id,
        data_source_id=rec.data_source_id,
        archive_backend=rec.archive_backend,
        archive_uri=rec.archive_uri,
        compression_codec=rec.compression_codec,
        source_file_bytes=int(rec.source_file_bytes),
        archived_file_bytes=int(rec.archived_file_bytes),
        saved_bytes=saved,
        compression_ratio=ratio,
        row_count=rec.row_count,
        total_amount=format_money(rec.total_amount),
        archive_sha256=rec.archive_sha256,
        business_date_start=rec.business_date_start,
        business_date_end=rec.business_date_end,
        status=rec.status,
        verified_at=rec.verified_at,
        hot_source_pruned=rec.hot_source_pruned,
        error_message=rec.error_message,
        triggered_by=rec.triggered_by,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


@router.get("/ops-health", response_model=ApiResponse[OpsHealthSnapshotResponse])
async def get_ops_health_snapshot(
    request: Request,
    ctx: TenantContext = Depends(require_perm("audit_log:read")),
    session: AsyncSession = Depends(get_tenant_db),
):
    """Tenant-authenticated JSON operational health & cold-archive observability snapshot."""
    settings = get_settings()
    db_ok = False
    try:
        await session.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    require_redis = settings.APP_ENV.lower() not in ("development", "testing")
    redis_ok = (
        check_redis_health()
        if (require_redis or settings.REDIS_URL.startswith(("redis://", "rediss://")))
        else True
    )
    redis_status = "ok" if redis_ok else ("optional_offline" if not require_redis else "error")
    overall = "healthy" if (db_ok and (redis_ok or not require_redis)) else "degraded"

    pool_stats = collect_db_pool_stats(async_engine)
    raw_queues = collect_celery_queue_depths()
    celery_queues = {q: int(raw_queues.get(q, 0)) for q in CELERY_QUEUE_NAMES}

    total_records = int(
        (
            await session.scalar(
                select(func.count(ColdArchiveRecord.id)).where(
                    ColdArchiveRecord.tenant_id == ctx.tenant_id
                )
            )
        )
        or 0
    )
    failed_count = int(
        (
            await session.scalar(
                select(func.count(ColdArchiveRecord.id)).where(
                    ColdArchiveRecord.tenant_id == ctx.tenant_id,
                    ColdArchiveRecord.status == "FAILED",
                )
            )
        )
        or 0
    )
    agg = (
        await session.execute(
            select(
                func.count(ColdArchiveRecord.id),
                func.coalesce(func.sum(ColdArchiveRecord.source_file_bytes), 0),
                func.coalesce(func.sum(ColdArchiveRecord.archived_file_bytes), 0),
            ).where(
                ColdArchiveRecord.tenant_id == ctx.tenant_id,
                ColdArchiveRecord.status == "VERIFIED",
            )
        )
    ).one()
    verified_count = int(agg[0] or 0)
    src_bytes = int(agg[1] or 0)
    arch_bytes = int(agg[2] or 0)
    saved_bytes = max(src_bytes - arch_bytes, 0)
    ratio = round(float(src_bytes) / max(float(arch_bytes), 1.0), 2) if arch_bytes > 0 else 0.0

    completed_batches_total = int(
        (
            await session.scalar(
                select(func.count(ImportBatch.id)).where(
                    ImportBatch.tenant_id == ctx.tenant_id,
                    ImportBatch.status == "COMPLETED",
                )
            )
        )
        or 0
    )
    unarchived_completed = max(completed_batches_total - verified_count, 0)

    return ApiResponse(
        data=OpsHealthSnapshotResponse(
            service=settings.APP_NAME,
            version="1.2.1",
            app_env=settings.APP_ENV,
            overall_status=overall,
            database="ok" if db_ok else "error",
            redis=redis_status,
            metrics_external_isolated=True,
            db_pool=pool_stats,
            celery_queues=celery_queues,
            cold_archive_policy=OpsArchivePolicySnapshot(
                enabled=settings.COLD_ARCHIVE_ENABLED,
                retention_days=settings.COLD_ARCHIVE_RETENTION_DAYS,
                zstd_level=settings.COLD_ARCHIVE_ZSTD_LEVEL,
                prune_hot_files_default=settings.COLD_ARCHIVE_PRUNE_HOT_FILES,
                backend="LOCAL_COLD",
            ),
            tenant_archive_summary=OpsTenantArchiveSummary(
                total_records=total_records,
                verified_count=verified_count,
                failed_count=failed_count,
                completed_batches_total=completed_batches_total,
                unarchived_completed_batches=unarchived_completed,
                total_source_bytes=src_bytes,
                total_archived_bytes=arch_bytes,
                total_saved_bytes=saved_bytes,
                compression_ratio=ratio,
            ),
            checked_at=datetime.now(timezone.utc),
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("", response_model=ApiResponse[ColdArchiveListResponse])
async def list_cold_archives(
    request: Request,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(require_perm("audit_log:read")),
    session: AsyncSession = Depends(get_tenant_db),
):
    base_where = [ColdArchiveRecord.tenant_id == ctx.tenant_id]
    if status:
        base_where.append(ColdArchiveRecord.status == status.upper())

    total = int(
        (await session.scalar(select(func.count(ColdArchiveRecord.id)).where(*base_where))) or 0
    )
    rows = (
        await session.scalars(
            select(ColdArchiveRecord)
            .where(*base_where)
            .order_by(ColdArchiveRecord.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()

    agg = (
        await session.execute(
            select(
                func.count(ColdArchiveRecord.id),
                func.coalesce(func.sum(ColdArchiveRecord.source_file_bytes), 0),
                func.coalesce(func.sum(ColdArchiveRecord.archived_file_bytes), 0),
            ).where(
                ColdArchiveRecord.tenant_id == ctx.tenant_id,
                ColdArchiveRecord.status == "VERIFIED",
            )
        )
    ).one()

    verified_count = int(agg[0] or 0)
    src_total = int(agg[1] or 0)
    arch_total = int(agg[2] or 0)

    return ApiResponse(
        data=ColdArchiveListResponse(
            items=[_to_record_response(r) for r in rows],
            total=total,
            verified_count=verified_count,
            total_source_bytes=src_total,
            total_archived_bytes=arch_total,
            total_saved_bytes=max(src_total - arch_total, 0),
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post("/run", response_model=ApiResponse[ColdArchiveRunResponse])
async def trigger_cold_archive_run(
    payload: ColdArchiveRunRequest,
    request: Request,
    ctx: TenantContext = Depends(require_perm("rule:manage")),
):
    trace_id = getattr(request.state, "trace_id", "manual-archive")

    def _run_sync():
        with SyncSessionLocal() as s:
            return run_tenant_cold_archive_sync(
                s,
                tenant_id=ctx.tenant_id,
                batch_id=payload.batch_id,
                retention_days=payload.retention_days,
                dry_run=payload.dry_run,
                prune_hot_files=payload.prune_hot_files,
                limit=payload.limit,
                triggered_by=ctx.user_id,
                trace_id=trace_id,
            )

    res = await asyncio.to_thread(_run_sync)
    return ApiResponse(
        data=ColdArchiveRunResponse(**res),
        trace_id=trace_id,
    )


@router.post("/{archive_id}/verify", response_model=ApiResponse[ColdArchiveVerifyResponse])
async def verify_cold_archive(
    archive_id: UUID,
    request: Request,
    ctx: TenantContext = Depends(require_perm("audit_log:read")),
):
    trace_id = getattr(request.state, "trace_id", "archive-verify")

    def _verify_sync():
        with SyncSessionLocal() as s:
            return verify_archive_record_sync(
                s,
                tenant_id=ctx.tenant_id,
                archive_id=archive_id,
                actor_id=str(ctx.user_id) if ctx.user_id else "user",
                trace_id=trace_id,
            )

    res = await asyncio.to_thread(_verify_sync)
    return ApiResponse(
        data=ColdArchiveVerifyResponse(**res),
        trace_id=trace_id,
    )
