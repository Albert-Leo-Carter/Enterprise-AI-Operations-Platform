"""Tenant lifecycle, application registration, permission catalog seeding, and tenant bootstrap."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import hash_password, validate_password_strength
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.redis_store import invalidate_tenant_authz_cache
from app.core.rls import apply_async_rls_context
from app.domains.audit_service import record_audit_log
from app.domains.catalog import (
    CANONICAL_PERMISSIONS,
    DEFAULT_APPLICATIONS,
    DEFAULT_TENANT_SOD_POLICIES,
    GROUP_HQ_ROLE_TEMPLATES,
    PLATFORM_ROLE_TEMPLATES,
    PLATFORM_TENANT_CODE,
    TENANT_ROLE_TEMPLATES,
)
from app.domains.signing_service import ensure_active_signing_key
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit
from app.models.platform import (
    IAMApplication,
    IAMPermission,
    IAMTenant,
    IAMTenantApplication,
    IAMUser,
)
from app.models.rbac import IAMRole, IAMRolePermission, IAMSodPolicy, IAMUserRole
from app.schemas.common import PaginatedData
from app.schemas.iam import (
    ApplicationSummary,
    CreateApplicationRequest,
    CreateTenantRequest,
    SubsidiaryOverviewItem,
    SyncPermissionsRequest,
    TenantSummary,
    ToggleTenantAppRequest,
    UpdateTenantSelfRequest,
    UpdateTenantStatusRequest,
)


async def ensure_canonical_catalog(session: AsyncSession) -> tuple[dict[str, IAMApplication], dict[str, IAMPermission]]:
    """Idempotently seed core EAOP applications and standardized permissions."""
    existing_apps = {
        a.app_code: a for a in (await session.execute(select(IAMApplication))).scalars().all()
    }
    for app_spec in DEFAULT_APPLICATIONS:
        code = app_spec["app_code"]
        if code not in existing_apps:
            app_row = IAMApplication(
                app_code=code,
                name=app_spec["name"],
                description=app_spec["description"],
                client_type="FIRST_PARTY",
                status="ACTIVE",
            )
            session.add(app_row)
            existing_apps[code] = app_row
    await session.flush()

    existing_perms = {
        p.code: p for p in (await session.execute(select(IAMPermission))).scalars().all()
    }
    for app_code, perm_list in CANONICAL_PERMISSIONS.items():
        app_row = existing_apps[app_code]
        for code, name, is_sensitive in perm_list:
            if code not in existing_perms:
                _, resource, action = code.split(":", 2)
                perm = IAMPermission(
                    app_id=app_row.id,
                    code=code,
                    resource=resource,
                    action=action,
                    name=name,
                    is_sensitive=is_sensitive,
                    status="ACTIVE",
                )
                session.add(perm)
                existing_perms[code] = perm
    await session.flush()
    await ensure_active_signing_key(session)
    return existing_apps, existing_perms


async def _seed_tenant_roles_and_sod(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    perms_map: dict[str, IAMPermission],
    tenant_type: str = "SUBSIDIARY",
) -> dict[str, IAMRole]:
    templates = dict(TENANT_ROLE_TEMPLATES)
    if tenant_type == "PLATFORM":
        templates.update(PLATFORM_ROLE_TEMPLATES)
    elif tenant_type == "GROUP_HQ":
        templates.update(GROUP_HQ_ROLE_TEMPLATES)
        # Group HQ does not need SUBSIDIARY_HR_LIAISON (it uses GROUP_HR_APPROVER)
        templates.pop("SUBSIDIARY_HR_LIAISON", None)

    existing_roles = {
        r.code: r
        for r in (
            await session.execute(select(IAMRole).where(IAMRole.tenant_id == tenant_id))
        ).scalars().all()
    }

    for code, spec in templates.items():
        role = existing_roles.get(code)
        if not role:
            role = IAMRole(
                tenant_id=tenant_id,
                code=code,
                name=spec["name"],
                description=spec["description"],
                role_scope=spec["role_scope"],
                app_code=spec["app_code"],
                is_system=True,
                is_human_assignable=spec["is_human_assignable"],
                status="ACTIVE",
            )
            session.add(role)
            await session.flush()
            existing_roles[code] = role

            for pcode in spec["permissions"]:
                perm = perms_map.get(pcode)
                if perm:
                    session.add(
                        IAMRolePermission(
                            tenant_id=tenant_id,
                            role_id=role.id,
                            permission_id=perm.id,
                        )
                    )

    if tenant_type != "PLATFORM":
        existing_sod = {
            (s.rule_type, s.left_code, s.right_code)
            for s in (
                await session.execute(select(IAMSodPolicy).where(IAMSodPolicy.tenant_id == tenant_id))
            ).scalars().all()
        }
        for sod in DEFAULT_TENANT_SOD_POLICIES:
            key = (sod["rule_type"], sod["left_code"], sod["right_code"])
            if key not in existing_sod:
                session.add(
                    IAMSodPolicy(
                        tenant_id=tenant_id,
                        name=sod["name"],
                        rule_type=sod["rule_type"],
                        left_code=sod["left_code"],
                        right_code=sod["right_code"],
                        enforcement=sod["enforcement"],
                        is_active=True,
                    )
                )

    await session.flush()
    return existing_roles


async def ensure_platform_tenant(session: AsyncSession) -> IAMTenant:
    """Ensure reserved system `platform` tenant exists (used for platform super-admin & security fallback logs)."""
    apps_map, perms_map = await ensure_canonical_catalog(session)
    tenant = await session.scalar(select(IAMTenant).where(IAMTenant.tenant_code == PLATFORM_TENANT_CODE))
    if not tenant:
        tenant = IAMTenant(
            tenant_code=PLATFORM_TENANT_CODE,
            name="EAOP 集团平台控制面",
            tenant_type="PLATFORM",
            parent_tenant_id=None,
            status="ACTIVE",
            is_system_tenant=True,
        )
        session.add(tenant)
        await session.flush()
        session.add(
            IAMTenantApplication(
                tenant_id=tenant.id,
                app_id=apps_map["eaop_iam"].id,
                status="ACTIVE",
            )
        )
        await apply_async_rls_context(session, tenant.id, allow_switch=True)
        await _seed_tenant_roles_and_sod(
            session, tenant_id=tenant.id, perms_map=perms_map, tenant_type="PLATFORM"
        )
        await session.flush()
    return tenant


async def bootstrap_platform_admin(
    session: AsyncSession,
    *,
    admin_email: str,
    admin_name: str,
    admin_password: str,
    actor_id: str = "cli:init_platform",
) -> tuple[IAMTenant, IAMUser]:
    """Idempotently initialize the platform tenant and PLATFORM_SUPER_ADMIN account (CLI / test bootstrap)."""
    apps_map, perms_map = await ensure_canonical_catalog(session)
    tenant = await ensure_platform_tenant(session)
    await apply_async_rls_context(session, tenant.id, allow_switch=True)
    roles_map = await _seed_tenant_roles_and_sod(
        session, tenant_id=tenant.id, perms_map=perms_map, tenant_type="PLATFORM"
    )

    root_org = await session.scalar(
        select(IAMOrgUnit).where(IAMOrgUnit.tenant_id == tenant.id, IAMOrgUnit.org_code == "PLATFORM_HQ")
    )
    if not root_org:
        root_org = IAMOrgUnit(
            tenant_id=tenant.id,
            parent_id=None,
            org_code="PLATFORM_HQ",
            name="集团数字平台中心",
            org_type="GROUP",
            org_path="/",
            depth=0,
            sort_order=0,
            status="ACTIVE",
        )
        session.add(root_org)
        await session.flush()
        root_org.org_path = f"/{root_org.id}/"

    email_norm = admin_email.strip().lower()
    validate_password_strength(admin_password, tenant.security_policy)
    user = await session.scalar(select(IAMUser).where(IAMUser.email == email_norm))
    if not user:
        user = IAMUser(
            email=email_norm,
            display_name=admin_name.strip(),
            password_hash=hash_password(admin_password),
            identity_type="HUMAN",
            home_tenant_id=tenant.id,
            status="ACTIVE",
        )
        session.add(user)
        await session.flush()

    membership = await session.scalar(
        select(IAMTenantMembership).where(
            IAMTenantMembership.tenant_id == tenant.id, IAMTenantMembership.user_id == user.id
        )
    )
    if not membership:
        session.add(IAMTenantMembership(tenant_id=tenant.id, user_id=user.id, status="ACTIVE"))

    user_org = await session.scalar(
        select(IAMUserOrgUnit).where(
            IAMUserOrgUnit.tenant_id == tenant.id, IAMUserOrgUnit.user_id == user.id
        )
    )
    if not user_org:
        session.add(
            IAMUserOrgUnit(
                tenant_id=tenant.id,
                user_id=user.id,
                org_unit_id=root_org.id,
                is_primary=True,
                position_title="Platform Super Admin",
            )
        )

    super_role = roles_map["PLATFORM_SUPER_ADMIN"]
    existing_binding = await session.scalar(
        select(IAMUserRole).where(
            IAMUserRole.tenant_id == tenant.id,
            IAMUserRole.user_id == user.id,
            IAMUserRole.role_id == super_role.id,
            IAMUserRole.org_scope_key == "*",
        )
    )
    if not existing_binding:
        session.add(
            IAMUserRole(
                tenant_id=tenant.id,
                user_id=user.id,
                role_id=super_role.id,
                org_unit_id=None,
                org_scope_key="*",
                data_scope="ALL_TENANT",
            )
        )

    await record_audit_log(
        session,
        tenant_id=tenant.id,
        actor_type="SYSTEM",
        actor_id=actor_id,
        action="PLATFORM_BOOTSTRAPPED",
        resource_type="tenant",
        resource_id=tenant.id,
        after_state={"tenant_code": tenant.tenant_code, "admin_email": email_norm},
    )
    await session.commit()
    return tenant, user


async def create_tenant(
    session: AsyncSession,
    *,
    payload: CreateTenantRequest,
    actor_user_id: UUID | None = None,
) -> TenantSummary:
    """Create a business tenant + root org + canonical roles + default SoD + initial TENANT_ADMIN in one transaction."""
    tenant_code = payload.tenant_code.strip()
    if tenant_code.lower() == PLATFORM_TENANT_CODE:
        raise ConflictError("Tenant code 'platform' is reserved")
    if await session.scalar(select(IAMTenant).where(IAMTenant.tenant_code == tenant_code)):
        raise ConflictError(f"Tenant code '{tenant_code}' already exists")

    apps_map, perms_map = await ensure_canonical_catalog(session)
    enabled_codes = sorted(set(["eaop_iam", *[c.strip().lower() for c in payload.enabled_app_codes]]))
    for code in enabled_codes:
        if code not in apps_map:
            raise ValidationError(f"Unknown application code: {code}")

    if payload.tenant_type == "GROUP_HQ" and payload.parent_tenant_id is not None:
        raise ValidationError("GROUP_HQ tenant cannot specify a parent_tenant_id")
    if payload.parent_tenant_id is not None:
        parent_tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == payload.parent_tenant_id))
        if not parent_tenant or parent_tenant.tenant_type != "GROUP_HQ":
            raise ValidationError("SUBSIDIARY parent_tenant_id must reference an existing GROUP_HQ tenant")

    tenant = IAMTenant(
        tenant_code=tenant_code,
        name=payload.tenant_name.strip(),
        tenant_type=payload.tenant_type,
        parent_tenant_id=payload.parent_tenant_id,
        status=payload.status,
        is_system_tenant=False,
    )
    session.add(tenant)
    await session.flush()

    validate_password_strength(payload.admin_password, tenant.security_policy)

    for code in enabled_codes:
        session.add(
            IAMTenantApplication(
                tenant_id=tenant.id,
                app_id=apps_map[code].id,
                status="ACTIVE",
            )
        )

    # Switch RLS to newly created tenant to seed its isolated rows cleanly
    await apply_async_rls_context(session, tenant.id, allow_switch=True)
    roles_map = await _seed_tenant_roles_and_sod(
        session, tenant_id=tenant.id, perms_map=perms_map, tenant_type=tenant.tenant_type
    )

    root_org = IAMOrgUnit(
        tenant_id=tenant.id,
        parent_id=None,
        org_code="HQ",
        name=f"{tenant.name}总部",
        org_type="GROUP" if tenant.tenant_type == "GROUP_HQ" else "SUBSIDIARY",
        org_path="/",
        depth=0,
        sort_order=0,
        status="ACTIVE",
    )
    session.add(root_org)
    await session.flush()
    root_org.org_path = f"/{root_org.id}/"

    email_norm = payload.admin_email.strip().lower()
    user = await session.scalar(select(IAMUser).where(IAMUser.email == email_norm))
    if not user:
        user = IAMUser(
            email=email_norm,
            display_name=payload.admin_name.strip(),
            password_hash=hash_password(payload.admin_password),
            identity_type="HUMAN",
            home_tenant_id=tenant.id,
            status="ACTIVE",
        )
        session.add(user)
        await session.flush()

    session.add(IAMTenantMembership(tenant_id=tenant.id, user_id=user.id, status="ACTIVE"))
    session.add(
        IAMUserOrgUnit(
            tenant_id=tenant.id,
            user_id=user.id,
            org_unit_id=root_org.id,
            is_primary=True,
            position_title="Group Admin" if tenant.tenant_type == "GROUP_HQ" else "Tenant Admin",
        )
    )
    initial_role_code = "GROUP_ADMIN" if tenant.tenant_type == "GROUP_HQ" else "TENANT_ADMIN"
    session.add(
        IAMUserRole(
            tenant_id=tenant.id,
            user_id=user.id,
            role_id=roles_map[initial_role_code].id,
            org_unit_id=None,
            org_scope_key="*",
            data_scope="ALL_TENANT",
            granted_by=actor_user_id,
        )
    )

    await record_audit_log(
        session,
        tenant_id=tenant.id,
        actor_type="USER" if actor_user_id else "SYSTEM",
        actor_id=str(actor_user_id) if actor_user_id else "system:tenant_create",
        action="TENANT_CREATED",
        resource_type="tenant",
        resource_id=tenant.id,
        after_state={
            "tenant_code": tenant.tenant_code,
            "tenant_type": tenant.tenant_type,
            "parent_tenant_id": str(tenant.parent_tenant_id) if tenant.parent_tenant_id else None,
            "status": tenant.status,
            "enabled_apps": enabled_codes,
            "admin_email": email_norm,
        },
    )
    await session.commit()
    return TenantSummary(
        id=tenant.id,
        tenant_code=tenant.tenant_code,
        name=tenant.name,
        tenant_type=tenant.tenant_type,
        parent_tenant_id=tenant.parent_tenant_id,
        status=tenant.status,
        is_system_tenant=tenant.is_system_tenant,
        security_policy=dict(tenant.security_policy or {}),
        enabled_apps=enabled_codes,
        created_at=tenant.created_at,
    )


async def _enabled_app_codes_for_tenant(session: AsyncSession, tenant_id: UUID) -> list[str]:
    rows = (
        await session.execute(
            select(IAMApplication.app_code)
            .join(IAMTenantApplication, IAMTenantApplication.app_id == IAMApplication.id)
            .where(
                IAMTenantApplication.tenant_id == tenant_id,
                IAMTenantApplication.status == "ACTIVE",
                IAMApplication.status == "ACTIVE",
            )
        )
    ).scalars().all()
    return sorted(set(rows))


async def list_tenants(
    session: AsyncSession, *, status: str | None = None, page: int = 1, page_size: int = 20
) -> PaginatedData[TenantSummary]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    stmt = select(IAMTenant)
    count_stmt = select(func.count(IAMTenant.id))
    if status:
        stmt = stmt.where(IAMTenant.status == status)
        count_stmt = count_stmt.where(IAMTenant.status == status)

    total = int((await session.scalar(count_stmt)) or 0)
    rows = (
        await session.execute(
            stmt.order_by(IAMTenant.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()

    items: list[TenantSummary] = []
    for t in rows:
        enabled = await _enabled_app_codes_for_tenant(session, t.id)
        items.append(
            TenantSummary(
                id=t.id,
                tenant_code=t.tenant_code,
                name=t.name,
                tenant_type=t.tenant_type,
                parent_tenant_id=t.parent_tenant_id,
                status=t.status,
                is_system_tenant=t.is_system_tenant,
                security_policy=dict(t.security_policy or {}),
                enabled_apps=enabled,
                created_at=t.created_at,
            )
        )
    return PaginatedData(items=items, total=total, page=page, page_size=page_size)


async def get_tenant_summary(session: AsyncSession, tenant_id: UUID) -> TenantSummary:
    t = await session.scalar(select(IAMTenant).where(IAMTenant.id == tenant_id))
    if not t:
        raise NotFoundError("Tenant not found")
    return TenantSummary(
        id=t.id,
        tenant_code=t.tenant_code,
        name=t.name,
        tenant_type=t.tenant_type,
        parent_tenant_id=t.parent_tenant_id,
        status=t.status,
        is_system_tenant=t.is_system_tenant,
        security_policy=dict(t.security_policy or {}),
        enabled_apps=await _enabled_app_codes_for_tenant(session, t.id),
        created_at=t.created_at,
    )


async def list_hq_subsidiaries(session: AsyncSession, *, hq_tenant_id: UUID) -> list[SubsidiaryOverviewItem]:
    """Return real-time operational overview of direct child subsidiaries for an authorized GROUP_HQ tenant."""
    from app.models.personnel_change import IAMPersonnelChangeRequest

    subs = (
        await session.execute(
            select(IAMTenant)
            .where(
                IAMTenant.parent_tenant_id == hq_tenant_id,
                IAMTenant.tenant_type == "SUBSIDIARY",
            )
            .order_by(IAMTenant.created_at.desc())
        )
    ).scalars().all()

    items: list[SubsidiaryOverviewItem] = []
    for sub in subs:
        await apply_async_rls_context(session, sub.id, allow_switch=True)
        user_count = int(
            (
                await session.scalar(
                    select(func.count(IAMTenantMembership.id)).where(
                        IAMTenantMembership.tenant_id == sub.id,
                        IAMTenantMembership.status != "REMOVED",
                    )
                )
            )
            or 0
        )
        active_user_count = int(
            (
                await session.scalar(
                    select(func.count(IAMTenantMembership.id)).where(
                        IAMTenantMembership.tenant_id == sub.id,
                        IAMTenantMembership.status == "ACTIVE",
                    )
                )
            )
            or 0
        )
        org_count = int(
            (
                await session.scalar(
                    select(func.count(IAMOrgUnit.id)).where(
                        IAMOrgUnit.tenant_id == sub.id,
                        IAMOrgUnit.status == "ACTIVE",
                    )
                )
            )
            or 0
        )
        pending_pcr = int(
            (
                await session.scalar(
                    select(func.count(IAMPersonnelChangeRequest.id)).where(
                        IAMPersonnelChangeRequest.hq_tenant_id == hq_tenant_id,
                        IAMPersonnelChangeRequest.status == "PENDING",
                        (IAMPersonnelChangeRequest.source_tenant_id == sub.id)
                        | (IAMPersonnelChangeRequest.target_tenant_id == sub.id),
                    )
                )
            )
            or 0
        )
        items.append(
            SubsidiaryOverviewItem(
                id=sub.id,
                tenant_code=sub.tenant_code,
                name=sub.name,
                status=sub.status,
                enabled_apps=await _enabled_app_codes_for_tenant(session, sub.id),
                user_count=user_count,
                active_user_count=active_user_count,
                org_count=org_count,
                pending_personnel_changes=pending_pcr,
                created_at=sub.created_at,
            )
        )
    await apply_async_rls_context(session, hq_tenant_id, allow_switch=True)
    return items


async def update_tenant_status(
    session: AsyncSession,
    *,
    target_tenant_id: UUID,
    payload: UpdateTenantStatusRequest,
    audit_tenant_id: UUID,
) -> TenantSummary:
    tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == target_tenant_id))
    if not tenant:
        raise NotFoundError("Tenant not found")
    if tenant.is_system_tenant and payload.status != "ACTIVE":
        raise ConflictError("System platform tenant cannot be suspended or archived")

    before_status = tenant.status
    tenant.status = payload.status
    await session.flush()
    invalidate_tenant_authz_cache(tenant.id)

    await record_audit_log(
        session,
        tenant_id=audit_tenant_id,
        action="TENANT_STATUS_UPDATED",
        resource_type="tenant",
        resource_id=tenant.id,
        before_state={"status": before_status},
        after_state={"status": tenant.status},
    )
    await session.commit()
    return await get_tenant_summary(session, tenant.id)


async def update_current_tenant(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    payload: UpdateTenantSelfRequest,
) -> TenantSummary:
    tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == tenant_id))
    if not tenant:
        raise NotFoundError("Tenant not found")

    before = {"name": tenant.name, "security_policy": dict(tenant.security_policy or {})}
    if payload.name is not None:
        tenant.name = payload.name.strip()
    if payload.security_policy is not None:
        merged = dict(tenant.security_policy or {})
        merged.update(payload.security_policy)
        min_len = int(merged.get("password_min_length", 8))
        tok_ttl = int(merged.get("access_token_expire_minutes", 15))
        if min_len < 8 or min_len > 64:
            raise ValidationError("password_min_length must be between 8 and 64")
        if tok_ttl < 5 or tok_ttl > 60:
            raise ValidationError("access_token_expire_minutes must be between 5 and 60")
        tenant.security_policy = merged

    await session.flush()
    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="TENANT_POLICY_UPDATED",
        resource_type="tenant",
        resource_id=tenant.id,
        before_state=before,
        after_state={"name": tenant.name, "security_policy": dict(tenant.security_policy or {})},
    )
    await session.commit()
    return await get_tenant_summary(session, tenant.id)


async def toggle_tenant_application(
    session: AsyncSession,
    *,
    target_tenant_id: UUID,
    app_code: str,
    payload: ToggleTenantAppRequest,
    audit_tenant_id: UUID,
) -> TenantSummary:
    tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == target_tenant_id))
    if not tenant:
        raise NotFoundError("Tenant not found")
    app_row = await session.scalar(select(IAMApplication).where(IAMApplication.app_code == app_code.lower()))
    if not app_row:
        raise NotFoundError(f"Application '{app_code}' not found")
    if app_row.app_code == "eaop_iam" and payload.status != "ACTIVE":
        raise ConflictError("Core application 'eaop_iam' cannot be disabled")

    binding = await session.scalar(
        select(IAMTenantApplication).where(
            IAMTenantApplication.tenant_id == tenant.id, IAMTenantApplication.app_id == app_row.id
        )
    )
    before_status = binding.status if binding else "NOT_ENABLED"
    if not binding:
        binding = IAMTenantApplication(
            tenant_id=tenant.id,
            app_id=app_row.id,
            status=payload.status,
            app_config=payload.app_config or {},
        )
        session.add(binding)
    else:
        binding.status = payload.status
        if payload.app_config is not None:
            binding.app_config = payload.app_config

    await session.flush()
    invalidate_tenant_authz_cache(tenant.id)
    await record_audit_log(
        session,
        tenant_id=audit_tenant_id,
        action="TENANT_APP_UPDATED",
        resource_type="tenant_application",
        resource_id=tenant.id,
        before_state={"app_code": app_row.app_code, "status": before_status},
        after_state={"app_code": app_row.app_code, "status": payload.status},
    )
    await session.commit()
    return await get_tenant_summary(session, tenant.id)


async def list_applications(session: AsyncSession) -> list[ApplicationSummary]:
    rows = (await session.execute(select(IAMApplication).order_by(IAMApplication.app_code.asc()))).scalars().all()
    return [
        ApplicationSummary(
            id=a.id,
            app_code=a.app_code,
            name=a.name,
            description=a.description,
            client_type=a.client_type,
            callback_urls=list(a.callback_urls or []),
            status=a.status,
            created_at=a.created_at,
        )
        for a in rows
    ]


async def create_application(
    session: AsyncSession, *, payload: CreateApplicationRequest, audit_tenant_id: UUID
) -> ApplicationSummary:
    code = payload.app_code.strip().lower()
    if await session.scalar(select(IAMApplication).where(IAMApplication.app_code == code)):
        raise ConflictError(f"Application '{code}' already exists")
    app_row = IAMApplication(
        app_code=code,
        name=payload.name.strip(),
        description=payload.description,
        client_type=payload.client_type,
        callback_urls=payload.callback_urls,
        status="ACTIVE",
    )
    session.add(app_row)
    await session.flush()
    await record_audit_log(
        session,
        tenant_id=audit_tenant_id,
        action="APPLICATION_REGISTERED",
        resource_type="application",
        resource_id=app_row.id,
        after_state={"app_code": app_row.app_code, "name": app_row.name},
    )
    await session.commit()
    return ApplicationSummary(
        id=app_row.id,
        app_code=app_row.app_code,
        name=app_row.name,
        description=app_row.description,
        client_type=app_row.client_type,
        callback_urls=list(app_row.callback_urls or []),
        status=app_row.status,
        created_at=app_row.created_at,
    )


async def sync_application_permissions(
    session: AsyncSession,
    *,
    app_code: str,
    payload: SyncPermissionsRequest,
    audit_tenant_id: UUID,
) -> dict[str, int]:
    norm_app = app_code.strip().lower()
    app_row = await session.scalar(select(IAMApplication).where(IAMApplication.app_code == norm_app))
    if not app_row:
        raise NotFoundError(f"Application '{norm_app}' not found")

    expected_prefix = "iam:" if norm_app == "eaop_iam" else f"{norm_app}:"
    existing = {
        p.code: p
        for p in (
            await session.execute(select(IAMPermission).where(IAMPermission.app_id == app_row.id))
        ).scalars().all()
    }
    created = 0
    updated = 0
    for spec in payload.permissions:
        if not spec.code.startswith(expected_prefix):
            raise ValidationError(f"Permission '{spec.code}' must start with '{expected_prefix}'")
        _, resource, action = spec.code.split(":", 2)
        if spec.code in existing:
            p = existing[spec.code]
            p.name = spec.name
            p.description = spec.description
            p.is_sensitive = spec.is_sensitive
            p.status = "ACTIVE"
            updated += 1
        else:
            session.add(
                IAMPermission(
                    app_id=app_row.id,
                    code=spec.code,
                    resource=resource,
                    action=action,
                    name=spec.name,
                    description=spec.description,
                    is_sensitive=spec.is_sensitive,
                    status="ACTIVE",
                )
            )
            created += 1

    await session.flush()
    await record_audit_log(
        session,
        tenant_id=audit_tenant_id,
        action="APP_PERMISSIONS_SYNCED",
        resource_type="application",
        resource_id=app_row.id,
        after_state={"app_code": norm_app, "created": created, "updated": updated},
    )
    await session.commit()
    return {"created": created, "updated": updated}
