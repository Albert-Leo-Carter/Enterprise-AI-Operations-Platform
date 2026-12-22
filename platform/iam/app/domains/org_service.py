"""Hierarchical organization tree management with materialized org_path and cycle protection."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.domains.audit_service import record_audit_log
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit
from app.models.platform import IAMUser
from app.schemas.iam import CreateOrgUnitRequest, OrgUnitNode, UpdateOrgUnitRequest


async def get_org_tree(
    session: AsyncSession, *, tenant_id: UUID, include_archived: bool = False
) -> list[OrgUnitNode]:
    stmt = select(IAMOrgUnit).where(IAMOrgUnit.tenant_id == tenant_id)
    if not include_archived:
        stmt = stmt.where(IAMOrgUnit.status == "ACTIVE")
    rows = (
        await session.execute(stmt.order_by(IAMOrgUnit.depth.asc(), IAMOrgUnit.sort_order.asc(), IAMOrgUnit.name.asc()))
    ).scalars().all()

    nodes: dict[UUID, OrgUnitNode] = {}
    roots: list[OrgUnitNode] = []
    for row in rows:
        nodes[row.id] = OrgUnitNode(
            id=row.id,
            parent_id=row.parent_id,
            org_code=row.org_code,
            name=row.name,
            org_type=row.org_type,
            org_path=row.org_path,
            depth=row.depth,
            sort_order=row.sort_order,
            leader_user_id=row.leader_user_id,
            status=row.status,
            children=[],
        )

    for row in rows:
        node = nodes[row.id]
        if row.parent_id and row.parent_id in nodes:
            nodes[row.parent_id].children.append(node)
        else:
            roots.append(node)
    return roots


async def create_org_unit(
    session: AsyncSession, *, tenant_id: UUID, payload: CreateOrgUnitRequest
) -> OrgUnitNode:
    code = payload.org_code.strip()
    existing = await session.scalar(
        select(IAMOrgUnit).where(IAMOrgUnit.tenant_id == tenant_id, IAMOrgUnit.org_code == code)
    )
    if existing:
        raise ConflictError(f"Organization code '{code}' already exists in current tenant")

    parent: IAMOrgUnit | None = None
    if payload.parent_id is not None:
        parent = await session.scalar(
            select(IAMOrgUnit).where(
                IAMOrgUnit.tenant_id == tenant_id,
                IAMOrgUnit.id == payload.parent_id,
                IAMOrgUnit.status == "ACTIVE",
            )
        )
        if not parent:
            raise NotFoundError("Parent organization unit not found or archived")

    if payload.leader_user_id is not None:
        leader_member = await session.scalar(
            select(IAMTenantMembership).where(
                IAMTenantMembership.tenant_id == tenant_id,
                IAMTenantMembership.user_id == payload.leader_user_id,
                IAMTenantMembership.status == "ACTIVE",
            )
        )
        if not leader_member:
            raise ValidationError("Leader user must be an active member of current tenant")

    depth = (parent.depth + 1) if parent else 0
    if depth > 12:
        raise ValidationError("Organization hierarchy depth cannot exceed 12 levels")

    org = IAMOrgUnit(
        tenant_id=tenant_id,
        parent_id=parent.id if parent else None,
        org_code=code,
        name=payload.name.strip(),
        org_type=payload.org_type,
        org_path="/",
        depth=depth,
        sort_order=payload.sort_order,
        leader_user_id=payload.leader_user_id,
        status="ACTIVE",
    )
    session.add(org)
    await session.flush()
    org.org_path = f"{parent.org_path}{org.id}/" if parent else f"/{org.id}/"

    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="ORG_UNIT_CREATED",
        resource_type="org_unit",
        resource_id=org.id,
        after_state={
            "org_code": org.org_code,
            "name": org.name,
            "org_type": org.org_type,
            "org_path": org.org_path,
            "depth": org.depth,
        },
    )
    await session.commit()
    return OrgUnitNode(
        id=org.id,
        parent_id=org.parent_id,
        org_code=org.org_code,
        name=org.name,
        org_type=org.org_type,
        org_path=org.org_path,
        depth=org.depth,
        sort_order=org.sort_order,
        leader_user_id=org.leader_user_id,
        status=org.status,
        children=[],
    )


async def update_org_unit(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    org_id: UUID,
    payload: UpdateOrgUnitRequest,
) -> OrgUnitNode:
    org = await session.scalar(
        select(IAMOrgUnit).where(IAMOrgUnit.tenant_id == tenant_id, IAMOrgUnit.id == org_id)
    )
    if not org:
        raise NotFoundError("Organization unit not found")

    before = {
        "parent_id": str(org.parent_id) if org.parent_id else None,
        "name": org.name,
        "org_type": org.org_type,
        "org_path": org.org_path,
        "depth": org.depth,
        "status": org.status,
    }

    if payload.name is not None:
        org.name = payload.name.strip()
    if payload.org_type is not None:
        org.org_type = payload.org_type
    if payload.sort_order is not None:
        org.sort_order = payload.sort_order
    if payload.leader_user_id is not None:
        leader_member = await session.scalar(
            select(IAMTenantMembership).where(
                IAMTenantMembership.tenant_id == tenant_id,
                IAMTenantMembership.user_id == payload.leader_user_id,
                IAMTenantMembership.status == "ACTIVE",
            )
        )
        if not leader_member:
            raise ValidationError("Leader user must be an active member of current tenant")
        org.leader_user_id = payload.leader_user_id
    if payload.status is not None:
        org.status = payload.status

    # Reparenting with cycle check and cascading materialized path refresh
    reparent_requested = payload.move_to_root or (
        payload.parent_id is not None and payload.parent_id != org.parent_id
    )
    if reparent_requested:
        old_path = org.org_path
        if payload.move_to_root:
            new_parent_id = None
            new_path = f"/{org.id}/"
            new_depth = 0
        else:
            assert payload.parent_id is not None
            if payload.parent_id == org.id:
                raise ValidationError("Organization unit cannot be its own parent")
            new_parent = await session.scalar(
                select(IAMOrgUnit).where(
                    IAMOrgUnit.tenant_id == tenant_id,
                    IAMOrgUnit.id == payload.parent_id,
                    IAMOrgUnit.status == "ACTIVE",
                )
            )
            if not new_parent:
                raise NotFoundError("Target parent organization unit not found or archived")
            if new_parent.org_path.startswith(old_path):
                raise ValidationError("Cannot move organization unit under one of its own descendants")
            new_parent_id = new_parent.id
            new_path = f"{new_parent.org_path}{org.id}/"
            new_depth = new_parent.depth + 1

        depth_delta = new_depth - org.depth
        descendants = (
            await session.execute(
                select(IAMOrgUnit).where(
                    IAMOrgUnit.tenant_id == tenant_id,
                    IAMOrgUnit.org_path.like(f"{old_path}%"),
                    IAMOrgUnit.id != org.id,
                )
            )
        ).scalars().all()
        for desc in descendants:
            if desc.depth + depth_delta > 12:
                raise ValidationError("Reparenting would exceed maximum organization depth (12)")
            desc.org_path = new_path + desc.org_path[len(old_path) :]
            desc.depth = desc.depth + depth_delta

        org.parent_id = new_parent_id
        org.org_path = new_path
        org.depth = new_depth

    await session.flush()
    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="ORG_UNIT_UPDATED",
        resource_type="org_unit",
        resource_id=org.id,
        before_state=before,
        after_state={
            "parent_id": str(org.parent_id) if org.parent_id else None,
            "name": org.name,
            "org_type": org.org_type,
            "org_path": org.org_path,
            "depth": org.depth,
            "status": org.status,
        },
    )
    await session.commit()
    return OrgUnitNode(
        id=org.id,
        parent_id=org.parent_id,
        org_code=org.org_code,
        name=org.name,
        org_type=org.org_type,
        org_path=org.org_path,
        depth=org.depth,
        sort_order=org.sort_order,
        leader_user_id=org.leader_user_id,
        status=org.status,
        children=[],
    )


async def archive_org_unit(session: AsyncSession, *, tenant_id: UUID, org_id: UUID) -> dict[str, bool]:
    org = await session.scalar(
        select(IAMOrgUnit).where(IAMOrgUnit.tenant_id == tenant_id, IAMOrgUnit.id == org_id)
    )
    if not org:
        raise NotFoundError("Organization unit not found")

    active_children = int(
        (
            await session.scalar(
                select(func.count(IAMOrgUnit.id)).where(
                    IAMOrgUnit.tenant_id == tenant_id,
                    IAMOrgUnit.parent_id == org.id,
                    IAMOrgUnit.status == "ACTIVE",
                )
            )
        )
        or 0
    )
    if active_children > 0:
        raise ConflictError("Cannot archive organization unit with active child units")

    member_count = int(
        (
            await session.scalar(
                select(func.count(IAMUserOrgUnit.id)).where(
                    IAMUserOrgUnit.tenant_id == tenant_id,
                    IAMUserOrgUnit.org_unit_id == org.id,
                )
            )
        )
        or 0
    )
    if member_count > 0:
        raise ConflictError("Cannot archive organization unit with assigned members; reassign members first")

    org.status = "ARCHIVED"
    await session.flush()
    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="ORG_UNIT_ARCHIVED",
        resource_type="org_unit",
        resource_id=org.id,
        after_state={"org_code": org.org_code, "status": "ARCHIVED"},
    )
    await session.commit()
    return {"archived": True}


async def list_org_members(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    org_id: UUID,
    include_children: bool = True,
) -> list[dict]:
    org = await session.scalar(
        select(IAMOrgUnit).where(IAMOrgUnit.tenant_id == tenant_id, IAMOrgUnit.id == org_id)
    )
    if not org:
        raise NotFoundError("Organization unit not found")

    stmt = (
        select(
            IAMUser.id,
            IAMUser.email,
            IAMUser.display_name,
            IAMTenantMembership.employee_no,
            IAMTenantMembership.status,
            IAMOrgUnit.id.label("org_unit_id"),
            IAMOrgUnit.name.label("org_name"),
            IAMOrgUnit.org_path,
            IAMUserOrgUnit.is_primary,
            IAMUserOrgUnit.position_title,
        )
        .join(IAMTenantMembership, (IAMTenantMembership.user_id == IAMUser.id) & (IAMTenantMembership.tenant_id == tenant_id))
        .join(IAMUserOrgUnit, (IAMUserOrgUnit.user_id == IAMUser.id) & (IAMUserOrgUnit.tenant_id == tenant_id))
        .join(IAMOrgUnit, IAMOrgUnit.id == IAMUserOrgUnit.org_unit_id)
        .where(IAMOrgUnit.tenant_id == tenant_id)
    )
    if include_children:
        stmt = stmt.where(IAMOrgUnit.org_path.like(f"{org.org_path}%"))
    else:
        stmt = stmt.where(IAMOrgUnit.id == org.id)

    rows = (await session.execute(stmt.order_by(IAMOrgUnit.depth.asc(), IAMUser.display_name.asc()))).all()
    return [
        {
            "user_id": str(r.id),
            "email": r.email,
            "display_name": r.display_name,
            "employee_no": r.employee_no,
            "membership_status": r.status,
            "org_unit_id": str(r.org_unit_id),
            "org_name": r.org_name,
            "org_path": r.org_path,
            "is_primary": r.is_primary,
            "position_title": r.position_title,
        }
        for r in rows
    ]
