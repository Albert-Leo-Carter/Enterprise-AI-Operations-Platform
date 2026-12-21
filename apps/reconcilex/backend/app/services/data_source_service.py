"""DataSource and FieldMappingTemplate services."""

from __future__ import annotations

from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit_log
from app.core.exceptions import ConflictError, NotFoundError, ReconcileXError
from app.engines.standardizer.pipeline import standardize_file
from app.models.ingestion import DataSource, FieldMappingTemplate
from app.schemas.data_source import DataSourceCreate, DataSourceUpdate
from app.schemas.mapping import (
    MappingPreviewResponse,
    MappingTemplateCreate,
    MappingTemplateUpdate,
    StandardizedRowPreview,
)

REQUIRED_MAPPING_FIELDS = {"business_key", "gross_amount", "raw_status", "biz_time"}


async def create_data_source(
    session: AsyncSession, *, tenant_id: UUID, payload: DataSourceCreate
) -> DataSource:
    try:
        ZoneInfo(payload.timezone)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ReconcileXError(
            "VALIDATION_422", f"Invalid timezone: {payload.timezone!r}", status_code=422
        ) from exc

    normalized_code = payload.code.strip().upper()
    existing = await session.scalar(
        select(DataSource).where(DataSource.tenant_id == tenant_id, DataSource.code == normalized_code)
    )
    if existing:
        raise ConflictError(f"DataSource code '{normalized_code}' already exists in tenant")

    ds = DataSource(
        tenant_id=tenant_id,
        code=normalized_code,
        name=payload.name.strip(),
        system_type=payload.system_type,
        ingest_mode=payload.ingest_mode,
        timezone=payload.timezone,
        default_currency=payload.default_currency.upper(),
    )
    session.add(ds)
    await session.flush()

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="DATA_SOURCE_CREATED",
        resource_type="data_source",
        resource_id=ds.id,
        after_state={"code": ds.code, "system_type": ds.system_type},
    )
    await session.commit()
    return ds


async def list_data_sources(
    session: AsyncSession, *, tenant_id: UUID, include_inactive: bool = False
) -> list[DataSource]:
    stmt = select(DataSource).where(DataSource.tenant_id == tenant_id)
    if not include_inactive:
        stmt = stmt.where(DataSource.is_active.is_(True))
    result = await session.execute(stmt.order_by(DataSource.created_at.desc()))
    return list(result.scalars().all())


async def update_data_source(
    session: AsyncSession, *, tenant_id: UUID, source_id: UUID, payload: DataSourceUpdate
) -> DataSource:
    ds = await session.scalar(
        select(DataSource).where(DataSource.tenant_id == tenant_id, DataSource.id == source_id)
    )
    if not ds:
        raise NotFoundError("DataSource not found in current tenant")

    before = {
        "name": ds.name,
        "ingest_mode": ds.ingest_mode,
        "timezone": ds.timezone,
        "default_currency": ds.default_currency,
        "is_active": ds.is_active,
    }
    if payload.timezone is not None:
        try:
            ZoneInfo(payload.timezone)
        except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
            raise ReconcileXError(
                "VALIDATION_422", f"Invalid timezone: {payload.timezone!r}", status_code=422
            ) from exc
        ds.timezone = payload.timezone
    if payload.name is not None:
        ds.name = payload.name.strip()
    if payload.ingest_mode is not None:
        ds.ingest_mode = payload.ingest_mode
    if payload.default_currency is not None:
        ds.default_currency = payload.default_currency.upper()
    if payload.is_active is not None:
        ds.is_active = payload.is_active

    await session.flush()
    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="DATA_SOURCE_UPDATED",
        resource_type="data_source",
        resource_id=ds.id,
        before_state=before,
        after_state={
            "name": ds.name,
            "ingest_mode": ds.ingest_mode,
            "timezone": ds.timezone,
            "default_currency": ds.default_currency,
            "is_active": ds.is_active,
        },
    )
    await session.commit()
    return ds


async def create_mapping_template(
    session: AsyncSession, *, tenant_id: UUID, payload: MappingTemplateCreate
) -> FieldMappingTemplate:
    ds = await session.scalar(
        select(DataSource).where(DataSource.id == payload.data_source_id, DataSource.tenant_id == tenant_id)
    )
    if not ds:
        raise NotFoundError("DataSource not found in current tenant")

    missing = REQUIRED_MAPPING_FIELDS - set(payload.column_mappings.keys())
    if missing:
        raise ReconcileXError(
            "VALIDATION_422",
            f"Missing required column mappings: {sorted(missing)}",
            status_code=422,
        )

    granularity = str(payload.sign_rules.get("match_granularity", "HEADER")).upper()
    if granularity not in ("HEADER", "LINE"):
        raise ReconcileXError(
            "VALIDATION_422",
            f"Unsupported match_granularity: {granularity!r}",
            status_code=422,
        )
    if granularity == "LINE":
        line_key = payload.column_mappings.get("line_key") or payload.sign_rules.get("line_key_column")
        if not line_key:
            raise ReconcileXError(
                "VALIDATION_422",
                "LINE granularity requires 'line_key' in column_mappings or 'line_key_column' in sign_rules",
                status_code=422,
            )

    # Compute next version for this (tenant, data_source, name)
    existing_versions = (
        await session.execute(
            select(FieldMappingTemplate.version).where(
                FieldMappingTemplate.tenant_id == tenant_id,
                FieldMappingTemplate.data_source_id == ds.id,
                FieldMappingTemplate.name == payload.name.strip(),
            )
        )
    ).scalars().all()
    next_version = (max(existing_versions) + 1) if existing_versions else 1

    tpl = FieldMappingTemplate(
        tenant_id=tenant_id,
        data_source_id=ds.id,
        name=payload.name.strip(),
        version=next_version,
        file_format=payload.file_format,
        header_row_index=payload.header_row_index,
        column_mappings=payload.column_mappings,
        status_mappings=payload.status_mappings,
        sign_rules=payload.sign_rules,
    )
    session.add(tpl)
    await session.flush()

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="MAPPING_TEMPLATE_CREATED",
        resource_type="field_mapping_template",
        resource_id=tpl.id,
        after_state={"name": tpl.name, "version": tpl.version, "data_source_id": str(ds.id)},
    )
    await session.commit()
    return tpl


async def list_mapping_templates(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    data_source_id: UUID | None = None,
    include_inactive: bool = False,
) -> list[FieldMappingTemplate]:
    stmt = select(FieldMappingTemplate).where(FieldMappingTemplate.tenant_id == tenant_id)
    if not include_inactive:
        stmt = stmt.where(FieldMappingTemplate.is_active.is_(True))
    if data_source_id is not None:
        stmt = stmt.where(FieldMappingTemplate.data_source_id == data_source_id)
    result = await session.execute(stmt.order_by(FieldMappingTemplate.created_at.desc()))
    return list(result.scalars().all())


async def update_mapping_template(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    template_id: UUID,
    payload: MappingTemplateUpdate,
) -> FieldMappingTemplate:
    tpl = await session.scalar(
        select(FieldMappingTemplate).where(
            FieldMappingTemplate.tenant_id == tenant_id,
            FieldMappingTemplate.id == template_id,
        )
    )
    if not tpl:
        raise NotFoundError("Mapping template not found in current tenant")

    before = {"name": tpl.name, "is_active": tpl.is_active}
    if payload.name is not None:
        tpl.name = payload.name.strip()
    if payload.is_active is not None:
        tpl.is_active = payload.is_active

    await session.flush()
    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="MAPPING_TEMPLATE_UPDATED",
        resource_type="field_mapping_template",
        resource_id=tpl.id,
        before_state=before,
        after_state={"name": tpl.name, "is_active": tpl.is_active},
    )
    await session.commit()
    return tpl


async def preview_mapping_template(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    template_id: UUID,
    file_bytes: bytes,
) -> MappingPreviewResponse:
    tpl = await session.scalar(
        select(FieldMappingTemplate).where(
            FieldMappingTemplate.id == template_id,
            FieldMappingTemplate.tenant_id == tenant_id,
        )
    )
    if not tpl:
        raise NotFoundError("Mapping template not found")

    ds = await session.scalar(
        select(DataSource).where(DataSource.id == tpl.data_source_id, DataSource.tenant_id == tenant_id)
    )
    if not ds:
        raise NotFoundError("Associated data source not found")

    std_result = standardize_file(
        file_bytes,
        data_source_id=ds.id,
        system_type=ds.system_type,
        source_timezone=ds.timezone,
        default_currency=ds.default_currency,
        file_format=tpl.file_format,
        header_row_index=tpl.header_row_index,
        column_mappings=tpl.column_mappings,
        status_mappings=tpl.status_mappings,
        sign_rules=tpl.sign_rules,
        max_rows=50,
    )

    return MappingPreviewResponse(
        total_rows=std_result.total_rows,
        valid_rows=std_result.valid_rows,
        duplicate_rows=std_result.duplicate_rows,
        error_rows=std_result.error_rows,
        total_amount=std_result.total_amount,
        sample_rows=[
            StandardizedRowPreview(
                raw_row_number=r.raw_row_number,
                business_key=r.business_key,
                parent_business_key=r.parent_business_key,
                external_ref_key=r.external_ref_key,
                trans_type=r.trans_type,
                currency=r.currency,
                gross_amount=r.gross_amount,
                fee_amount=r.fee_amount,
                net_amount=r.net_amount,
                standard_status=r.standard_status,
                raw_status=r.raw_status,
                biz_time=r.biz_time,
                biz_date=r.biz_date,
                duplicate_flag=r.duplicate_flag,
            )
            for r in std_result.rows[:50]
        ],
        sample_errors=[
            {"row_number": e.row_number, "error": e.error, "raw_payload": e.raw_payload}
            for e in std_result.errors[:20]
        ],
    )
