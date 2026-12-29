"""Group HQ <-> Subsidiary personnel change request & atomic permission transition workflow."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, SodViolationError, ValidationError
from app.core.redis_store import (
    invalidate_tenant_authz_cache,
    publish_user_token_version,
    revoke_session_id,
)
from app.core.rls import IdentityContext, apply_async_rls_context
from app.domains.audit_service import record_audit_log
from app.domains.rbac_service import enforce_static_sod
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit
from app.models.personnel_change import IAMPersonnelChangeRequest
from app.models.platform import IAMPermission, IAMTenant, IAMUser
from app.models.rbac import IAMRole, IAMRolePermission, IAMUserRole
from app.models.session import IAMRefreshSession
from app.schemas.iam import (
    CreatePersonnelChangeRequest,
    PersonnelChangeSummary,
    ReviewPersonnelChangeRequest,
)


_FORBIDDEN_PCR_ADMIN_ROLES = frozenset(
    {"PLATFORM_SUPER_ADMIN", "GROUP_ADMIN", "TENANT_ADMIN"}
)
_FORBIDDEN_PCR_CONTROL_PLANE_PERMS = frozenset(
    {
        "iam:platform:manage_tenants",
        "iam:platform:manage_apps",
        "iam:tenant:manage",
        "iam:role:manage",
        "iam:sod:manage",
        "iam:user:manage",
        "iam:user:reset_password",
        "iam:user:revoke_session",
        "iam:personnel_change:approve",
    }
)


async def _load_roles_and_perms_in_tenant(
    session: AsyncSession, *, tenant_id: UUID, role_codes: list[str]
) -> tuple[list[IAMRole], set[str]]:
    await apply_async_rls_context(session, tenant_id, allow_switch=True)
    cleaned = sorted(set(c.strip().upper() for c in role_codes if c.strip()))
    if not cleaned:
        raise ValidationError("At least one target role code is required")

    # IAM-02: Strictly forbid granting administrative roles via personnel change requests
    forbidden_admin = sorted(set(cleaned) & _FORBIDDEN_PCR_ADMIN_ROLES)
    if forbidden_admin:
        raise ForbiddenError(
            f"Administrative role(s) cannot be granted via personnel change workflow: {', '.join(forbidden_admin)}"
        )

    roles = (
        await session.execute(
            select(IAMRole).where(
                IAMRole.tenant_id == tenant_id,
                IAMRole.code.in_(cleaned),
                IAMRole.status == "ACTIVE",
            )
        )
    ).scalars().all()
    found_map = {r.code: r for r in roles}
    missing = [c for c in cleaned if c not in found_map]
    if missing:
        raise ValidationError(f"Invalid or inactive role codes in target tenant: {', '.join(missing)}")

    for r in roles:
        if not r.is_human_assignable or r.role_scope == "PLATFORM":
            raise ForbiddenError(f"Role '{r.code}' cannot be assigned via personnel change workflow")

    perm_rows = (
        await session.execute(
            select(IAMPermission.code)
            .join(IAMRolePermission, IAMRolePermission.permission_id == IAMPermission.id)
            .where(
                IAMRolePermission.tenant_id == tenant_id,
                IAMRolePermission.role_id.in_([r.id for r in roles]),
                IAMPermission.status == "ACTIVE",
            )
        )
    ).scalars().all()
    perm_set = set(perm_rows)

    # IAM-02: Also block custom roles smuggling IAM control-plane administrative permissions via HR workflow
    forbidden_perms = sorted(perm_set & _FORBIDDEN_PCR_CONTROL_PLANE_PERMS)
    if forbidden_perms:
        raise ForbiddenError(
            f"Personnel change workflow cannot grant IAM administrative permissions: {', '.join(forbidden_perms)}"
        )

    await enforce_static_sod(
        session,
        tenant_id=tenant_id,
        candidate_role_codes=set(cleaned),
        candidate_perm_codes=perm_set,
    )
    return roles, perm_set


async def _build_pcr_summary(session: AsyncSession, req: IAMPersonnelChangeRequest) -> PersonnelChangeSummary:
    tenants = {
        t.id: t
        for t in (
            await session.execute(
                select(IAMTenant).where(IAMTenant.id.in_([req.source_tenant_id, req.target_tenant_id]))
            )
        ).scalars().all()
    }
    user_ids = [uid for uid in (req.target_user_id, req.requested_by, req.reviewed_by) if uid is not None]
    users_map = {
        u.id: u
        for u in (await session.execute(select(IAMUser).where(IAMUser.id.in_(user_ids)))).scalars().all()
    }
    user = users_map.get(req.target_user_id)
    requester = users_map.get(req.requested_by)
    reviewer = users_map.get(req.reviewed_by) if req.reviewed_by else None
    return PersonnelChangeSummary(
        id=req.id,
        hq_tenant_id=req.hq_tenant_id,
        source_tenant_id=req.source_tenant_id,
        source_tenant_code=tenants[req.source_tenant_id].tenant_code if req.source_tenant_id in tenants else "",
        target_tenant_id=req.target_tenant_id,
        target_tenant_code=tenants[req.target_tenant_id].tenant_code if req.target_tenant_id in tenants else "",
        target_user_id=req.target_user_id,
        target_user_email=user.email if user else "",
        target_user_name=user.display_name if user else "",
        change_type=req.change_type,
        status=req.status,
        revoke_source_membership=req.revoke_source_membership,
        target_org_unit_id=req.target_org_unit_id,
        target_role_codes=list(req.target_role_codes or []),
        reason=req.reason,
        requested_by=req.requested_by,
        requester_name=requester.display_name if requester else "",
        requested_from_tenant_id=req.requested_from_tenant_id,
        reviewed_by=req.reviewed_by,
        reviewer_name=reviewer.display_name if reviewer else None,
        review_comment=req.review_comment,
        reviewed_at=req.reviewed_at,
        executed_at=req.executed_at,
        execution_summary=req.execution_summary,
        created_at=req.created_at,
    )


async def submit_personnel_change_request(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    payload: CreatePersonnelChangeRequest,
) -> PersonnelChangeSummary:
    """Submit a Group HQ <-> Subsidiary personnel transfer/promotion/demotion request.

    Rules enforced strictly on backend:
    - SUBSIDIARY liaison can ONLY initiate requests for active members of their OWN subsidiary.
    - SUBSIDIARY liaison can NEVER initiate a demotion/parachuting of a GROUP_HQ employee or inspect other subsidiaries.
    - DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY and TRANSFER_BETWEEN_SUBSIDIARIES ALWAYS force revoke_source_membership=True.
    """
    current_tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == ctx.tenant_id))
    if not current_tenant or current_tenant.status != "ACTIVE":
        raise NotFoundError("Current tenant not found or inactive")

    target_user = await session.scalar(
        select(IAMUser).where(IAMUser.id == payload.target_user_id, IAMUser.status == "ACTIVE")
    )
    if not target_user:
        raise NotFoundError("Target user not found or inactive")

    change_type = payload.change_type
    revoke_source = bool(payload.revoke_source_membership)

    if change_type == "PROMOTE_TO_HQ":
        if current_tenant.tenant_type != "SUBSIDIARY" or not current_tenant.parent_tenant_id:
            raise ValidationError("PROMOTE_TO_HQ must be submitted from a SUBSIDIARY belonging to a GROUP_HQ")
        hq_tenant = await session.scalar(
            select(IAMTenant).where(
                IAMTenant.id == current_tenant.parent_tenant_id,
                IAMTenant.tenant_type == "GROUP_HQ",
                IAMTenant.status == "ACTIVE",
            )
        )
        if not hq_tenant:
            raise NotFoundError("Supervising GROUP_HQ tenant not found or inactive")
        source_tenant = current_tenant
        target_tenant = hq_tenant

    elif change_type == "DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY":
        if current_tenant.tenant_type != "GROUP_HQ":
            raise ForbiddenError("Only GROUP_HQ can initiate DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY requests")
        if not payload.target_tenant_code:
            raise ValidationError("target_tenant_code is required for DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY")
        sub_tenant = await session.scalar(
            select(IAMTenant).where(
                IAMTenant.tenant_code == payload.target_tenant_code.strip(),
                IAMTenant.tenant_type == "SUBSIDIARY",
                IAMTenant.parent_tenant_id == current_tenant.id,
                IAMTenant.status == "ACTIVE",
            )
        )
        if not sub_tenant:
            raise NotFoundError("Target child SUBSIDIARY not found under current GROUP_HQ")
        hq_tenant = current_tenant
        source_tenant = current_tenant
        target_tenant = sub_tenant
        # Mandatory security invariant: demoting/parachuting from HQ MUST strip all HQ permissions
        revoke_source = True

    elif change_type == "TRANSFER_BETWEEN_SUBSIDIARIES":
        if current_tenant.tenant_type != "SUBSIDIARY" or not current_tenant.parent_tenant_id:
            raise ValidationError("TRANSFER_BETWEEN_SUBSIDIARIES must originate from a child SUBSIDIARY")
        if not payload.target_tenant_code:
            raise ValidationError("target_tenant_code is required for TRANSFER_BETWEEN_SUBSIDIARIES")
        hq_tenant = await session.scalar(
            select(IAMTenant).where(
                IAMTenant.id == current_tenant.parent_tenant_id,
                IAMTenant.tenant_type == "GROUP_HQ",
                IAMTenant.status == "ACTIVE",
            )
        )
        if not hq_tenant:
            raise NotFoundError("Supervising GROUP_HQ tenant not found")
        dest_sub = await session.scalar(
            select(IAMTenant).where(
                IAMTenant.tenant_code == payload.target_tenant_code.strip(),
                IAMTenant.tenant_type == "SUBSIDIARY",
                IAMTenant.parent_tenant_id == hq_tenant.id,
                IAMTenant.status == "ACTIVE",
            )
        )
        if not dest_sub or dest_sub.id == current_tenant.id:
            raise ValidationError("Target tenant must be a distinct active sibling SUBSIDIARY under the same GROUP_HQ")
        source_tenant = current_tenant
        target_tenant = dest_sub
        revoke_source = True

    elif change_type == "ROLE_CHANGE_REQUEST":
        if current_tenant.tenant_type != "SUBSIDIARY" or not current_tenant.parent_tenant_id:
            raise ValidationError("ROLE_CHANGE_REQUEST must be submitted from a SUBSIDIARY under a GROUP_HQ")
        hq_tenant = await session.scalar(
            select(IAMTenant).where(
                IAMTenant.id == current_tenant.parent_tenant_id,
                IAMTenant.tenant_type == "GROUP_HQ",
                IAMTenant.status == "ACTIVE",
            )
        )
        if not hq_tenant:
            raise NotFoundError("Supervising GROUP_HQ tenant not found")
        source_tenant = current_tenant
        target_tenant = current_tenant
        revoke_source = False
    else:
        raise ValidationError(f"Unsupported change_type: {change_type}")

    # Verify target_user is an ACTIVE member of source_tenant (under source_tenant RLS)
    await apply_async_rls_context(session, source_tenant.id, allow_switch=True)
    source_mem = await session.scalar(
        select(IAMTenantMembership).where(
            IAMTenantMembership.tenant_id == source_tenant.id,
            IAMTenantMembership.user_id == target_user.id,
            IAMTenantMembership.status == "ACTIVE",
        )
    )
    if not source_mem:
        raise NotFoundError("Target user is not an active member of the source tenant")

    # Pre-validate target roles & SoD in target_tenant (and optional target_org_unit_id)
    cleaned_roles = sorted(set(c.strip().upper() for c in payload.target_role_codes if c.strip()))
    await _load_roles_and_perms_in_tenant(session, tenant_id=target_tenant.id, role_codes=cleaned_roles)
    if payload.target_org_unit_id is not None:
        org = await session.scalar(
            select(IAMOrgUnit).where(
                IAMOrgUnit.tenant_id == target_tenant.id,
                IAMOrgUnit.id == payload.target_org_unit_id,
                IAMOrgUnit.status == "ACTIVE",
            )
        )
        if not org:
            raise ValidationError("target_org_unit_id does not belong to target tenant or is archived")

    # Switch RLS back to requester's tenant so WITH CHECK policy on iam_personnel_change_requests succeeds
    await apply_async_rls_context(session, ctx.tenant_id, allow_switch=True)

    # Prevent duplicate pending requests for the same user
    existing_pending = await session.scalar(
        select(IAMPersonnelChangeRequest).where(
            IAMPersonnelChangeRequest.target_user_id == target_user.id,
            IAMPersonnelChangeRequest.status == "PENDING",
        )
    )
    if existing_pending:
        raise ConflictError("Target user already has a pending personnel change request")

    req = IAMPersonnelChangeRequest(
        hq_tenant_id=hq_tenant.id,
        source_tenant_id=source_tenant.id,
        target_tenant_id=target_tenant.id,
        target_user_id=target_user.id,
        change_type=change_type,
        status="PENDING",
        revoke_source_membership=revoke_source,
        target_org_unit_id=payload.target_org_unit_id,
        target_role_codes=cleaned_roles,
        reason=payload.reason.strip(),
        requested_by=ctx.user_id,
        requested_from_tenant_id=ctx.tenant_id,
    )
    session.add(req)
    await session.flush()

    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="PERSONNEL_CHANGE_SUBMITTED",
        resource_type="personnel_change_request",
        resource_id=req.id,
        after_state={
            "change_type": req.change_type,
            "target_user_id": str(req.target_user_id),
            "source_tenant_id": str(req.source_tenant_id),
            "target_tenant_id": str(req.target_tenant_id),
            "target_role_codes": req.target_role_codes,
            "revoke_source_membership": req.revoke_source_membership,
        },
    )
    await session.commit()
    return await _build_pcr_summary(session, req)


async def list_personnel_change_requests(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    status: str | None = None,
) -> list[PersonnelChangeSummary]:
    """List personnel change requests strictly within caller's visibility tier.

    - GROUP_HQ: all requests where hq_tenant_id == ctx.tenant_id.
    - SUBSIDIARY: ONLY requests where source_tenant_id == ctx.tenant_id OR target_tenant_id == ctx.tenant_id.
    """
    stmt = select(IAMPersonnelChangeRequest)
    if ctx.tenant_type == "GROUP_HQ":
        stmt = stmt.where(IAMPersonnelChangeRequest.hq_tenant_id == ctx.tenant_id)
    else:
        stmt = stmt.where(
            or_(
                IAMPersonnelChangeRequest.source_tenant_id == ctx.tenant_id,
                IAMPersonnelChangeRequest.target_tenant_id == ctx.tenant_id,
            )
        )
    if status:
        stmt = stmt.where(IAMPersonnelChangeRequest.status == status)

    rows = (await session.execute(stmt.order_by(IAMPersonnelChangeRequest.created_at.desc()))).scalars().all()
    return [await _build_pcr_summary(session, r) for r in rows]


async def review_personnel_change_request(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    request_id: UUID,
    payload: ReviewPersonnelChangeRequest,
) -> PersonnelChangeSummary:
    """Group HQ approves or rejects a personnel change request and atomically executes permission handover."""
    if ctx.tenant_type != "GROUP_HQ":
        raise ForbiddenError("Only supervising GROUP_HQ can approve or reject personnel change requests")

    # IAM-04: Acquire PG row lock (FOR UPDATE) + atomic conditional UPDATE on status='PENDING'
    # to eliminate concurrent double-approval race conditions.
    is_pg = (session.get_bind().dialect.name == "postgresql") if session.get_bind() is not None else False
    req_stmt = (
        select(IAMPersonnelChangeRequest)
        .where(
            IAMPersonnelChangeRequest.id == request_id,
            IAMPersonnelChangeRequest.hq_tenant_id == ctx.tenant_id,
        )
        .execution_options(populate_existing=True)
    )
    if is_pg:
        req_stmt = req_stmt.with_for_update()
    req = await session.scalar(req_stmt)
    if not req:
        raise NotFoundError("Personnel change request not found in current GROUP_HQ scope")
    if req.status != "PENDING":
        raise ConflictError(f"Request is already finalized with status '{req.status}'")
    if req.requested_by == ctx.user_id:
        raise SodViolationError("Proposer cannot approve or reject their own personnel change request")
    if req.target_user_id == ctx.user_id:
        raise SodViolationError("Subject cannot approve or reject a personnel change request targeting themselves")

    now = datetime.now(timezone.utc)
    if payload.decision == "REJECT":
        comment_clean = (payload.comment or "").strip() or None
        upd_rej = await session.execute(
            update(IAMPersonnelChangeRequest)
            .where(
                IAMPersonnelChangeRequest.id == req.id,
                IAMPersonnelChangeRequest.hq_tenant_id == ctx.tenant_id,
                IAMPersonnelChangeRequest.status == "PENDING",
            )
            .values(
                status="REJECTED",
                reviewed_by=ctx.user_id,
                review_comment=comment_clean,
                reviewed_at=now,
            )
        )
        if (upd_rej.rowcount or 0) != 1:
            await session.rollback()
            raise ConflictError("Request was already finalized by a concurrent review")
        req.status = "REJECTED"
        req.reviewed_by = ctx.user_id
        req.review_comment = comment_clean
        req.reviewed_at = now
        await record_audit_log(
            session,
            tenant_id=ctx.tenant_id,
            action="PERSONNEL_CHANGE_REJECTED",
            resource_type="personnel_change_request",
            resource_id=req.id,
            after_state={"comment": req.review_comment},
        )
        await session.commit()
        return await _build_pcr_summary(session, req)

    # --- APPROVE: Single-transaction atomic cross-tenant permission handover ---
    target_user_stmt = (
        select(IAMUser)
        .where(IAMUser.id == req.target_user_id)
        .execution_options(populate_existing=True)
    )
    if is_pg:
        target_user_stmt = target_user_stmt.with_for_update()
    target_user = await session.scalar(target_user_stmt)
    if not target_user:
        raise NotFoundError("Target user not found")
    if target_user.status != "ACTIVE":
        raise ConflictError(f"Target user is no longer active (status={target_user.status}); stale request rejected")

    # IAM01: Acquire row lock and re-read source & target membership states before any mutation.
    # Reject stale requests (409) instead of resurrecting SUSPENDED/REMOVED members to ACTIVE.
    await apply_async_rls_context(session, req.source_tenant_id, allow_switch=True)
    src_mem_stmt = (
        select(IAMTenantMembership)
        .where(
            IAMTenantMembership.tenant_id == req.source_tenant_id,
            IAMTenantMembership.user_id == target_user.id,
        )
        .execution_options(populate_existing=True)
    )
    if is_pg:
        src_mem_stmt = src_mem_stmt.with_for_update()
    locked_src_mem = await session.scalar(src_mem_stmt)
    if not locked_src_mem or locked_src_mem.status in ("SUSPENDED", "REMOVED") or locked_src_mem.status != "ACTIVE":
        raise ConflictError(
            "Source tenant membership is suspended or removed; cannot approve stale personnel change request"
        )

    locked_tgt_mem: IAMTenantMembership | None = locked_src_mem
    if req.target_tenant_id != req.source_tenant_id:
        await apply_async_rls_context(session, req.target_tenant_id, allow_switch=True)
        tgt_mem_stmt = (
            select(IAMTenantMembership)
            .where(
                IAMTenantMembership.tenant_id == req.target_tenant_id,
                IAMTenantMembership.user_id == target_user.id,
            )
            .execution_options(populate_existing=True)
        )
        if is_pg:
            tgt_mem_stmt = tgt_mem_stmt.with_for_update()
        locked_tgt_mem = await session.scalar(tgt_mem_stmt)
        if locked_tgt_mem is not None and locked_tgt_mem.status in ("SUSPENDED", "REMOVED"):
            raise ConflictError(
                f"Target tenant membership is already {locked_tgt_mem.status}; "
                "cannot resurrect via personnel change request"
            )

    final_role_codes = sorted(
        set(
            c.strip().upper()
            for c in (payload.override_target_role_codes or req.target_role_codes)
            if c.strip()
        )
    )
    final_org_id = payload.override_target_org_unit_id or req.target_org_unit_id
    target_roles, target_perm_set = await _load_roles_and_perms_in_tenant(
        session, tenant_id=req.target_tenant_id, role_codes=final_role_codes
    )

    # IAM-02: Approver privilege ceiling on role override — non-admin HR approver cannot use
    # `override_target_role_codes` to inject permissions exceeding their own authority in GROUP_HQ
    if (
        payload.override_target_role_codes is not None
        and req.target_tenant_id == ctx.tenant_id
        and not ctx.is_platform_admin
        and "GROUP_ADMIN" not in ctx.roles
    ):
        excess_override = sorted(target_perm_set - ctx.permissions)
        if excess_override:
            raise ForbiddenError(
                f"Approver lacks authority to override target roles with permissions: {', '.join(excess_override)}"
            )

    # 1. Strip source tenant membership, roles, orgs & revoke active source sessions when required
    revoked_source_sessions = 0
    revoked_source_roles: list[str] = []
    if req.revoke_source_membership and req.source_tenant_id != req.target_tenant_id:
        await apply_async_rls_context(session, req.source_tenant_id, allow_switch=True)
        src_roles = (
            await session.execute(
                select(IAMRole.code)
                .join(IAMUserRole, IAMUserRole.role_id == IAMRole.id)
                .where(
                    IAMUserRole.tenant_id == req.source_tenant_id,
                    IAMUserRole.user_id == target_user.id,
                )
            )
        ).scalars().all()
        revoked_source_roles = sorted(set(src_roles))

        await session.execute(
            delete(IAMUserRole).where(
                IAMUserRole.tenant_id == req.source_tenant_id,
                IAMUserRole.user_id == target_user.id,
            )
        )
        await session.execute(
            delete(IAMUserOrgUnit).where(
                IAMUserOrgUnit.tenant_id == req.source_tenant_id,
                IAMUserOrgUnit.user_id == target_user.id,
            )
        )
        src_mem = await session.scalar(
            select(IAMTenantMembership).where(
                IAMTenantMembership.tenant_id == req.source_tenant_id,
                IAMTenantMembership.user_id == target_user.id,
            )
        )
        if src_mem:
            src_mem.status = "REMOVED"
            src_mem.authz_version += 1

        # Revoke all active refresh sessions in source tenant
        src_sessions = (
            await session.execute(
                select(IAMRefreshSession).where(
                    IAMRefreshSession.tenant_id == req.source_tenant_id,
                    IAMRefreshSession.user_id == target_user.id,
                    IAMRefreshSession.status == "ACTIVE",
                )
            )
        ).scalars().all()
        for sess in src_sessions:
            sess.status = "REVOKED"
            sess.revoked_at = now
            sess.revoke_reason = f"PERSONNEL_CHANGE:{req.change_type}"
            revoke_session_id(sess.id)
            revoked_source_sessions += 1

        await record_audit_log(
            session,
            tenant_id=req.source_tenant_id,
            action="PERSONNEL_CHANGE_SOURCE_REVOKED",
            resource_type="user",
            resource_id=target_user.id,
            before_state={"roles": revoked_source_roles, "membership_status": "ACTIVE"},
            after_state={
                "roles": [],
                "membership_status": "REMOVED",
                "revoked_sessions": revoked_source_sessions,
                "request_id": str(req.id),
                "change_type": req.change_type,
            },
        )

    # 2. Grant target tenant membership, org placement & target roles
    await apply_async_rls_context(session, req.target_tenant_id, allow_switch=True)
    tgt_mem = locked_tgt_mem
    if not tgt_mem:
        tgt_mem = IAMTenantMembership(
            tenant_id=req.target_tenant_id,
            user_id=target_user.id,
            status="ACTIVE",
            authz_version=1,
        )
        session.add(tgt_mem)
    else:
        tgt_mem.status = "ACTIVE"
        tgt_mem.authz_version += 1

    # Replace roles in target tenant cleanly
    await session.execute(
        delete(IAMUserRole).where(
            IAMUserRole.tenant_id == req.target_tenant_id,
            IAMUserRole.user_id == target_user.id,
        )
    )
    for role in target_roles:
        session.add(
            IAMUserRole(
                tenant_id=req.target_tenant_id,
                user_id=target_user.id,
                role_id=role.id,
                org_unit_id=None,
                org_scope_key="*",
                data_scope="ALL_TENANT",
                granted_by=ctx.user_id,
                grant_source="PERSONNEL_CHANGE",
            )
        )

    # IAM02: For same-tenant ROLE_CHANGE_REQUEST without explicit target_org_unit_id,
    # skip org reconstruction so primary org, concurrent orgs, and position titles remain intact.
    preserve_existing_orgs = (
        req.change_type == "ROLE_CHANGE_REQUEST"
        and req.source_tenant_id == req.target_tenant_id
        and final_org_id is None
    )
    assigned_org_id = final_org_id
    if not preserve_existing_orgs:
        if assigned_org_id is None:
            root_org = await session.scalar(
                select(IAMOrgUnit)
                .where(IAMOrgUnit.tenant_id == req.target_tenant_id, IAMOrgUnit.status == "ACTIVE")
                .order_by(IAMOrgUnit.depth.asc(), IAMOrgUnit.sort_order.asc())
            )
            if root_org:
                assigned_org_id = root_org.id
        else:
            check_org = await session.scalar(
                select(IAMOrgUnit).where(
                    IAMOrgUnit.tenant_id == req.target_tenant_id,
                    IAMOrgUnit.id == assigned_org_id,
                    IAMOrgUnit.status == "ACTIVE",
                )
            )
            if not check_org:
                raise ValidationError("Override target_org_unit_id does not exist in target tenant")

        if assigned_org_id is not None:
            await session.execute(
                delete(IAMUserOrgUnit).where(
                    IAMUserOrgUnit.tenant_id == req.target_tenant_id,
                    IAMUserOrgUnit.user_id == target_user.id,
                )
            )
            session.add(
                IAMUserOrgUnit(
                    tenant_id=req.target_tenant_id,
                    user_id=target_user.id,
                    org_unit_id=assigned_org_id,
                    is_primary=True,
                    position_title=None,
                )
            )

    # Update home_tenant_id when relocating
    if req.change_type != "ROLE_CHANGE_REQUEST" and req.revoke_source_membership:
        target_user.home_tenant_id = req.target_tenant_id

    # Mandatory security invariant: bump global token_version so ALL pre-change JWTs expire IMMEDIATELY
    target_user.token_version += 1
    new_token_version = target_user.token_version

    await record_audit_log(
        session,
        tenant_id=req.target_tenant_id,
        action="PERSONNEL_CHANGE_TARGET_GRANTED",
        resource_type="user",
        resource_id=target_user.id,
        after_state={
            "roles": final_role_codes,
            "org_unit_id": str(assigned_org_id) if assigned_org_id else None,
            "token_version": new_token_version,
            "request_id": str(req.id),
            "change_type": req.change_type,
        },
    )

    # 3. Finalize request row atomically under HQ RLS (`WHERE status = 'PENDING'` guards against race)
    await apply_async_rls_context(session, ctx.tenant_id, allow_switch=True)
    comment_clean = (payload.comment or "").strip() or None
    exec_summary = {
        "revoked_source_membership": req.revoke_source_membership,
        "revoked_source_roles": revoked_source_roles,
        "revoked_source_sessions": revoked_source_sessions,
        "granted_target_roles": final_role_codes,
        "assigned_target_org_id": str(assigned_org_id) if assigned_org_id else None,
        "new_token_version": new_token_version,
    }
    upd_app = await session.execute(
        update(IAMPersonnelChangeRequest)
        .where(
            IAMPersonnelChangeRequest.id == req.id,
            IAMPersonnelChangeRequest.hq_tenant_id == ctx.tenant_id,
            IAMPersonnelChangeRequest.status == "PENDING",
        )
        .values(
            status="APPROVED",
            target_role_codes=final_role_codes,
            target_org_unit_id=assigned_org_id,
            reviewed_by=ctx.user_id,
            review_comment=comment_clean,
            reviewed_at=now,
            executed_at=now,
            execution_summary=exec_summary,
        )
    )
    if (upd_app.rowcount or 0) != 1:
        await session.rollback()
        raise ConflictError("Personnel change request was already finalized by a concurrent review")

    req.status = "APPROVED"
    req.target_role_codes = final_role_codes
    req.target_org_unit_id = assigned_org_id
    req.reviewed_by = ctx.user_id
    req.review_comment = comment_clean
    req.reviewed_at = now
    req.executed_at = now
    req.execution_summary = exec_summary
    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="PERSONNEL_CHANGE_APPROVED",
        resource_type="personnel_change_request",
        resource_id=req.id,
        after_state=req.execution_summary,
    )
    await session.commit()

    # Publish real-time Redis invalidations AFTER durable commit
    publish_user_token_version(target_user.id, new_token_version)
    invalidate_tenant_authz_cache(req.source_tenant_id, target_user.id)
    invalidate_tenant_authz_cache(req.target_tenant_id, target_user.id)

    return await _build_pcr_summary(session, req)
