"""RBAC role/permission management, static SoD enforcement, and live effective authorization resolver."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import compute_permissions_version
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, SodViolationError, ValidationError
from app.core.redis_store import (
    get_authz_snapshot,
    invalidate_tenant_authz_cache,
    set_authz_snapshot,
)
from app.domains.audit_service import record_audit_log
from app.domains.catalog import GROUP_HQ_SUPERVISORY_PERMISSIONS
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit
from app.models.platform import (
    IAMApplication,
    IAMPermission,
    IAMTenant,
    IAMTenantApplication,
    IAMUser,
)
from app.models.rbac import IAMRole, IAMRolePermission, IAMSodPolicy, IAMUserRole
from app.schemas.iam import (
    CreateRoleRequest,
    CreateSodPolicyRequest,
    EffectiveAuthzResponse,
    InternalAuthzCheckRequest,
    InternalAuthzCheckResponse,
    PermissionSummary,
    ReplaceRolePermissionsRequest,
    RoleSummary,
    SodPolicySummary,
    UpdateRoleRequest,
)

# Permissions strictly forbidden from being assigned to SUBSIDIARY roles
_PLATFORM_ONLY_PERMISSIONS = frozenset({"iam:platform:manage_tenants", "iam:platform:manage_apps"})
_HQ_ONLY_PERMISSIONS = frozenset({"iam:group:switch_subsidiary", "iam:personnel_change:approve"})


def _validate_permission_allowed_for_tenant_type(tenant_type: str, perm_codes: list[str]) -> None:
    p_set = set(perm_codes)
    if tenant_type != "PLATFORM" and (p_set & _PLATFORM_ONLY_PERMISSIONS):
        raise ForbiddenError(
            "Platform-level permissions cannot be assigned inside non-platform tenants"
        )
    if tenant_type == "SUBSIDIARY" and (p_set & _HQ_ONLY_PERMISSIONS):
        raise ForbiddenError(
            "Group HQ switching and personnel approval permissions are strictly forbidden in SUBSIDIARY tenants"
        )


async def list_available_permissions(
    session: AsyncSession, *, tenant_id: UUID, tenant_type: str, app_code: str | None = None
) -> list[PermissionSummary]:
    """List permissions strictly within apps enabled for current tenant & allowed for tenant tier."""
    stmt = (
        select(IAMPermission, IAMApplication.app_code)
        .join(IAMApplication, IAMApplication.id == IAMPermission.app_id)
        .join(
            IAMTenantApplication,
            (IAMTenantApplication.app_id == IAMApplication.id)
            & (IAMTenantApplication.tenant_id == tenant_id)
            & (IAMTenantApplication.status == "ACTIVE"),
        )
        .where(IAMPermission.status == "ACTIVE", IAMApplication.status == "ACTIVE")
    )
    if app_code:
        stmt = stmt.where(IAMApplication.app_code == app_code.lower())

    rows = (await session.execute(stmt.order_by(IAMApplication.app_code.asc(), IAMPermission.code.asc()))).all()
    results: list[PermissionSummary] = []
    for perm, acode in rows:
        if tenant_type != "PLATFORM" and perm.code in _PLATFORM_ONLY_PERMISSIONS:
            continue
        if tenant_type == "SUBSIDIARY" and perm.code in _HQ_ONLY_PERMISSIONS:
            continue
        results.append(
            PermissionSummary(
                id=perm.id,
                app_code=acode,
                code=perm.code,
                resource=perm.resource,
                action=perm.action,
                name=perm.name,
                description=perm.description,
                is_sensitive=perm.is_sensitive,
                status=perm.status,
            )
        )
    return results


async def _load_role_permission_codes(session: AsyncSession, tenant_id: UUID, role_ids: list[UUID]) -> dict[UUID, list[str]]:
    if not role_ids:
        return {}
    rows = (
        await session.execute(
            select(IAMRolePermission.role_id, IAMPermission.code)
            .join(IAMPermission, IAMPermission.id == IAMRolePermission.permission_id)
            .where(
                IAMRolePermission.tenant_id == tenant_id,
                IAMRolePermission.role_id.in_(role_ids),
                IAMPermission.status == "ACTIVE",
            )
        )
    ).all()
    mapping: dict[UUID, list[str]] = {rid: [] for rid in role_ids}
    for rid, pcode in rows:
        mapping.setdefault(rid, []).append(pcode)
    for rid in mapping:
        mapping[rid] = sorted(set(mapping[rid]))
    return mapping


async def list_roles(session: AsyncSession, *, tenant_id: UUID) -> list[RoleSummary]:
    roles = (
        await session.execute(
            select(IAMRole).where(IAMRole.tenant_id == tenant_id).order_by(IAMRole.is_system.desc(), IAMRole.code.asc())
        )
    ).scalars().all()
    perm_map = await _load_role_permission_codes(session, tenant_id, [r.id for r in roles])
    return [
        RoleSummary(
            id=r.id,
            code=r.code,
            name=r.name,
            description=r.description,
            role_scope=r.role_scope,
            app_code=r.app_code,
            is_system=r.is_system,
            is_human_assignable=r.is_human_assignable,
            status=r.status,
            permissions=perm_map.get(r.id, []),
        )
        for r in roles
    ]


async def create_role(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    tenant_type: str,
    actor_permissions: frozenset[str],
    payload: CreateRoleRequest,
) -> RoleSummary:
    code = payload.code.strip().upper()
    if await session.scalar(select(IAMRole).where(IAMRole.tenant_id == tenant_id, IAMRole.code == code)):
        raise ConflictError(f"Role code '{code}' already exists in tenant")

    perm_codes = sorted(set(payload.permission_codes))
    _validate_permission_allowed_for_tenant_type(tenant_type, perm_codes)

    # Anti-privilege-escalation: actor cannot grant permissions they do not hold
    # unless they are PLATFORM_SUPER_ADMIN
    if "iam:platform:manage_tenants" not in actor_permissions:
        missing = [p for p in perm_codes if p not in actor_permissions]
        if missing:
            raise ForbiddenError(f"Cannot grant permissions outside your own authority: {', '.join(missing)}")

    perms_by_code = {
        p.code: p
        for p in (
            await session.execute(select(IAMPermission).where(IAMPermission.code.in_(perm_codes)))
        ).scalars().all()
    } if perm_codes else {}
    unknown = [p for p in perm_codes if p not in perms_by_code]
    if unknown:
        raise ValidationError(f"Unknown permission codes: {', '.join(unknown)}")

    role = IAMRole(
        tenant_id=tenant_id,
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        role_scope="APPLICATION" if payload.app_code else "TENANT",
        app_code=payload.app_code.lower() if payload.app_code else None,
        is_system=False,
        is_human_assignable=True,
        status="ACTIVE",
    )
    session.add(role)
    await session.flush()

    for pcode in perm_codes:
        session.add(
            IAMRolePermission(
                tenant_id=tenant_id,
                role_id=role.id,
                permission_id=perms_by_code[pcode].id,
            )
        )

    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="ROLE_CREATED",
        resource_type="role",
        resource_id=role.id,
        after_state={"code": role.code, "name": role.name, "permissions": perm_codes},
    )
    await session.commit()
    return RoleSummary(
        id=role.id,
        code=role.code,
        name=role.name,
        description=role.description,
        role_scope=role.role_scope,
        app_code=role.app_code,
        is_system=role.is_system,
        is_human_assignable=role.is_human_assignable,
        status=role.status,
        permissions=perm_codes,
    )


async def update_role(
    session: AsyncSession, *, tenant_id: UUID, role_id: UUID, payload: UpdateRoleRequest
) -> RoleSummary:
    role = await session.scalar(select(IAMRole).where(IAMRole.tenant_id == tenant_id, IAMRole.id == role_id))
    if not role:
        raise NotFoundError("Role not found")
    if role.is_system and payload.status == "DISABLED":
        raise ConflictError("Built-in system roles cannot be disabled")

    before = {"name": role.name, "description": role.description, "status": role.status}
    if payload.name is not None:
        role.name = payload.name.strip()
    if payload.description is not None:
        role.description = payload.description
    if payload.status is not None:
        role.status = payload.status

    await session.flush()
    invalidate_tenant_authz_cache(tenant_id)
    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="ROLE_UPDATED",
        resource_type="role",
        resource_id=role.id,
        before_state=before,
        after_state={"name": role.name, "description": role.description, "status": role.status},
    )
    await session.commit()
    perm_map = await _load_role_permission_codes(session, tenant_id, [role.id])
    return RoleSummary(
        id=role.id,
        code=role.code,
        name=role.name,
        description=role.description,
        role_scope=role.role_scope,
        app_code=role.app_code,
        is_system=role.is_system,
        is_human_assignable=role.is_human_assignable,
        status=role.status,
        permissions=perm_map.get(role.id, []),
    )


async def delete_role(session: AsyncSession, *, tenant_id: UUID, role_id: UUID) -> dict[str, bool]:
    role = await session.scalar(select(IAMRole).where(IAMRole.tenant_id == tenant_id, IAMRole.id == role_id))
    if not role:
        raise NotFoundError("Role not found")
    if role.is_system:
        raise ConflictError("Built-in system roles cannot be deleted")

    bound_count = int(
        (
            await session.scalar(
                select(func.count(IAMUserRole.id)).where(
                    IAMUserRole.tenant_id == tenant_id, IAMUserRole.role_id == role.id
                )
            )
        )
        or 0
    )
    if bound_count > 0:
        raise ConflictError("Cannot delete role while users are still assigned to it")

    code = role.code
    await session.delete(role)
    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="ROLE_DELETED",
        resource_type="role",
        resource_id=role_id,
        before_state={"code": code},
    )
    await session.commit()
    return {"deleted": True}


async def replace_role_permissions(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    tenant_type: str,
    role_id: UUID,
    actor_permissions: frozenset[str],
    payload: ReplaceRolePermissionsRequest,
) -> RoleSummary:
    role = await session.scalar(select(IAMRole).where(IAMRole.tenant_id == tenant_id, IAMRole.id == role_id))
    if not role:
        raise NotFoundError("Role not found")
    if role.code == "SYSTEM_AI_AGENT":
        raise ConflictError("SYSTEM_AI_AGENT permissions are immutable security guardrails")

    perm_codes = sorted(set(payload.permission_codes))
    _validate_permission_allowed_for_tenant_type(tenant_type, perm_codes)

    if "iam:platform:manage_tenants" not in actor_permissions:
        missing = [p for p in perm_codes if p not in actor_permissions]
        if missing:
            raise ForbiddenError(f"Cannot grant permissions outside your own authority: {', '.join(missing)}")

    # Enforce static SoD on the single role itself (e.g., cannot give TENANT_ADMIN finance approval perms)
    await enforce_static_sod(
        session,
        tenant_id=tenant_id,
        candidate_role_codes={role.code},
        candidate_perm_codes=set(perm_codes),
    )

    perms_by_code = {
        p.code: p
        for p in (
            await session.execute(select(IAMPermission).where(IAMPermission.code.in_(perm_codes)))
        ).scalars().all()
    } if perm_codes else {}
    unknown = [p for p in perm_codes if p not in perms_by_code]
    if unknown:
        raise ValidationError(f"Unknown permission codes: {', '.join(unknown)}")

    before_map = await _load_role_permission_codes(session, tenant_id, [role.id])
    await session.execute(
        delete(IAMRolePermission).where(
            IAMRolePermission.tenant_id == tenant_id, IAMRolePermission.role_id == role.id
        )
    )
    for pcode in perm_codes:
        session.add(
            IAMRolePermission(
                tenant_id=tenant_id,
                role_id=role.id,
                permission_id=perms_by_code[pcode].id,
            )
        )

    await session.flush()
    invalidate_tenant_authz_cache(tenant_id)
    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="ROLE_PERMISSIONS_UPDATED",
        resource_type="role",
        resource_id=role.id,
        before_state={"permissions": before_map.get(role.id, [])},
        after_state={"permissions": perm_codes},
    )
    await session.commit()
    return RoleSummary(
        id=role.id,
        code=role.code,
        name=role.name,
        description=role.description,
        role_scope=role.role_scope,
        app_code=role.app_code,
        is_system=role.is_system,
        is_human_assignable=role.is_human_assignable,
        status=role.status,
        permissions=perm_codes,
    )


async def enforce_static_sod(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    candidate_role_codes: set[str],
    candidate_perm_codes: set[str],
) -> None:
    """Validate candidate roles and permissions against active tenant SoD policies."""
    policies = (
        await session.execute(
            select(IAMSodPolicy).where(
                IAMSodPolicy.tenant_id == tenant_id,
                IAMSodPolicy.is_active.is_(True),
            )
        )
    ).scalars().all()
    for pol in policies:
        if pol.enforcement != "BLOCK":
            continue
        if pol.rule_type == "MUTUALLY_EXCLUSIVE_ROLES":
            if pol.left_code in candidate_role_codes and pol.right_code in candidate_role_codes:
                raise SodViolationError(
                    f"SoD policy '{pol.name}' forbids combining roles '{pol.left_code}' and '{pol.right_code}'"
                )
        elif pol.rule_type == "MUTUALLY_EXCLUSIVE_PERMS":
            if pol.left_code in candidate_perm_codes and pol.right_code in candidate_perm_codes:
                raise SodViolationError(
                    f"SoD policy '{pol.name}' forbids combining permissions '{pol.left_code}' and '{pol.right_code}'"
                )


async def list_sod_policies(session: AsyncSession, *, tenant_id: UUID) -> list[SodPolicySummary]:
    rows = (
        await session.execute(
            select(IAMSodPolicy).where(IAMSodPolicy.tenant_id == tenant_id).order_by(IAMSodPolicy.created_at.desc())
        )
    ).scalars().all()
    return [
        SodPolicySummary(
            id=r.id,
            name=r.name,
            rule_type=r.rule_type,
            left_code=r.left_code,
            right_code=r.right_code,
            enforcement=r.enforcement,
            is_active=r.is_active,
            created_at=r.created_at,
        )
        for r in rows
    ]


async def create_sod_policy(
    session: AsyncSession, *, tenant_id: UUID, payload: CreateSodPolicyRequest
) -> SodPolicySummary:
    if payload.left_code.strip() == payload.right_code.strip():
        raise ValidationError("SoD left_code and right_code must be distinct")
    existing = await session.scalar(
        select(IAMSodPolicy).where(
            IAMSodPolicy.tenant_id == tenant_id,
            IAMSodPolicy.rule_type == payload.rule_type,
            IAMSodPolicy.left_code == payload.left_code.strip(),
            IAMSodPolicy.right_code == payload.right_code.strip(),
        )
    )
    if existing:
        raise ConflictError("Identical SoD policy already exists")

    pol = IAMSodPolicy(
        tenant_id=tenant_id,
        name=payload.name.strip(),
        rule_type=payload.rule_type,
        left_code=payload.left_code.strip(),
        right_code=payload.right_code.strip(),
        enforcement=payload.enforcement,
        is_active=True,
    )
    session.add(pol)
    await session.flush()
    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="SOD_POLICY_CREATED",
        resource_type="sod_policy",
        resource_id=pol.id,
        after_state={
            "name": pol.name,
            "rule_type": pol.rule_type,
            "left_code": pol.left_code,
            "right_code": pol.right_code,
            "enforcement": pol.enforcement,
        },
    )
    await session.commit()
    return SodPolicySummary(
        id=pol.id,
        name=pol.name,
        rule_type=pol.rule_type,
        left_code=pol.left_code,
        right_code=pol.right_code,
        enforcement=pol.enforcement,
        is_active=pol.is_active,
        created_at=pol.created_at,
    )


async def delete_sod_policy(session: AsyncSession, *, tenant_id: UUID, policy_id: UUID) -> dict[str, bool]:
    pol = await session.scalar(
        select(IAMSodPolicy).where(IAMSodPolicy.tenant_id == tenant_id, IAMSodPolicy.id == policy_id)
    )
    if not pol:
        raise NotFoundError("SoD policy not found")
    snap = {"name": pol.name, "left_code": pol.left_code, "right_code": pol.right_code}
    await session.delete(pol)
    await record_audit_log(
        session,
        tenant_id=tenant_id,
        action="SOD_POLICY_DELETED",
        resource_type="sod_policy",
        resource_id=policy_id,
        before_state=snap,
    )
    await session.commit()
    return {"deleted": True}


async def load_live_user_authz(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    app_code: str | None = None,
    use_cache: bool = False,
) -> tuple[list[str], list[str], list[dict[str, Any]], str]:
    """Compute live active (unexpired) roles, permissions, data scopes, and pver for (tenant_id, user_id)."""
    cache_app = (app_code or "*").lower()
    if use_cache:
        cached = get_authz_snapshot(tenant_id, user_id, cache_app)
        if cached is not None:
            return cached["roles"], cached["permissions"], cached["role_scopes"], cached["pver"]

    now = datetime.now(timezone.utc)
    binding_rows = (
        await session.execute(
            select(IAMUserRole, IAMRole, IAMOrgUnit.org_path)
            .join(IAMRole, IAMRole.id == IAMUserRole.role_id)
            .outerjoin(IAMOrgUnit, IAMOrgUnit.id == IAMUserRole.org_unit_id)
            .where(
                IAMUserRole.tenant_id == tenant_id,
                IAMUserRole.user_id == user_id,
                IAMRole.status == "ACTIVE",
            )
        )
    ).all()

    active_role_ids: list[UUID] = []
    roles_set: set[str] = set()
    active_bindings: list[tuple[IAMUserRole, IAMRole, str | None]] = []
    for ur, role, org_path in binding_rows:
        if ur.expires_at is not None:
            exp = ur.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= now:
                continue
        active_role_ids.append(role.id)
        roles_set.add(role.code)
        active_bindings.append((ur, role, org_path))

    perms_set: set[str] = set()
    role_perms_map: dict[UUID, set[str]] = {}
    if active_role_ids:
        perm_stmt = (
            select(IAMRolePermission.role_id, IAMPermission.code, IAMApplication.app_code)
            .join(IAMRolePermission, IAMRolePermission.permission_id == IAMPermission.id)
            .join(IAMApplication, IAMApplication.id == IAMPermission.app_id)
            .join(
                IAMTenantApplication,
                (IAMTenantApplication.app_id == IAMApplication.id)
                & (IAMTenantApplication.tenant_id == tenant_id)
                & (IAMTenantApplication.status == "ACTIVE"),
            )
            .where(
                IAMRolePermission.tenant_id == tenant_id,
                IAMRolePermission.role_id.in_(active_role_ids),
                IAMPermission.status == "ACTIVE",
                IAMApplication.status == "ACTIVE",
            )
        )
        if app_code:
            perm_stmt = perm_stmt.where(IAMApplication.app_code == app_code.lower())
        for rid, pcode, _ in (await session.execute(perm_stmt)).all():
            perms_set.add(pcode)
            role_perms_map.setdefault(rid, set()).add(pcode)

    role_scopes: list[dict[str, Any]] = []
    for ur, role, org_path in active_bindings:
        role_scopes.append(
            {
                "role_code": role.code,
                "data_scope": ur.data_scope,
                "org_unit_id": str(ur.org_unit_id) if ur.org_unit_id else None,
                "org_path": org_path,
                "expires_at": ur.expires_at.isoformat() if ur.expires_at else None,
                "permissions": sorted(role_perms_map.get(role.id, ())),
            }
        )

    roles_list = sorted(roles_set)
    perms_list = sorted(perms_set)
    pver = compute_permissions_version(perms_list)

    if use_cache:
        set_authz_snapshot(
            tenant_id,
            user_id,
            cache_app,
            {"roles": roles_list, "permissions": perms_list, "role_scopes": role_scopes, "pver": pver},
        )
    return roles_list, perms_list, role_scopes, pver


def evaluate_data_scope(
    *,
    role_scopes: list[dict[str, Any]],
    user_id: UUID,
    user_primary_org_path: str | None,
    target_org_path: str | None,
    target_owner_user_id: UUID | None,
) -> bool:
    """Evaluate org-tree data scope across a user's active role bindings (union of scopes)."""
    if target_org_path is None and target_owner_user_id is None:
        return True
    for rs in role_scopes:
        scope = rs.get("data_scope", "ALL_TENANT")
        if scope == "ALL_TENANT":
            return True
        anchor_path = rs.get("org_path") or user_primary_org_path
        if scope == "ORG_AND_CHILDREN" and anchor_path and target_org_path:
            if target_org_path.startswith(anchor_path):
                return True
        elif scope == "ORG_ONLY" and anchor_path and target_org_path:
            if target_org_path == anchor_path:
                return True
        elif scope == "SELF_ONLY" and target_owner_user_id is not None:
            if target_owner_user_id == user_id:
                return True
    return False


async def resolve_effective_authz_for_service(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    app_code: str,
    hq_tenant_id: UUID | None = None,
) -> EffectiveAuthzResponse:
    """Internal service AuthZ endpoint resolver (supports direct subsidiary membership or HQ supervisory view)."""
    from app.core.rls import apply_async_rls_context

    tenant = await session.scalar(
        select(IAMTenant).where(IAMTenant.id == tenant_id, IAMTenant.status == "ACTIVE")
    )
    if not tenant:
        raise NotFoundError("Tenant not found or inactive")
    user = await session.scalar(
        select(IAMUser).where(IAMUser.id == user_id, IAMUser.status == "ACTIVE")
    )
    if not user:
        raise NotFoundError("User not found or inactive")

    await apply_async_rls_context(session, tenant.id, allow_switch=True)
    membership = await session.scalar(
        select(IAMTenantMembership).where(
            IAMTenantMembership.tenant_id == tenant.id,
            IAMTenantMembership.user_id == user.id,
            IAMTenantMembership.status == "ACTIVE",
        )
    )

    primary_org_row = (
        await session.execute(
            select(IAMOrgUnit.id, IAMOrgUnit.org_path)
            .join(IAMUserOrgUnit, IAMUserOrgUnit.org_unit_id == IAMOrgUnit.id)
            .where(
                IAMUserOrgUnit.tenant_id == tenant.id,
                IAMUserOrgUnit.user_id == user.id,
                IAMUserOrgUnit.is_primary.is_(True),
            )
        )
    ).first()
    primary_org_id = primary_org_row[0] if primary_org_row else None
    primary_org_path = primary_org_row[1] if primary_org_row else None

    if membership:
        roles, perms, role_scopes, pver = await load_live_user_authz(
            session, tenant_id=tenant.id, user_id=user.id, app_code=app_code, use_cache=True
        )
        return EffectiveAuthzResponse(
            tenant_id=tenant.id,
            user_id=user.id,
            app_code=app_code.lower(),
            email=user.email,
            display_name=user.display_name,
            token_version=user.token_version,
            authz_version=membership.authz_version,
            primary_org_id=primary_org_id,
            primary_org_path=primary_org_path,
            roles=roles,
            permissions=perms,
            pver=pver,
            role_scopes=role_scopes,
        )

    # Fallback: Group HQ supervisory read-only session into child subsidiary
    if hq_tenant_id and tenant.parent_tenant_id == hq_tenant_id:
        await apply_async_rls_context(session, hq_tenant_id, allow_switch=True)
        hq_mem = await session.scalar(
            select(IAMTenantMembership).where(
                IAMTenantMembership.tenant_id == hq_tenant_id,
                IAMTenantMembership.user_id == user.id,
                IAMTenantMembership.status == "ACTIVE",
            )
        )
        if hq_mem:
            _, hq_perms, _, _ = await load_live_user_authz(
                session, tenant_id=hq_tenant_id, user_id=user.id, app_code=None, use_cache=False
            )
            if "iam:group:switch_subsidiary" in hq_perms:
                prefix = "iam:" if app_code.lower() == "eaop_iam" else f"{app_code.lower()}:"
                sup_perms = sorted(p for p in GROUP_HQ_SUPERVISORY_PERMISSIONS if p.startswith(prefix))
                return EffectiveAuthzResponse(
                    tenant_id=tenant.id,
                    user_id=user.id,
                    app_code=app_code.lower(),
                    email=user.email,
                    display_name=user.display_name,
                    token_version=user.token_version,
                    authz_version=hq_mem.authz_version,
                    primary_org_id=None,
                    primary_org_path=None,
                    roles=["GROUP_HQ_SUPERVISORY_VIEW"],
                    permissions=sup_perms,
                    pver=compute_permissions_version(sup_perms),
                    role_scopes=[
                        {
                            "role_code": "GROUP_HQ_SUPERVISORY_VIEW",
                            "data_scope": "ALL_TENANT",
                            "permissions": sup_perms,
                        }
                    ],
                )

    raise ForbiddenError("User does not have active authorization in target tenant")


async def check_internal_authz(
    session: AsyncSession, *, payload: InternalAuthzCheckRequest
) -> InternalAuthzCheckResponse:
    try:
        eff = await resolve_effective_authz_for_service(
            session,
            tenant_id=payload.tenant_id,
            user_id=payload.user_id,
            app_code=payload.app_code,
        )
    except Exception as exc:
        return InternalAuthzCheckResponse(allowed=False, reason=str(exc))

    if payload.permission not in eff.permissions:
        return InternalAuthzCheckResponse(
            allowed=False,
            reason=f"Missing required permission: {payload.permission}",
            roles=eff.roles,
        )

    # IAM-03: Restrict org-tree data-scope evaluation strictly to role bindings that ACTUALLY grant
    # `payload.permission`. Prevents an ALL_TENANT read-only role from broadening an ORG_ONLY approval role.
    matching_role_scopes = [
        rs for rs in eff.role_scopes if payload.permission in (rs.get("permissions") or ())
    ]
    if not matching_role_scopes:
        return InternalAuthzCheckResponse(
            allowed=False,
            reason=f"No active role binding grants required permission: {payload.permission}",
            roles=eff.roles,
        )

    scope_ok = evaluate_data_scope(
        role_scopes=matching_role_scopes,
        user_id=payload.user_id,
        user_primary_org_path=eff.primary_org_path,
        target_org_path=payload.target_org_path,
        target_owner_user_id=payload.target_owner_user_id,
    )
    if not scope_ok:
        return InternalAuthzCheckResponse(
            allowed=False,
            reason="Target resource falls outside user's authorized organization data scope",
            roles=eff.roles,
            data_scopes=[rs.get("data_scope", "") for rs in matching_role_scopes],
        )

    return InternalAuthzCheckResponse(
        allowed=True,
        reason="allowed",
        roles=eff.roles,
        data_scopes=[rs.get("data_scope", "") for rs in matching_role_scopes],
    )
