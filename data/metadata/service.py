"""Service layer for `data/metadata/` (catalog CRUD, version change tracking, and search)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.iam_auth import DataIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from metadata.models import DataAsset, DataAssetField, DataAssetVersion
from metadata.schemas import (
    AssetCreateRequest,
    AssetFieldResponse,
    AssetResponse,
    AssetUpdateRequest,
    AssetVersionResponse,
)


def _snapshot_asset(asset: DataAsset, fields: list[DataAssetField]) -> dict[str, Any]:
    return {
        "asset_qualified_name": asset.asset_qualified_name,
        "domain": asset.domain,
        "business_owner": asset.business_owner,
        "pii_level": asset.pii_level,
        "tags": list(asset.tags_json or []),
        "fields": [
            {
                "field_name": f.field_name,
                "data_type": f.data_type,
                "nullable": f.nullable,
                "is_primary_key": f.is_primary_key,
                "pii_tag": f.pii_tag,
                "sensitivity_level": f.sensitivity_level,
            }
            for f in sorted(fields, key=lambda x: x.field_name)
        ],
    }


def _to_asset_resp(asset: DataAsset, fields: list[DataAssetField]) -> AssetResponse:
    return AssetResponse(
        id=asset.id,
        tenant_id=asset.tenant_id,
        asset_qualified_name=asset.asset_qualified_name,
        database_name=asset.database_name,
        schema_name=asset.schema_name,
        table_name=asset.table_name,
        asset_type=asset.asset_type,
        domain=asset.domain,
        business_owner=asset.business_owner,
        pii_level=asset.pii_level,
        description=asset.description,
        tags=list(asset.tags_json or []),
        current_version=asset.current_version,
        fields=[
            AssetFieldResponse(
                id=f.id,
                field_name=f.field_name,
                data_type=f.data_type,
                nullable=f.nullable,
                is_primary_key=f.is_primary_key,
                pii_tag=f.pii_tag,
                sensitivity_level=f.sensitivity_level,
                description=f.description,
            )
            for f in fields
        ],
        created_by=asset.created_by,
        created_at=asset.created_at,
        updated_at=asset.updated_at,
    )


async def create_asset(
    session: AsyncSession,
    identity: DataIdentity,
    req: AssetCreateRequest,
) -> AssetResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    qname = f"{req.database_name}.{req.schema_name}.{req.table_name}".lower()
    existing = (
        await session.execute(
            select(DataAsset).where(
                DataAsset.tenant_id == identity.tenant_id,
                DataAsset.asset_qualified_name == qname,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Data asset '{qname}' already exists in tenant")

    now = utcnow()
    asset = DataAsset(
        tenant_id=identity.tenant_id,
        asset_qualified_name=qname,
        database_name=req.database_name,
        schema_name=req.schema_name,
        table_name=req.table_name,
        asset_type=req.asset_type,
        domain=req.domain,
        business_owner=req.business_owner,
        pii_level=req.pii_level,
        description=req.description,
        tags_json=list(dict.fromkeys(req.tags)),
        current_version=1,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(asset)
    await session.flush()

    field_rows: list[DataAssetField] = []
    seen_names: set[str] = set()
    for f in req.fields:
        if f.field_name in seen_names:
            raise ConflictError(f"Duplicate field_name '{f.field_name}' in asset '{qname}'")
        seen_names.add(f.field_name)
        fr = DataAssetField(
            tenant_id=identity.tenant_id,
            asset_id=asset.id,
            field_name=f.field_name,
            data_type=f.data_type,
            nullable=f.nullable,
            is_primary_key=f.is_primary_key,
            pii_tag=f.pii_tag,
            sensitivity_level=f.sensitivity_level,
            description=f.description,
            created_at=now,
            updated_at=now,
        )
        session.add(fr)
        field_rows.append(fr)

    await session.flush()
    ver = DataAssetVersion(
        tenant_id=identity.tenant_id,
        asset_id=asset.id,
        version_number=1,
        change_summary="Initial asset registration",
        schema_snapshot_json=_snapshot_asset(asset, field_rows),
        changed_by=identity.user_id,
        created_at=now,
    )
    session.add(ver)
    await session.commit()
    await session.refresh(asset)
    return _to_asset_resp(asset, field_rows)


async def update_asset(
    session: AsyncSession,
    identity: DataIdentity,
    asset_id: UUID,
    req: AssetUpdateRequest,
) -> AssetResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    asset = (
        await session.execute(
            select(DataAsset).where(
                DataAsset.id == asset_id,
                DataAsset.tenant_id == identity.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise NotFoundError(f"Data asset {asset_id} not found")

    now = utcnow()
    if req.business_owner is not None:
        asset.business_owner = req.business_owner
    if req.domain is not None:
        asset.domain = req.domain
    if req.pii_level is not None:
        asset.pii_level = req.pii_level
    if req.description is not None:
        asset.description = req.description
    if req.tags is not None:
        asset.tags_json = list(dict.fromkeys(req.tags))

    if req.fields is not None:
        await session.execute(delete(DataAssetField).where(DataAssetField.asset_id == asset.id))
        field_rows: list[DataAssetField] = []
        seen_names: set[str] = set()
        for f in req.fields:
            if f.field_name in seen_names:
                raise ConflictError(f"Duplicate field_name '{f.field_name}'")
            seen_names.add(f.field_name)
            fr = DataAssetField(
                tenant_id=identity.tenant_id,
                asset_id=asset.id,
                field_name=f.field_name,
                data_type=f.data_type,
                nullable=f.nullable,
                is_primary_key=f.is_primary_key,
                pii_tag=f.pii_tag,
                sensitivity_level=f.sensitivity_level,
                description=f.description,
                created_at=now,
                updated_at=now,
            )
            session.add(fr)
            field_rows.append(fr)
        await session.flush()
    else:
        field_rows = list(
            (
                await session.execute(
                    select(DataAssetField)
                    .where(DataAssetField.asset_id == asset.id)
                    .order_by(DataAssetField.field_name)
                )
            ).scalars().all()
        )

    asset.current_version += 1
    asset.updated_at = now
    ver = DataAssetVersion(
        tenant_id=identity.tenant_id,
        asset_id=asset.id,
        version_number=asset.current_version,
        change_summary=req.change_summary,
        schema_snapshot_json=_snapshot_asset(asset, field_rows),
        changed_by=identity.user_id,
        created_at=now,
    )
    session.add(ver)
    await session.commit()
    await session.refresh(asset)
    return _to_asset_resp(asset, field_rows)


async def search_assets(
    session: AsyncSession,
    identity: DataIdentity,
    *,
    keyword: str | None = None,
    domain: str | None = None,
    pii_level: str | None = None,
    business_owner: str | None = None,
) -> list[AssetResponse]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(DataAsset).order_by(DataAsset.updated_at.desc())
    if not identity.is_hq_supervisory:
        stmt = stmt.where(DataAsset.tenant_id == identity.tenant_id)
    if domain:
        stmt = stmt.where(DataAsset.domain == domain)
    if pii_level:
        stmt = stmt.where(DataAsset.pii_level == pii_level.upper())
    if business_owner:
        stmt = stmt.where(DataAsset.business_owner.ilike(f"%{business_owner.strip()}%"))
    if keyword:
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(
            or_(
                DataAsset.asset_qualified_name.ilike(kw),
                DataAsset.table_name.ilike(kw),
                DataAsset.description.ilike(kw),
            )
        )
    assets = list((await session.execute(stmt)).scalars().all())
    if not assets:
        return []

    asset_ids = [a.id for a in assets]
    all_fields = list(
        (
            await session.execute(
                select(DataAssetField)
                .where(DataAssetField.asset_id.in_(asset_ids))
                .order_by(DataAssetField.field_name)
            )
        ).scalars().all()
    )
    fields_by_asset: dict[UUID, list[DataAssetField]] = {}
    for f in all_fields:
        fields_by_asset.setdefault(f.asset_id, []).append(f)
    return [_to_asset_resp(a, fields_by_asset.get(a.id, [])) for a in assets]


async def get_asset(
    session: AsyncSession,
    identity: DataIdentity,
    asset_id: UUID,
) -> AssetResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(DataAsset).where(DataAsset.id == asset_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(DataAsset.tenant_id == identity.tenant_id)
    asset = (await session.execute(stmt)).scalar_one_or_none()
    if asset is None:
        raise NotFoundError(f"Data asset {asset_id} not found")
    fields = list(
        (
            await session.execute(
                select(DataAssetField)
                .where(DataAssetField.asset_id == asset.id)
                .order_by(DataAssetField.field_name)
            )
        ).scalars().all()
    )
    return _to_asset_resp(asset, fields)


async def list_asset_versions(
    session: AsyncSession,
    identity: DataIdentity,
    asset_id: UUID,
) -> list[AssetVersionResponse]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    # Ensure asset exists and is visible in tenant/HQ scope
    await get_asset(session, identity, asset_id)
    rows = (
        await session.execute(
            select(DataAssetVersion)
            .where(DataAssetVersion.asset_id == asset_id)
            .order_by(DataAssetVersion.version_number.desc())
        )
    ).scalars().all()
    return [
        AssetVersionResponse(
            id=r.id,
            asset_id=r.asset_id,
            version_number=r.version_number,
            change_summary=r.change_summary,
            schema_snapshot=r.schema_snapshot_json or {},
            changed_by=r.changed_by,
            created_at=r.created_at,
        )
        for r in rows
    ]
