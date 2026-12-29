"""Idempotent file import and standardization orchestration service."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import date
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit_log
from app.core.config import get_settings
from app.core.exceptions import ConflictError, DuplicateImportError, NotFoundError, ReconcileXError
from app.core.tenant import get_tenant_storage_dir
from app.core.uuid_utils import generate_uuid7
from app.db.session import SyncSessionLocal
from app.models.ingestion import DataSource, FieldMappingTemplate, ImportBatch, StandardizedTransaction
from app.services.standardization_runner import run_batch_standardization_sync

_ALLOWED_RAW_EXTS = frozenset({".csv", ".xlsx", ".json"})


def _safe_raw_filename(original_name: str, file_format: str) -> str:
    ext = Path(original_name).suffix.lower()
    if ext not in _ALLOWED_RAW_EXTS:
        fmt_map = {"CSV": ".csv", "XLSX": ".xlsx", "JSON": ".json"}
        ext = fmt_map.get(file_format.upper(), ".dat")
    return f"raw_upload{ext}"


async def upload_and_import_batch(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    data_source_id: UUID,
    mapping_template_id: UUID,
    business_date_start: date,
    business_date_end: date,
    file_name: str,
    file_bytes: bytes,
    idempotency_key: str,
    import_mode: str = "NORMAL",  # NORMAL | FORCE_REIMPORT
) -> ImportBatch:
    if business_date_end < business_date_start:
        raise ReconcileXError(
            "VALIDATION_422", "business_date_end must be >= business_date_start", status_code=422
        )
    if import_mode.upper() not in ("NORMAL", "FORCE_REIMPORT"):
        raise ReconcileXError(
            "VALIDATION_422", f"Unsupported import_mode: {import_mode!r}", status_code=422
        )

    file_sha256 = hashlib.sha256(file_bytes).hexdigest()

    # 1. Idempotency-Key check bound to full request fingerprint (H8 / P10)
    existing_by_idem = await session.scalar(
        select(ImportBatch).where(
            ImportBatch.tenant_id == tenant_id,
            ImportBatch.idempotency_key == idempotency_key,
        )
    )
    if existing_by_idem is not None:
        same_request = (
            existing_by_idem.data_source_id == data_source_id
            and existing_by_idem.mapping_template_id == mapping_template_id
            and existing_by_idem.business_date_start == business_date_start
            and existing_by_idem.business_date_end == business_date_end
            and existing_by_idem.file_sha256 == file_sha256
        )
        if not same_request:
            raise ConflictError(
                "Idempotency-Key conflict: request payload differs from original batch",
                code="IDEMPOTENCY_CONFLICT_409",
                detail={"existing_batch_id": str(existing_by_idem.id)},
            )
        return existing_by_idem

    ds = await session.scalar(
        select(DataSource).where(DataSource.id == data_source_id, DataSource.tenant_id == tenant_id)
    )
    if not ds:
        raise NotFoundError("DataSource not found in current tenant")

    tpl = await session.scalar(
        select(FieldMappingTemplate).where(
            FieldMappingTemplate.id == mapping_template_id,
            FieldMappingTemplate.tenant_id == tenant_id,
            FieldMappingTemplate.data_source_id == ds.id,
        )
    )
    if not tpl:
        raise NotFoundError("Mapping template not found for this data source")

    # 2. Content SHA-256 duplicate file detection
    existing_active = await session.scalar(
        select(ImportBatch).where(
            ImportBatch.tenant_id == tenant_id,
            ImportBatch.data_source_id == ds.id,
            ImportBatch.file_sha256 == file_sha256,
            ImportBatch.status != "SUPERSEDED",
        )
    )
    if existing_active is not None:
        if import_mode.upper() != "FORCE_REIMPORT":
            raise DuplicateImportError(
                f"Duplicate file detected (SHA-256 already imported in batch {existing_active.id})",
                existing_batch_id=str(existing_active.id),
            )
        existing_active.status = "SUPERSEDED"
        await session.flush()

    # 3. Persist raw uploaded file with non-colliding internal name under tenant-isolated directory (M3 / P11)
    batch_id = generate_uuid7()
    batch_dir = get_tenant_storage_dir(tenant_id, "imports", str(batch_id))
    display_name = Path(file_name).name or "bill_upload.csv"
    raw_internal_name = (
        "raw_upload.dat"
        if display_name.lower().endswith(".parquet")
        else _safe_raw_filename(display_name, tpl.file_format)
    )
    raw_file_path = batch_dir / raw_internal_name
    raw_file_path.write_bytes(file_bytes)

    mapping_snapshot = {
        "template_id": str(tpl.id),
        "template_name": tpl.name,
        "version": tpl.version,
        "file_format": tpl.file_format,
        "header_row_index": tpl.header_row_index,
        "column_mappings": tpl.column_mappings,
        "status_mappings": tpl.status_mappings,
        "sign_rules": tpl.sign_rules,
    }

    batch = ImportBatch(
        id=batch_id,
        tenant_id=tenant_id,
        data_source_id=ds.id,
        mapping_template_id=tpl.id,
        mapping_snapshot=mapping_snapshot,
        business_date_start=business_date_start,
        business_date_end=business_date_end,
        file_name=display_name,
        file_storage_path=str(raw_file_path),
        file_sha256=file_sha256,
        idempotency_key=idempotency_key,
        status="UPLOADED",
        created_by=user_id,
    )
    session.add(batch)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        existing_race = await session.scalar(
            select(ImportBatch).where(
                ImportBatch.tenant_id == tenant_id,
                ImportBatch.idempotency_key == idempotency_key,
            )
        )
        if existing_race is not None:
            same_request = (
                existing_race.data_source_id == data_source_id
                and existing_race.mapping_template_id == mapping_template_id
                and existing_race.business_date_start == business_date_start
                and existing_race.business_date_end == business_date_end
                and existing_race.file_sha256 == file_sha256
            )
            if not same_request:
                raise ConflictError(
                    "Idempotency-Key conflict: request payload differs from original batch",
                    code="IDEMPOTENCY_CONFLICT_409",
                    detail={"existing_batch_id": str(existing_race.id)},
                )
            return existing_race
        raise

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="IMPORT_BATCH_UPLOADED",
        resource_type="import_batch",
        resource_id=batch.id,
        after_state={
            "file_name": display_name,
            "file_sha256": file_sha256,
            "data_source_code": ds.code,
            "import_mode": import_mode,
        },
    )
    await session.commit()

    settings = get_settings()
    if settings.CELERY_TASK_ALWAYS_EAGER:
        # Execute via the exact single runner off the asyncio event loop (M4)
        def _run_eager() -> None:
            with SyncSessionLocal() as sync_sess:
                run_batch_standardization_sync(
                    sync_sess,
                    tenant_id=tenant_id,
                    batch_id=batch_id,
                    task_id=f"eager-{batch_id}",
                    actor_id="standardizer-eager",
                )

        await asyncio.to_thread(_run_eager)
        await session.refresh(batch)
    else:
        from app.tasks.ingest_tasks import process_import_batch_task

        process_import_batch_task.delay(str(tenant_id), str(batch.id))

    return batch


async def list_import_batches(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    data_source_id: UUID | None = None,
    limit: int | None = None,
) -> list[ImportBatch]:
    stmt = select(ImportBatch).where(ImportBatch.tenant_id == tenant_id)
    if data_source_id is not None:
        stmt = stmt.where(ImportBatch.data_source_id == data_source_id)
    stmt = stmt.order_by(ImportBatch.created_at.desc())
    if limit is not None:
        stmt = stmt.limit(limit)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_import_batch(session: AsyncSession, *, tenant_id: UUID, batch_id: UUID) -> ImportBatch:
    batch = await session.scalar(
        select(ImportBatch).where(ImportBatch.id == batch_id, ImportBatch.tenant_id == tenant_id)
    )
    if not batch:
        raise NotFoundError("Import batch not found")
    return batch


async def list_batch_transactions(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    batch_id: UUID,
    duplicate_only: bool = False,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[StandardizedTransaction], int]:
    base_stmt = select(StandardizedTransaction).where(
        StandardizedTransaction.tenant_id == tenant_id,
        StandardizedTransaction.batch_id == batch_id,
    )
    if duplicate_only:
        base_stmt = base_stmt.where(StandardizedTransaction.duplicate_flag != "NONE")

    total = int(
        (await session.scalar(select(func.count()).select_from(base_stmt.subquery()))) or 0
    )
    items = (
        await session.execute(
            base_stmt.order_by(StandardizedTransaction.raw_row_number.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return list(items), total


async def list_batch_errors(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    batch_id: UUID,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list, int]:
    from app.models.ingestion import ImportRowError

    base_stmt = select(ImportRowError).where(
        ImportRowError.tenant_id == tenant_id,
        ImportRowError.batch_id == batch_id,
    )
    total = int((await session.scalar(select(func.count()).select_from(base_stmt.subquery()))) or 0)
    items = (
        await session.execute(
            base_stmt.order_by(ImportRowError.row_number.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return list(items), total
