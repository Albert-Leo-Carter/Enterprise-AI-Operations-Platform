"""Unified authentication, Refresh Token family rotation, tiered HQ->Subsidiary switching, and user management."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import (
    compute_permissions_version,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    parse_refresh_token_tenant_id,
    validate_password_strength,
    verify_dummy_password,
    verify_password,
)
from app.core.exceptions import (
    AccountLockedError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
)
from app.core.redis_store import (
    invalidate_tenant_authz_cache,
    login_rate_limiter,
    publish_user_token_version,
    revoke_jti,
    revoke_session_id,
)
from app.core.rls import IdentityContext, apply_async_rls_context
from app.core.uuid_utils import generate_uuid7
from app.domains.audit_service import normalize_client_ip, record_audit_log, record_login_log
from app.domains.catalog import GROUP_HQ_SUPERVISORY_PERMISSIONS
from app.domains.rbac_service import enforce_static_sod, load_live_user_authz
from app.domains.signing_service import issue_access_token
from app.domains.tenant_service import ensure_platform_tenant
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit
from app.models.personnel_change import IAMPersonnelChangeRequest
from app.models.platform import (
    IAMApplication,
    IAMPermission,
    IAMTenant,
    IAMTenantApplication,
    IAMUser,
)
from app.models.rbac import IAMRole, IAMRolePermission, IAMUserRole
from app.models.session import IAMRefreshSession
from app.schemas.common import PaginatedData
from app.schemas.iam import (
    ChangePasswordRequest,
    CreateUserRequest,
    IAMUserProfile,
    LoginRequest,
    RefreshRequest,
    ReplaceUserOrgsRequest,
    ReplaceUserRolesRequest,
    ResetPasswordRequest,
    SessionSummary,
    SwitchTenantRequest,
    TenantMembershipBrief,
    TokenPairResponse,
    UpdateUserRequest,
    UserListPage,
    UserOrgBindingSummary,
    UserRoleBindingSummary,
    UserSummary,
)


async def _enabled_apps_for_tenant(session: AsyncSession, tenant_id: UUID) -> list[str]:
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


async def _load_user_orgs(session: AsyncSession, tenant_id: UUID, user_id: UUID) -> list[UserOrgBindingSummary]:
    rows = (
        await session.execute(
            select(IAMUserOrgUnit, IAMOrgUnit)
            .join(IAMOrgUnit, IAMOrgUnit.id == IAMUserOrgUnit.org_unit_id)
            .where(
                IAMUserOrgUnit.tenant_id == tenant_id,
                IAMUserOrgUnit.user_id == user_id,
                IAMOrgUnit.status == "ACTIVE",
            )
            .order_by(IAMUserOrgUnit.is_primary.desc(), IAMOrgUnit.depth.asc())
        )
    ).all()
    return [
        UserOrgBindingSummary(
            org_unit_id=org.id,
            org_code=org.org_code,
            org_name=org.name,
            org_path=org.org_path,
            is_primary=uo.is_primary,
            position_title=uo.position_title,
        )
        for uo, org in rows
    ]


async def _load_user_role_bindings(
    session: AsyncSession, tenant_id: UUID, user_id: UUID
) -> list[UserRoleBindingSummary]:
    rows = (
        await session.execute(
            select(IAMUserRole, IAMRole)
            .join(IAMRole, IAMRole.id == IAMUserRole.role_id)
            .where(IAMUserRole.tenant_id == tenant_id, IAMUserRole.user_id == user_id)
        )
    ).all()
    return [
        UserRoleBindingSummary(
            role_id=role.id,
            role_code=role.code,
            role_name=role.name,
            app_code=role.app_code,
            org_unit_id=ur.org_unit_id,
            data_scope=ur.data_scope,
            expires_at=ur.expires_at,
        )
        for ur, role in rows
    ]


async def _check_hq_switch_authority(
    session: AsyncSession, *, hq_tenant_id: UUID, user_id: UUID
) -> bool:
    """Verify live in DB that user holds ACTIVE membership in hq_tenant_id with iam:group:switch_subsidiary."""
    hq = await session.scalar(
        select(IAMTenant).where(
            IAMTenant.id == hq_tenant_id,
            IAMTenant.tenant_type == "GROUP_HQ",
            IAMTenant.status == "ACTIVE",
        )
    )
    if not hq:
        return False
    await apply_async_rls_context(session, hq.id, allow_switch=True)
    hq_mem = await session.scalar(
        select(IAMTenantMembership).where(
            IAMTenantMembership.tenant_id == hq.id,
            IAMTenantMembership.user_id == user_id,
            IAMTenantMembership.status == "ACTIVE",
        )
    )
    if not hq_mem:
        return False
    _, hq_perms, _, _ = await load_live_user_authz(
        session, tenant_id=hq.id, user_id=user_id, app_code=None, use_cache=False
    )
    return "iam:group:switch_subsidiary" in hq_perms


async def _build_available_tenants(
    session: AsyncSession,
    *,
    current_tenant: IAMTenant,
    user_id: UUID,
    hq_tenant_id: UUID | None,
    has_hq_switch_perm: bool,
) -> list[TenantMembershipBrief]:
    """Build switchable tenant list with strict tier isolation.

    - GROUP_HQ authorized user: sees GROUP_HQ + all ACTIVE child SUBSIDIARY tenants.
    - Pure SUBSIDIARY user: sees ONLY current subsidiary (zero cross-subsidiary visibility!).
    """
    if has_hq_switch_perm and hq_tenant_id is not None:
        hq = await session.scalar(select(IAMTenant).where(IAMTenant.id == hq_tenant_id, IAMTenant.status == "ACTIVE"))
        subs = (
            await session.execute(
                select(IAMTenant)
                .where(
                    IAMTenant.parent_tenant_id == hq_tenant_id,
                    IAMTenant.tenant_type == "SUBSIDIARY",
                    IAMTenant.status == "ACTIVE",
                )
                .order_by(IAMTenant.tenant_code.asc())
            )
        ).scalars().all()
        items: list[TenantMembershipBrief] = []
        if hq:
            items.append(
                TenantMembershipBrief(
                    tenant_id=hq.id,
                    tenant_code=hq.tenant_code,
                    tenant_name=hq.name,
                    tenant_type=hq.tenant_type,
                    status=hq.status,
                    can_switch=True,
                )
            )
        for s in subs:
            items.append(
                TenantMembershipBrief(
                    tenant_id=s.id,
                    tenant_code=s.tenant_code,
                    tenant_name=s.name,
                    tenant_type=s.tenant_type,
                    status=s.status,
                    can_switch=True,
                )
            )
        return items

    return [
        TenantMembershipBrief(
            tenant_id=current_tenant.id,
            tenant_code=current_tenant.tenant_code,
            tenant_name=current_tenant.name,
            tenant_type=current_tenant.tenant_type,
            status=current_tenant.status,
            can_switch=False,
        )
    ]


async def _build_profile_and_issue_tokens(
    session: AsyncSession,
    *,
    tenant: IAMTenant,
    user: IAMUser,
    hq_tenant_id: UUID | None,
    is_hq_supervisory: bool,
    requested_app_code: str | None,
    device_info: str | None,
    client_ip: str | None,
    token_family_id: UUID | None = None,
    parent_token_hash: str | None = None,
) -> TokenPairResponse:
    settings = get_settings()
    enabled_apps = await _enabled_apps_for_tenant(session, tenant.id)
    if requested_app_code:
        req_app = requested_app_code.strip().lower()
        if req_app not in enabled_apps:
            raise ForbiddenError(f"Tenant '{tenant.tenant_code}' is not subscribed to application '{req_app}'")
        audiences = sorted(set(["eaop_iam", req_app]))
    else:
        audiences = enabled_apps or ["eaop_iam"]

    await apply_async_rls_context(session, tenant.id, allow_switch=True)
    orgs = await _load_user_orgs(session, tenant.id, user.id)
    primary_org_id = next((o.org_unit_id for o in orgs if o.is_primary), None)

    if is_hq_supervisory:
        roles = ["GROUP_HQ_SUPERVISORY_VIEW"]
        permissions = sorted(GROUP_HQ_SUPERVISORY_PERMISSIONS)
        pver = compute_permissions_version(permissions)
    else:
        roles, permissions, _, pver = await load_live_user_authz(
            session, tenant_id=tenant.id, user_id=user.id, app_code=None, use_cache=False
        )

    has_hq_switch = (
        tenant.tenant_type == "GROUP_HQ" and "iam:group:switch_subsidiary" in permissions
    ) or (hq_tenant_id is not None)
    effective_hq_tid = tenant.id if (tenant.tenant_type == "GROUP_HQ" and "iam:group:switch_subsidiary" in permissions) else hq_tenant_id

    policy = tenant.security_policy or {}
    access_ttl_min = int(policy.get("access_token_expire_minutes", settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    refresh_ttl_days = int(policy.get("refresh_token_expire_days", settings.REFRESH_TOKEN_EXPIRE_DAYS))

    raw_refresh, refresh_hash = generate_refresh_token(tenant.id)
    session_id = generate_uuid7()
    family_id = token_family_id or generate_uuid7()
    refresh_exp = datetime.now(timezone.utc) + timedelta(days=refresh_ttl_days)

    refresh_row = IAMRefreshSession(
        id=session_id,
        tenant_id=tenant.id,
        user_id=user.id,
        token_family_id=family_id,
        token_version=int(user.token_version),
        token_hash=refresh_hash,
        parent_token_hash=parent_token_hash,
        status="ACTIVE",
        device_info=(device_info or "")[:255] or None,
        client_ip=normalize_client_ip(client_ip),
        expires_at=refresh_exp,
    )
    session.add(refresh_row)
    await session.flush()

    access_jwt, _jti, _exp, expires_in = await issue_access_token(
        session,
        user_id=user.id,
        tenant_id=tenant.id,
        tenant_code=tenant.tenant_code,
        tenant_type=tenant.tenant_type,
        session_id=session_id,
        token_version=user.token_version,
        roles=roles,
        pver=pver,
        audiences=audiences,
        primary_org_id=primary_org_id,
        hq_tenant_id=effective_hq_tid,
        expire_minutes=access_ttl_min,
    )

    avail = await _build_available_tenants(
        session,
        current_tenant=tenant,
        user_id=user.id,
        hq_tenant_id=effective_hq_tid,
        has_hq_switch_perm=has_hq_switch,
    )
    profile = IAMUserProfile(
        user_id=user.id,
        tenant_id=tenant.id,
        tenant_code=tenant.tenant_code,
        tenant_name=tenant.name,
        tenant_type=tenant.tenant_type,
        parent_tenant_id=tenant.parent_tenant_id,
        hq_tenant_id=effective_hq_tid,
        is_hq_supervisory_session=is_hq_supervisory,
        email=user.email,
        username=user.username,
        display_name=user.display_name,
        identity_type=user.identity_type,
        must_change_password=user.must_change_password,
        primary_org_id=primary_org_id,
        orgs=orgs,
        roles=roles,
        permissions=permissions,
        enabled_apps=enabled_apps,
        available_tenants=avail,
    )
    return TokenPairResponse(
        access_token=access_jwt,
        refresh_token=raw_refresh,
        expires_in=expires_in,
        refresh_expires_in=refresh_ttl_days * 86400,
        session_id=session_id,
        profile=profile,
    )


async def authenticate_user(
    session: AsyncSession,
    *,
    payload: LoginRequest,
    client_ip: str | None = None,
    user_agent: str | None = None,
    trace_id: str = "internal",
) -> TokenPairResponse:
    tenant_code = payload.tenant_code.strip()
    ident = payload.identifier.strip().lower()
    rate_key = f"{tenant_code}:{ident}:{client_ip or 'unknown'}"
    login_rate_limiter.check_allowed(rate_key)

    tenant = await session.scalar(
        select(IAMTenant).where(IAMTenant.tenant_code == tenant_code, IAMTenant.status == "ACTIVE")
    )
    if not tenant:
        verify_dummy_password(payload.password)
        login_rate_limiter.record_failure(rate_key)
        platform_tenant = await ensure_platform_tenant(session)
        await apply_async_rls_context(session, platform_tenant.id, allow_switch=True)
        await record_login_log(
            session,
            tenant_id=platform_tenant.id,
            login_identifier=f"{tenant_code}/{ident}",
            event_type="LOGIN_FAILED",
            failure_reason="tenant_not_found_or_inactive",
            client_ip=client_ip,
            user_agent=user_agent,
            trace_id=trace_id,
        )
        await session.commit()
        raise UnauthorizedError("Invalid tenant code or credentials")

    await apply_async_rls_context(session, tenant.id, allow_switch=True)
    user = await session.scalar(
        select(IAMUser).where(or_(IAMUser.email == ident, IAMUser.username == ident))
    )
    if not user:
        verify_dummy_password(payload.password)
        login_rate_limiter.record_failure(rate_key)
        await record_login_log(
            session,
            tenant_id=tenant.id,
            login_identifier=ident,
            event_type="LOGIN_FAILED",
            failure_reason="user_not_found",
            client_ip=client_ip,
            user_agent=user_agent,
            trace_id=trace_id,
        )
        await session.commit()
        raise UnauthorizedError("Invalid tenant code or credentials")

    # Verify tenant membership BEFORE password disclosure / account state leakage
    membership = await session.scalar(
        select(IAMTenantMembership).where(
            IAMTenantMembership.tenant_id == tenant.id,
            IAMTenantMembership.user_id == user.id,
            IAMTenantMembership.status == "ACTIVE",
        )
    )
    if not membership or user.status == "DISABLED":
        verify_dummy_password(payload.password)
        login_rate_limiter.record_failure(rate_key)
        await record_login_log(
            session,
            tenant_id=tenant.id,
            user_id=user.id,
            login_identifier=ident,
            event_type="LOGIN_FAILED",
            failure_reason="membership_or_user_inactive",
            client_ip=client_ip,
            user_agent=user_agent,
            trace_id=trace_id,
        )
        await session.commit()
        raise UnauthorizedError("Invalid tenant code or credentials")

    now = datetime.now(timezone.utc)
    if user.locked_until is not None:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            await record_login_log(
                session,
                tenant_id=tenant.id,
                user_id=user.id,
                login_identifier=ident,
                event_type="LOGIN_FAILED",
                failure_reason="account_locked",
                client_ip=client_ip,
                user_agent=user_agent,
                trace_id=trace_id,
            )
            await session.commit()
            raise AccountLockedError("Account is temporarily locked due to repeated failed attempts")

    policy = tenant.security_policy or {}
    max_attempts = int(policy.get("login_max_attempts", get_settings().LOGIN_MAX_ATTEMPTS))
    lock_minutes = int(policy.get("account_lock_minutes", get_settings().ACCOUNT_LOCK_MINUTES))

    if not verify_password(payload.password, user.password_hash):
        login_rate_limiter.record_failure(rate_key)
        user.failed_login_count += 1
        if user.failed_login_count >= max_attempts:
            user.locked_until = now + timedelta(minutes=lock_minutes)
            user.status = "LOCKED"
        await record_login_log(
            session,
            tenant_id=tenant.id,
            user_id=user.id,
            login_identifier=ident,
            event_type="LOGIN_FAILED",
            failure_reason="invalid_password",
            client_ip=client_ip,
            user_agent=user_agent,
            trace_id=trace_id,
        )
        await session.commit()
        raise UnauthorizedError("Invalid tenant code or credentials")

    login_rate_limiter.reset(rate_key)
    user.failed_login_count = 0
    user.locked_until = None
    if user.status == "LOCKED":
        user.status = "ACTIVE"
    user.last_login_at = now

    token_pair = await _build_profile_and_issue_tokens(
        session,
        tenant=tenant,
        user=user,
        hq_tenant_id=None,
        is_hq_supervisory=False,
        requested_app_code=payload.app_code,
        device_info=payload.device_info or user_agent,
        client_ip=client_ip,
    )
    await record_login_log(
        session,
        tenant_id=tenant.id,
        user_id=user.id,
        login_identifier=ident,
        event_type="LOGIN_SUCCESS",
        session_id=token_pair.session_id,
        client_ip=client_ip,
        user_agent=user_agent,
        trace_id=trace_id,
    )
    await session.commit()
    publish_user_token_version(user.id, user.token_version)
    return token_pair


async def refresh_access_token(
    session: AsyncSession,
    *,
    payload: RefreshRequest,
    client_ip: str | None = None,
    user_agent: str | None = None,
    trace_id: str = "internal",
) -> TokenPairResponse:
    """One-time Refresh Token rotation with automatic Token Family reuse-attack circuit breaker."""
    tenant_id = parse_refresh_token_tenant_id(payload.refresh_token)
    if tenant_id is None:
        raise UnauthorizedError("Invalid refresh token format", code="TOKEN_REVOKED_401")

    tenant = await session.scalar(
        select(IAMTenant).where(IAMTenant.id == tenant_id, IAMTenant.status == "ACTIVE")
    )
    if not tenant:
        raise UnauthorizedError("Tenant is inactive or not found", code="TOKEN_REVOKED_401")

    await apply_async_rls_context(session, tenant.id, allow_switch=True)
    tok_hash = hash_refresh_token(payload.refresh_token)
    is_pg = (session.get_bind().dialect.name == "postgresql") if session.get_bind() is not None else False
    sess_stmt = (
        select(IAMRefreshSession)
        .where(
            IAMRefreshSession.tenant_id == tenant.id,
            IAMRefreshSession.token_hash == tok_hash,
        )
        .execution_options(populate_existing=True)
    )
    if is_pg:
        sess_stmt = sess_stmt.with_for_update()
    sess = await session.scalar(sess_stmt)
    if not sess:
        raise UnauthorizedError("Invalid or unknown refresh token", code="TOKEN_REVOKED_401")

    now = datetime.now(timezone.utc)

    async def _revoke_token_family(
        *,
        reason: str,
        event_type: str,
        failure_reason: str,
        audit_action: str,
    ) -> None:
        fam_stmt = (
            select(IAMRefreshSession)
            .where(
                IAMRefreshSession.tenant_id == tenant.id,
                IAMRefreshSession.token_family_id == sess.token_family_id,
            )
            .execution_options(populate_existing=True)
        )
        if is_pg:
            fam_stmt = fam_stmt.with_for_update()
        family_rows = (await session.execute(fam_stmt)).scalars().all()
        revoked_sids: list[UUID] = []
        for row in family_rows:
            row.status = "REVOKED"
            row.revoked_at = now
            row.revoke_reason = reason
            revoked_sids.append(row.id)

        await record_login_log(
            session,
            tenant_id=tenant.id,
            user_id=sess.user_id,
            login_identifier=str(sess.user_id),
            event_type=event_type,
            failure_reason=failure_reason,
            session_id=sess.id,
            client_ip=client_ip,
            user_agent=user_agent,
            trace_id=trace_id,
        )
        await record_audit_log(
            session,
            tenant_id=tenant.id,
            actor_type="SYSTEM",
            actor_id="iam:session-guard",
            action=audit_action,
            resource_type="refresh_session",
            resource_id=sess.token_family_id,
            after_state={"revoked_family_sessions": len(family_rows), "user_id": str(sess.user_id), "reason": reason},
            trace_id=trace_id,
            client_ip=client_ip,
        )
        await session.commit()
        for rsid in revoked_sids:
            revoke_session_id(rsid)

    # REUSE DETECTION: If a ROTATED token is replayed, revoke the ENTIRE token family immediately!
    if sess.status == "ROTATED":
        await _revoke_token_family(
            reason="REFRESH_TOKEN_REUSE_DETECTED",
            event_type="TOKEN_REUSE_ALERT",
            failure_reason="rotated_refresh_token_replayed",
            audit_action="REFRESH_TOKEN_REUSE_DETECTED",
        )
        raise UnauthorizedError("Refresh token reuse detected; session family revoked", code="TOKEN_REVOKED_401")

    if sess.status != "ACTIVE":
        raise UnauthorizedError("Refresh session has been revoked", code="TOKEN_REVOKED_401")

    exp_at = sess.expires_at
    if exp_at.tzinfo is None:
        exp_at = exp_at.replace(tzinfo=timezone.utc)
    if exp_at <= now:
        sess.status = "REVOKED"
        sess.revoked_at = now
        sess.revoke_reason = "EXPIRED"
        await session.commit()
        raise UnauthorizedError("Refresh token has expired", code="TOKEN_EXPIRED_401")

    user = await session.scalar(
        select(IAMUser).where(IAMUser.id == sess.user_id, IAMUser.status == "ACTIVE")
    )
    if not user:
        await _revoke_token_family(
            reason="USER_INACTIVE",
            event_type="SESSION_REVOKED",
            failure_reason="user_account_inactive",
            audit_action="REFRESH_SESSION_USER_INACTIVE",
        )
        raise UnauthorizedError("User account is inactive", code="TOKEN_REVOKED_401")

    # IAM-01: Cross-tenant global revocation enforcement via token_version binding!
    # Even if logout-all / password-change / reset happened in ANOTHER tenant (isolated by PG16 RLS),
    # user.token_version was incremented globally -> reject and revoke entire family immediately.
    if int(sess.token_version) != int(user.token_version):
        await _revoke_token_family(
            reason="TOKEN_VERSION_SUPERSEDED",
            event_type="SESSION_REVOKED",
            failure_reason="refresh_token_version_superseded",
            audit_action="REFRESH_TOKEN_VERSION_MISMATCH_REVOKED",
        )
        raise UnauthorizedError(
            "Refresh session superseded by global logout or password change",
            code="TOKEN_REVOKED_401",
        )

    membership = await session.scalar(
        select(IAMTenantMembership).where(
            IAMTenantMembership.tenant_id == tenant.id,
            IAMTenantMembership.user_id == user.id,
            IAMTenantMembership.status == "ACTIVE",
        )
    )
    is_hq_sup = False
    hq_tid: UUID | None = None
    if not membership:
        if tenant.parent_tenant_id and await _check_hq_switch_authority(
            session, hq_tenant_id=tenant.parent_tenant_id, user_id=user.id
        ):
            is_hq_sup = True
            hq_tid = tenant.parent_tenant_id
            await apply_async_rls_context(session, tenant.id, allow_switch=True)
        else:
            raise UnauthorizedError("Tenant membership is no longer active", code="TOKEN_REVOKED_401")
    elif tenant.tenant_type == "SUBSIDIARY" and tenant.parent_tenant_id is not None:
        # IAM06: Dual HQ + Subsidiary members retain switch-back entry on refresh,
        # and automatically converge if HQ membership or switch permission was revoked.
        has_hq = await _check_hq_switch_authority(
            session, hq_tenant_id=tenant.parent_tenant_id, user_id=user.id
        )
        await apply_async_rls_context(session, tenant.id, allow_switch=True)
        if has_hq:
            hq_tid = tenant.parent_tenant_id

    # IAM-04: Atomic conditional transition ACTIVE -> ROTATED (paired with PG FOR UPDATE lock above)
    # guarantees at most ONE concurrent refresh request can ever win one-time rotation.
    rotated_res = await session.execute(
        update(IAMRefreshSession)
        .where(
            IAMRefreshSession.id == sess.id,
            IAMRefreshSession.tenant_id == tenant.id,
            IAMRefreshSession.status == "ACTIVE",
            IAMRefreshSession.token_version == int(user.token_version),
        )
        .values(status="ROTATED", revoked_at=now)
    )
    if (rotated_res.rowcount or 0) != 1:
        await _revoke_token_family(
            reason="REFRESH_TOKEN_CONCURRENT_REPLAY",
            event_type="TOKEN_REUSE_ALERT",
            failure_reason="concurrent_refresh_token_replay",
            audit_action="REFRESH_TOKEN_REUSE_DETECTED",
        )
        raise UnauthorizedError("Refresh token reuse detected; session family revoked", code="TOKEN_REVOKED_401")

    token_pair = await _build_profile_and_issue_tokens(
        session,
        tenant=tenant,
        user=user,
        hq_tenant_id=hq_tid,
        is_hq_supervisory=is_hq_sup,
        requested_app_code=payload.app_code,
        device_info=sess.device_info or user_agent,
        client_ip=client_ip,
        token_family_id=sess.token_family_id,
        parent_token_hash=sess.token_hash,
    )
    await record_login_log(
        session,
        tenant_id=tenant.id,
        user_id=user.id,
        login_identifier=user.email,
        event_type="TOKEN_REFRESH",
        session_id=token_pair.session_id,
        client_ip=client_ip,
        user_agent=user_agent,
        trace_id=trace_id,
    )
    await session.commit()
    revoke_session_id(sess.id)
    return token_pair


async def switch_tenant(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    payload: SwitchTenantRequest,
) -> TokenPairResponse:
    """Tiered Group HQ <-> Subsidiary seamless switching.

    - ONLY active GROUP_HQ users holding `iam:group:switch_subsidiary` may seamlessly switch
      between their GROUP_HQ and its child SUBSIDIARY tenants.
    - Pure SUBSIDIARY users are STRICTLY FORBIDDEN from cross-subsidiary or upward switching (403).
    """
    hq_tid = ctx.hq_tenant_id or (ctx.tenant_id if ctx.tenant_type == "GROUP_HQ" else None)
    if not hq_tid or not await _check_hq_switch_authority(session, hq_tenant_id=hq_tid, user_id=ctx.user_id):
        await apply_async_rls_context(session, ctx.tenant_id, allow_switch=True)
        raise ForbiddenError(
            "Cross-tenant switching is restricted to authorized GROUP_HQ personnel; subsidiaries are strictly isolated",
            code="CROSS_TENANT_SWITCH_FORBIDDEN_403",
        )

    target = await session.scalar(
        select(IAMTenant).where(
            IAMTenant.tenant_code == payload.target_tenant_code.strip(),
            IAMTenant.status == "ACTIVE",
        )
    )
    if not target:
        raise NotFoundError("Target tenant not found or inactive")

    # Target must be either the user's own GROUP_HQ or one of its direct child SUBSIDIARY tenants
    allowed_target = (target.id == hq_tid) or (
        target.tenant_type == "SUBSIDIARY" and target.parent_tenant_id == hq_tid
    )
    if not allowed_target:
        raise ForbiddenError(
            "Target tenant is outside your supervising GROUP_HQ hierarchy",
            code="CROSS_TENANT_SWITCH_FORBIDDEN_403",
        )

    user = await session.scalar(select(IAMUser).where(IAMUser.id == ctx.user_id, IAMUser.status == "ACTIVE"))
    if not user:
        raise UnauthorizedError("User is inactive")

    await apply_async_rls_context(session, target.id, allow_switch=True)
    target_mem = await session.scalar(
        select(IAMTenantMembership).where(
            IAMTenantMembership.tenant_id == target.id,
            IAMTenantMembership.user_id == user.id,
            IAMTenantMembership.status == "ACTIVE",
        )
    )
    is_hq_supervisory = target_mem is None and target.id != hq_tid

    token_pair = await _build_profile_and_issue_tokens(
        session,
        tenant=target,
        user=user,
        hq_tenant_id=hq_tid,
        is_hq_supervisory=is_hq_supervisory,
        requested_app_code=payload.app_code,
        device_info=ctx.user_agent,
        client_ip=ctx.client_ip,
    )
    await record_login_log(
        session,
        tenant_id=target.id,
        user_id=user.id,
        login_identifier=user.email,
        event_type="TENANT_SWITCH",
        session_id=token_pair.session_id,
        client_ip=ctx.client_ip,
        user_agent=ctx.user_agent,
        trace_id=ctx.trace_id,
    )
    await record_audit_log(
        session,
        tenant_id=target.id,
        action="GROUP_HQ_TENANT_SWITCHED",
        resource_type="tenant",
        resource_id=target.id,
        after_state={
            "from_tenant_id": str(ctx.tenant_id),
            "to_tenant_code": target.tenant_code,
            "is_hq_supervisory": is_hq_supervisory,
        },
    )
    await session.commit()
    return token_pair


async def logout_current_session(session: AsyncSession, *, ctx: IdentityContext) -> dict[str, bool]:
    revoke_jti(ctx.token_jti, ctx.token_exp)
    revoke_session_id(ctx.session_id)

    sess = await session.scalar(
        select(IAMRefreshSession).where(
            IAMRefreshSession.tenant_id == ctx.tenant_id,
            IAMRefreshSession.id == ctx.session_id,
        )
    )
    if sess and sess.status == "ACTIVE":
        sess.status = "REVOKED"
        sess.revoked_at = datetime.now(timezone.utc)
        sess.revoke_reason = "USER_LOGOUT"

    await record_login_log(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        login_identifier=str(ctx.user_id),
        event_type="LOGOUT",
        session_id=ctx.session_id,
    )
    await session.commit()
    return {"logged_out": True}


async def logout_all_sessions(session: AsyncSession, *, ctx: IdentityContext) -> dict[str, int]:
    user = await session.scalar(select(IAMUser).where(IAMUser.id == ctx.user_id))
    if not user:
        raise NotFoundError("User not found")
    user.token_version += 1
    new_ver = user.token_version

    now = datetime.now(timezone.utc)
    active_sessions = (
        await session.execute(
            select(IAMRefreshSession).where(
                IAMRefreshSession.tenant_id == ctx.tenant_id,
                IAMRefreshSession.user_id == ctx.user_id,
                IAMRefreshSession.status == "ACTIVE",
            )
        )
    ).scalars().all()
    for s in active_sessions:
        s.status = "REVOKED"
        s.revoked_at = now
        s.revoke_reason = "LOGOUT_ALL"
        revoke_session_id(s.id)

    revoke_jti(ctx.token_jti, ctx.token_exp)
    await record_login_log(
        session,
        tenant_id=ctx.tenant_id,
        user_id=ctx.user_id,
        login_identifier=user.email,
        event_type="SESSION_REVOKED",
        session_id=ctx.session_id,
    )
    await session.commit()
    publish_user_token_version(user.id, new_ver)
    return {"revoked_sessions": len(active_sessions), "token_version": new_ver}


async def get_current_profile(session: AsyncSession, *, ctx: IdentityContext) -> IAMUserProfile:
    tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == ctx.tenant_id))
    user = await session.scalar(select(IAMUser).where(IAMUser.id == ctx.user_id))
    if not tenant or not user:
        raise NotFoundError("Tenant or user not found")

    enabled_apps = await _enabled_apps_for_tenant(session, tenant.id)
    orgs = await _load_user_orgs(session, tenant.id, user.id)
    primary_org_id = next((o.org_unit_id for o in orgs if o.is_primary), None)
    if tenant.tenant_type == "GROUP_HQ" and "iam:group:switch_subsidiary" in ctx.permissions:
        has_hq_switch = True
        effective_hq_tid: UUID | None = tenant.id
    elif tenant.tenant_type == "SUBSIDIARY" and tenant.parent_tenant_id is not None:
        has_hq_switch = await _check_hq_switch_authority(
            session, hq_tenant_id=tenant.parent_tenant_id, user_id=user.id
        )
        await apply_async_rls_context(session, tenant.id, allow_switch=True)
        effective_hq_tid = tenant.parent_tenant_id if has_hq_switch else None
    else:
        has_hq_switch = bool(ctx.hq_tenant_id)
        effective_hq_tid = ctx.hq_tenant_id
    avail = await _build_available_tenants(
        session,
        current_tenant=tenant,
        user_id=user.id,
        hq_tenant_id=effective_hq_tid,
        has_hq_switch_perm=has_hq_switch,
    )
    return IAMUserProfile(
        user_id=user.id,
        tenant_id=tenant.id,
        tenant_code=tenant.tenant_code,
        tenant_name=tenant.name,
        tenant_type=tenant.tenant_type,
        parent_tenant_id=tenant.parent_tenant_id,
        hq_tenant_id=effective_hq_tid,
        is_hq_supervisory_session=ctx.is_hq_supervisory_session,
        email=user.email,
        username=user.username,
        display_name=user.display_name,
        identity_type=user.identity_type,
        must_change_password=user.must_change_password,
        primary_org_id=primary_org_id,
        orgs=orgs,
        roles=list(ctx.roles),
        permissions=sorted(ctx.permissions),
        enabled_apps=enabled_apps,
        available_tenants=avail,
    )


async def change_own_password(
    session: AsyncSession, *, ctx: IdentityContext, payload: ChangePasswordRequest
) -> dict[str, bool]:
    tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == ctx.tenant_id))
    user = await session.scalar(select(IAMUser).where(IAMUser.id == ctx.user_id))
    if not tenant or not user:
        raise NotFoundError("User not found")
    if not verify_password(payload.old_password, user.password_hash):
        raise UnauthorizedError("Current password is incorrect")

    validate_password_strength(payload.new_password, tenant.security_policy)
    user.password_hash = hash_password(payload.new_password)
    user.password_changed_at = datetime.now(timezone.utc)
    user.must_change_password = False
    user.token_version += 1
    new_ver = user.token_version

    # Revoke all active sessions in current tenant
    now = datetime.now(timezone.utc)
    sessions = (
        await session.execute(
            select(IAMRefreshSession).where(
                IAMRefreshSession.tenant_id == ctx.tenant_id,
                IAMRefreshSession.user_id == ctx.user_id,
                IAMRefreshSession.status == "ACTIVE",
            )
        )
    ).scalars().all()
    for s in sessions:
        s.status = "REVOKED"
        s.revoked_at = now
        s.revoke_reason = "PASSWORD_CHANGED"
        revoke_session_id(s.id)

    revoke_jti(ctx.token_jti, ctx.token_exp)
    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="USER_PASSWORD_CHANGED",
        resource_type="user",
        resource_id=user.id,
        after_state={"token_version": new_ver},
    )
    await session.commit()
    publish_user_token_version(user.id, new_ver)
    return {"password_changed": True}


async def list_own_sessions(session: AsyncSession, *, ctx: IdentityContext) -> list[SessionSummary]:
    rows = (
        await session.execute(
            select(IAMRefreshSession)
            .where(
                IAMRefreshSession.tenant_id == ctx.tenant_id,
                IAMRefreshSession.user_id == ctx.user_id,
                IAMRefreshSession.status == "ACTIVE",
            )
            .order_by(IAMRefreshSession.created_at.desc())
        )
    ).scalars().all()
    return [
        SessionSummary(
            session_id=s.id,
            token_family_id=s.token_family_id,
            status=s.status,
            device_info=s.device_info,
            client_ip=str(s.client_ip) if s.client_ip else None,
            created_at=s.created_at,
            expires_at=s.expires_at,
            is_current=(s.id == ctx.session_id),
        )
        for s in rows
    ]


async def revoke_own_session(session: AsyncSession, *, ctx: IdentityContext, sid: UUID) -> dict[str, bool]:
    row = await session.scalar(
        select(IAMRefreshSession).where(
            IAMRefreshSession.tenant_id == ctx.tenant_id,
            IAMRefreshSession.user_id == ctx.user_id,
            IAMRefreshSession.id == sid,
        )
    )
    if not row:
        raise NotFoundError("Session not found")
    row.status = "REVOKED"
    row.revoked_at = datetime.now(timezone.utc)
    row.revoke_reason = "USER_REVOKED_DEVICE"
    revoke_session_id(row.id)
    await session.commit()
    return {"revoked": True}


# --- Tenant-Scoped User Management (strict isolation; zero cross-subsidiary visibility) ---
async def _build_user_summary(
    session: AsyncSession, *, tenant_id: UUID, user: IAMUser, membership: IAMTenantMembership
) -> UserSummary:
    return UserSummary(
        id=user.id,
        email=user.email,
        username=user.username,
        display_name=user.display_name,
        identity_type=user.identity_type,
        user_status=user.status,
        membership_status=membership.status,
        employee_no=membership.employee_no,
        home_tenant_id=user.home_tenant_id,
        orgs=await _load_user_orgs(session, tenant_id, user.id),
        role_bindings=await _load_user_role_bindings(session, tenant_id, user.id),
        last_login_at=user.last_login_at,
        created_at=user.created_at,
    )


async def list_tenant_users(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    keyword: str | None = None,
    org_unit_id: UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> UserListPage:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)

    stmt = (
        select(IAMUser, IAMTenantMembership)
        .join(
            IAMTenantMembership,
            (IAMTenantMembership.user_id == IAMUser.id) & (IAMTenantMembership.tenant_id == tenant_id),
        )
        .where(IAMTenantMembership.status != "REMOVED")
    )
    if keyword and keyword.strip():
        kw = f"%{keyword.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(IAMUser.email).like(kw),
                func.lower(IAMUser.display_name).like(kw),
                func.lower(func.coalesce(IAMTenantMembership.employee_no, "")).like(kw),
            )
        )
    if org_unit_id is not None:
        org = await session.scalar(
            select(IAMOrgUnit).where(IAMOrgUnit.tenant_id == tenant_id, IAMOrgUnit.id == org_unit_id)
        )
        if not org:
            return UserListPage(items=[], total=0, active_total=0, page=page, page_size=page_size)
        sub_user_ids = select(IAMUserOrgUnit.user_id).join(
            IAMOrgUnit, IAMOrgUnit.id == IAMUserOrgUnit.org_unit_id
        ).where(
            IAMUserOrgUnit.tenant_id == tenant_id,
            IAMOrgUnit.tenant_id == tenant_id,
            IAMOrgUnit.org_path.like(f"{org.org_path}%"),
        )
        stmt = stmt.where(IAMUser.id.in_(sub_user_ids))

    all_rows = (await session.execute(stmt.order_by(IAMUser.created_at.desc()))).all()
    total = len(all_rows)
    active_total = sum(1 for u, m in all_rows if u.status == "ACTIVE" and m.status == "ACTIVE")
    sliced = all_rows[(page - 1) * page_size : page * page_size]
    items = [
        await _build_user_summary(session, tenant_id=tenant_id, user=u, membership=m) for u, m in sliced
    ]
    return UserListPage(items=items, total=total, active_total=active_total, page=page, page_size=page_size)


_DATA_SCOPE_RANK: dict[str, int] = {
    "SELF_ONLY": 1,
    "ORG_ONLY": 2,
    "ORG_AND_CHILDREN": 3,
    "ALL_TENANT": 4,
}
_ADMIN_ROLE_TIER: dict[str, int] = {
    "TENANT_ADMIN": 2,
    "GROUP_ADMIN": 3,
    "PLATFORM_SUPER_ADMIN": 4,
}
_PRIVILEGED_ADMIN_ROLES = frozenset(_ADMIN_ROLE_TIER.keys())


def _normalize_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _serialize_role_bindings_for_audit(
    bindings: list[UserRoleBindingSummary] | list[tuple[IAMRole, UUID | None, str, datetime | None]],
) -> list[dict[str, str | None]]:
    items: list[dict[str, str | None]] = []
    for entry in bindings:
        if isinstance(entry, UserRoleBindingSummary):
            items.append(
                {
                    "role_code": entry.role_code,
                    "org_unit_id": str(entry.org_unit_id) if entry.org_unit_id else None,
                    "data_scope": entry.data_scope,
                    "expires_at": entry.expires_at.isoformat() if entry.expires_at else None,
                }
            )
        else:
            role, org_uid, data_scope, exp_at = entry
            items.append(
                {
                    "role_code": role.code,
                    "org_unit_id": str(org_uid) if org_uid else None,
                    "data_scope": data_scope,
                    "expires_at": exp_at.isoformat() if exp_at else None,
                }
            )
    items.sort(key=lambda x: (x["role_code"] or "", x["org_unit_id"] or "*", x["data_scope"] or ""))
    return items


def _actor_admin_tier(ctx: IdentityContext) -> int:
    if ctx.is_platform_admin or "PLATFORM_SUPER_ADMIN" in ctx.roles:
        return 4
    if "GROUP_ADMIN" in ctx.roles:
        return 3
    if "TENANT_ADMIN" in ctx.roles:
        return 2
    return 0


async def _validate_and_prepare_role_bindings(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    tenant_type: str,
    role_bindings: list,
    actor_ctx: IdentityContext | None = None,
    target_user_id: UUID | None = None,
    existing_bindings: list[UserRoleBindingSummary] | None = None,
) -> list[tuple[IAMRole, UUID | None, str, datetime | None]]:
    codes = sorted(set(rb.role_code.strip().upper() for rb in role_bindings))
    roles = (
        await session.execute(
            select(IAMRole).where(
                IAMRole.tenant_id == tenant_id,
                IAMRole.code.in_(codes),
                IAMRole.status == "ACTIVE",
            )
        )
    ).scalars().all()
    role_map = {r.code: r for r in roles}
    missing = [c for c in codes if c not in role_map]
    if missing:
        raise ValidationError(f"Unknown or inactive role codes: {', '.join(missing)}")

    for r in roles:
        if not r.is_human_assignable:
            raise ForbiddenError(f"Role '{r.code}' cannot be assigned to human users")
        if tenant_type != "PLATFORM" and r.role_scope == "PLATFORM":
            raise ForbiddenError(f"Platform role '{r.code}' cannot be assigned inside a non-platform tenant")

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
    candidate_perm_set = set(perm_rows)

    # IAM-02: Operator privilege ceiling & anti-self-escalation enforcement
    if actor_ctx is not None and not actor_ctx.is_platform_admin:
        actor_tier = _actor_admin_tier(actor_ctx)
        # 1. Privileged administrative roles require equal-or-higher admin tier
        for r in roles:
            req_tier = _ADMIN_ROLE_TIER.get(r.code, 0)
            if req_tier > actor_tier:
                raise ForbiddenError(
                    f"Operator lacks authority to assign privileged role '{r.code}' (privilege escalation blocked)"
                )

        # 2. Non-admin delegated `iam:user:manage` operators cannot grant ANY permission they do not hold
        if actor_tier == 0:
            excess_perms = sorted(candidate_perm_set - actor_ctx.permissions)
            if excess_perms:
                raise ForbiddenError(
                    f"Cannot assign roles with permissions exceeding your own authority: {', '.join(excess_perms)}"
                )

        # 3. Anti-self-escalation: non-platform actor editing own roles cannot add roles, widen data_scope,
        #    clear org_unit_id restrictions, or extend/remove temporary expires_at!
        if target_user_id is not None and target_user_id == actor_ctx.user_id and existing_bindings is not None:
            existing_by_role: dict[str, list[UserRoleBindingSummary]] = {}
            for eb in existing_bindings:
                existing_by_role.setdefault(eb.role_code.upper(), []).append(eb)
            for rb in role_bindings:
                rc = rb.role_code.strip().upper()
                prev_list = existing_by_role.get(rc)
                if not prev_list:
                    raise ForbiddenError(f"Self-escalation blocked: cannot grant yourself new role '{rc}'")
                req_rank = _DATA_SCOPE_RANK.get(rb.data_scope, 4)
                req_exp = _normalize_utc(rb.expires_at)
                # Candidate binding must be subsumed by at least one existing binding of the same role
                subsumed = False
                for prev in prev_list:
                    prev_rank = _DATA_SCOPE_RANK.get(prev.data_scope, 4)
                    prev_exp = _normalize_utc(prev.expires_at)
                    scope_ok = req_rank <= prev_rank
                    org_ok = (prev.org_unit_id is None) or (rb.org_unit_id == prev.org_unit_id)
                    exp_ok = (prev_exp is None) or (req_exp is not None and req_exp <= prev_exp)
                    if scope_ok and org_ok and exp_ok:
                        subsumed = True
                        break
                if not subsumed:
                    raise ForbiddenError(
                        f"Self-escalation blocked: cannot widen data_scope, clear org_unit_id, "
                        f"or extend expires_at on own role '{rc}'"
                    )

        # 4. Delegated non-admin operator scope ceiling: cannot assign broader data_scope than their own
        #    `iam:user:manage` binding (prevents department-scoped or temporary manager from granting ALL_TENANT/permanent)
        if actor_tier == 0:
            _, _, actor_role_scopes, _ = await load_live_user_authz(
                session, tenant_id=tenant_id, user_id=actor_ctx.user_id, app_code=None, use_cache=False
            )
            mgr_scopes = [
                rs for rs in actor_role_scopes if "iam:user:manage" in (rs.get("permissions") or ())
            ]
            if mgr_scopes:
                max_mgr_rank = max(_DATA_SCOPE_RANK.get(rs.get("data_scope", "SELF_ONLY"), 1) for rs in mgr_scopes)
                mgr_has_permanent = any(rs.get("expires_at") is None for rs in mgr_scopes)
                mgr_max_exp = (
                    None
                    if mgr_has_permanent
                    else max(
                        _normalize_utc(datetime.fromisoformat(rs["expires_at"]))
                        for rs in mgr_scopes
                        if rs.get("expires_at")
                    )
                )
                for rb in role_bindings:
                    if _DATA_SCOPE_RANK.get(rb.data_scope, 4) > max_mgr_rank:
                        raise ForbiddenError(
                            f"Delegated operator cannot grant data_scope '{rb.data_scope}' "
                            "exceeding their own iam:user:manage data scope"
                        )
                    if mgr_max_exp is not None:
                        req_exp = _normalize_utc(rb.expires_at)
                        if req_exp is None or req_exp > mgr_max_exp:
                            raise ForbiddenError(
                                "Temporary delegated operator cannot grant permanent or longer-lived role bindings"
                            )

    await enforce_static_sod(
        session,
        tenant_id=tenant_id,
        candidate_role_codes=set(codes),
        candidate_perm_codes=candidate_perm_set,
    )

    prepared: list[tuple[IAMRole, UUID | None, str, datetime | None]] = []
    seen_binding_keys: set[tuple[UUID, str]] = set()
    for rb in role_bindings:
        role = role_map[rb.role_code.strip().upper()]
        scope_key = str(rb.org_unit_id) if rb.org_unit_id else "*"
        if (role.id, scope_key) in seen_binding_keys:
            raise ValidationError(
                f"Duplicate role binding for '{role.code}' on org_unit '{scope_key}' in request payload"
            )
        seen_binding_keys.add((role.id, scope_key))
        if rb.org_unit_id is not None:
            org = await session.scalar(
                select(IAMOrgUnit).where(
                    IAMOrgUnit.tenant_id == tenant_id,
                    IAMOrgUnit.id == rb.org_unit_id,
                    IAMOrgUnit.status == "ACTIVE",
                )
            )
            if not org:
                raise ValidationError("Role binding org_unit_id not found in current tenant")
        prepared.append((role, rb.org_unit_id, rb.data_scope, rb.expires_at))
    return prepared


async def create_tenant_user(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    payload: CreateUserRequest,
) -> UserSummary:
    tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == ctx.tenant_id))
    if not tenant:
        raise NotFoundError("Tenant not found")

    email_norm = payload.email.strip().lower()
    username_norm = payload.username.strip().lower() if payload.username else None

    existing_user = await session.scalar(select(IAMUser).where(IAMUser.email == email_norm))
    if existing_user:
        # Strict isolation: SUBSIDIARY admin cannot silently hijack or peek at another tenant's global user!
        # Cross-tenant relocation must go through Group HQ Personnel Change Request workflow.
        existing_mem = await session.scalar(
            select(IAMTenantMembership).where(
                IAMTenantMembership.tenant_id == tenant.id,
                IAMTenantMembership.user_id == existing_user.id,
            )
        )
        if existing_mem:
            raise ConflictError(f"User '{email_norm}' already belongs to this tenant")
        raise ConflictError(
            "Email is already registered in another group entity; submit a Group Personnel Change Request to relocate or assign"
        )

    if username_norm and await session.scalar(select(IAMUser).where(IAMUser.username == username_norm)):
        raise ConflictError(f"Username '{username_norm}' is already taken")

    if not payload.password:
        raise ValidationError("Password is required when creating a new user")
    validate_password_strength(payload.password, tenant.security_policy)

    prepared_roles = await _validate_and_prepare_role_bindings(
        session,
        tenant_id=tenant.id,
        tenant_type=tenant.tenant_type,
        role_bindings=payload.role_bindings,
        actor_ctx=ctx,
    )

    if payload.orgs:
        primaries = [o for o in payload.orgs if o.is_primary]
        if len(primaries) > 1:
            raise ValidationError("User can have at most one primary organization unit")
        for o in payload.orgs:
            found_org = await session.scalar(
                select(IAMOrgUnit).where(
                    IAMOrgUnit.tenant_id == tenant.id,
                    IAMOrgUnit.id == o.org_unit_id,
                    IAMOrgUnit.status == "ACTIVE",
                )
            )
            if not found_org:
                raise ValidationError(f"Organization unit '{o.org_unit_id}' not found in current tenant")

    user = IAMUser(
        email=email_norm,
        username=username_norm,
        display_name=payload.display_name.strip(),
        password_hash=hash_password(payload.password),
        identity_type="HUMAN",
        home_tenant_id=tenant.id,
        status="ACTIVE",
    )
    session.add(user)
    await session.flush()

    membership = IAMTenantMembership(
        tenant_id=tenant.id,
        user_id=user.id,
        employee_no=payload.employee_no.strip() if payload.employee_no else None,
        status="ACTIVE",
    )
    session.add(membership)

    for idx, o in enumerate(payload.orgs):
        session.add(
            IAMUserOrgUnit(
                tenant_id=tenant.id,
                user_id=user.id,
                org_unit_id=o.org_unit_id,
                is_primary=o.is_primary or (idx == 0 and not any(x.is_primary for x in payload.orgs)),
                position_title=o.position_title,
            )
        )

    seen_keys: set[tuple[UUID, str]] = set()
    for role, org_uid, data_scope, exp_at in prepared_roles:
        scope_key = str(org_uid) if org_uid else "*"
        if (role.id, scope_key) in seen_keys:
            continue
        seen_keys.add((role.id, scope_key))
        session.add(
            IAMUserRole(
                tenant_id=tenant.id,
                user_id=user.id,
                role_id=role.id,
                org_unit_id=org_uid,
                org_scope_key=scope_key,
                data_scope=data_scope,
                expires_at=exp_at,
                granted_by=ctx.user_id,
            )
        )

    await session.flush()
    await record_audit_log(
        session,
        tenant_id=tenant.id,
        action="USER_CREATED",
        resource_type="user",
        resource_id=user.id,
        after_state={
            "email": user.email,
            "roles": sorted(set(rb.role_code.upper() for rb in payload.role_bindings)),
            "role_bindings": _serialize_role_bindings_for_audit(prepared_roles),
        },
    )
    await session.commit()
    return await _build_user_summary(session, tenant_id=tenant.id, user=user, membership=membership)


async def get_tenant_user(session: AsyncSession, *, tenant_id: UUID, target_user_id: UUID) -> UserSummary:
    row = (
        await session.execute(
            select(IAMUser, IAMTenantMembership)
            .join(
                IAMTenantMembership,
                (IAMTenantMembership.user_id == IAMUser.id) & (IAMTenantMembership.tenant_id == tenant_id),
            )
            .where(IAMUser.id == target_user_id)
        )
    ).first()
    if not row:
        raise NotFoundError("User not found in current tenant")
    return await _build_user_summary(session, tenant_id=tenant_id, user=row[0], membership=row[1])


async def update_tenant_user(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    target_user_id: UUID,
    payload: UpdateUserRequest,
) -> UserSummary:
    row = (
        await session.execute(
            select(IAMUser, IAMTenantMembership)
            .join(
                IAMTenantMembership,
                (IAMTenantMembership.user_id == IAMUser.id) & (IAMTenantMembership.tenant_id == ctx.tenant_id),
            )
            .where(IAMUser.id == target_user_id)
        )
    ).first()
    if not row:
        raise NotFoundError("User not found in current tenant")
    user, membership = row

    if payload.membership_status in ("SUSPENDED", "REMOVED") and target_user_id == ctx.user_id:
        raise ConflictError("Cannot suspend or remove your own active administrator account")

    before = {
        "display_name": user.display_name,
        "employee_no": membership.employee_no,
        "membership_status": membership.status,
    }
    if payload.display_name is not None:
        user.display_name = payload.display_name.strip()
    if payload.employee_no is not None:
        membership.employee_no = payload.employee_no.strip() or None
    cancelled_pcr_ids: list[str] = []
    if payload.membership_status is not None:
        membership.status = payload.membership_status
        membership.authz_version += 1
        if payload.membership_status != "ACTIVE":
            now = datetime.now(timezone.utc)
            sessions = (
                await session.execute(
                    select(IAMRefreshSession).where(
                        IAMRefreshSession.tenant_id == ctx.tenant_id,
                        IAMRefreshSession.user_id == user.id,
                        IAMRefreshSession.status == "ACTIVE",
                    )
                )
            ).scalars().all()
            for s in sessions:
                s.status = "REVOKED"
                s.revoked_at = now
                s.revoke_reason = "MEMBERSHIP_DEACTIVATED"
                revoke_session_id(s.id)

            # IAM01: Automatically cancel any PENDING personnel change requests involving this member
            # so stale tickets cannot later resurrect a SUSPENDED/REMOVED member.
            pending_pcrs = (
                await session.execute(
                    select(IAMPersonnelChangeRequest).where(
                        IAMPersonnelChangeRequest.target_user_id == user.id,
                        IAMPersonnelChangeRequest.status == "PENDING",
                        or_(
                            IAMPersonnelChangeRequest.source_tenant_id == ctx.tenant_id,
                            IAMPersonnelChangeRequest.target_tenant_id == ctx.tenant_id,
                        ),
                    )
                )
            ).scalars().all()
            for pcr in pending_pcrs:
                await apply_async_rls_context(session, pcr.hq_tenant_id, allow_switch=True)
                pcr.status = "CANCELLED"
                pcr.reviewed_by = ctx.user_id
                pcr.reviewed_at = now
                pcr.review_comment = (
                    f"Auto-cancelled because member status changed to {payload.membership_status}"
                )
                cancelled_pcr_ids.append(str(pcr.id))
            if pending_pcrs:
                await apply_async_rls_context(session, ctx.tenant_id, allow_switch=True)

    await session.flush()
    invalidate_tenant_authz_cache(ctx.tenant_id, user.id)
    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="USER_UPDATED",
        resource_type="user",
        resource_id=user.id,
        before_state=before,
        after_state={
            "display_name": user.display_name,
            "employee_no": membership.employee_no,
            "membership_status": membership.status,
            "cancelled_personnel_change_ids": cancelled_pcr_ids,
        },
    )
    await session.commit()
    return await _build_user_summary(session, tenant_id=ctx.tenant_id, user=user, membership=membership)


async def replace_user_orgs(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    target_user_id: UUID,
    payload: ReplaceUserOrgsRequest,
) -> UserSummary:
    row = (
        await session.execute(
            select(IAMUser, IAMTenantMembership)
            .join(
                IAMTenantMembership,
                (IAMTenantMembership.user_id == IAMUser.id) & (IAMTenantMembership.tenant_id == ctx.tenant_id),
            )
            .where(IAMUser.id == target_user_id)
        )
    ).first()
    if not row:
        raise NotFoundError("User not found in current tenant")
    user, membership = row

    primaries = [o for o in payload.orgs if o.is_primary]
    if len(primaries) > 1:
        raise ValidationError("User can have at most one primary organization unit")
    for o in payload.orgs:
        found = await session.scalar(
            select(IAMOrgUnit).where(
                IAMOrgUnit.tenant_id == ctx.tenant_id,
                IAMOrgUnit.id == o.org_unit_id,
                IAMOrgUnit.status == "ACTIVE",
            )
        )
        if not found:
            raise ValidationError(f"Organization unit '{o.org_unit_id}' not found in current tenant")

    await session.execute(
        delete(IAMUserOrgUnit).where(
            IAMUserOrgUnit.tenant_id == ctx.tenant_id, IAMUserOrgUnit.user_id == user.id
        )
    )
    for idx, o in enumerate(payload.orgs):
        session.add(
            IAMUserOrgUnit(
                tenant_id=ctx.tenant_id,
                user_id=user.id,
                org_unit_id=o.org_unit_id,
                is_primary=o.is_primary or (idx == 0 and not primaries),
                position_title=o.position_title,
            )
        )

    await session.flush()
    invalidate_tenant_authz_cache(ctx.tenant_id, user.id)
    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="USER_ORGS_REPLACED",
        resource_type="user",
        resource_id=user.id,
        after_state={"org_unit_ids": [str(o.org_unit_id) for o in payload.orgs]},
    )
    await session.commit()
    return await _build_user_summary(session, tenant_id=ctx.tenant_id, user=user, membership=membership)


async def replace_user_roles(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    target_user_id: UUID,
    payload: ReplaceUserRolesRequest,
) -> UserSummary:
    row = (
        await session.execute(
            select(IAMUser, IAMTenantMembership)
            .join(
                IAMTenantMembership,
                (IAMTenantMembership.user_id == IAMUser.id) & (IAMTenantMembership.tenant_id == ctx.tenant_id),
            )
            .where(IAMUser.id == target_user_id)
        )
    ).first()
    if not row:
        raise NotFoundError("User not found in current tenant")
    user, membership = row

    before_bindings = await _load_user_role_bindings(session, ctx.tenant_id, user.id)
    prepared = await _validate_and_prepare_role_bindings(
        session,
        tenant_id=ctx.tenant_id,
        tenant_type=ctx.tenant_type,
        role_bindings=payload.role_bindings,
        actor_ctx=ctx,
        target_user_id=target_user_id,
        existing_bindings=before_bindings,
    )
    new_codes = sorted(set(r.code for r, _, _, _ in prepared))
    if target_user_id == ctx.user_id:
        admin_roles = {"TENANT_ADMIN", "GROUP_ADMIN", "PLATFORM_SUPER_ADMIN"}
        if (set(ctx.roles) & admin_roles) and not (set(new_codes) & admin_roles):
            raise ConflictError("Cannot revoke your own administrative role")

    before_roles = [b.role_code for b in before_bindings]
    await session.execute(
        delete(IAMUserRole).where(IAMUserRole.tenant_id == ctx.tenant_id, IAMUserRole.user_id == user.id)
    )
    seen_keys: set[tuple[UUID, str]] = set()
    for role, org_uid, data_scope, exp_at in prepared:
        scope_key = str(org_uid) if org_uid else "*"
        if (role.id, scope_key) in seen_keys:
            continue
        seen_keys.add((role.id, scope_key))
        session.add(
            IAMUserRole(
                tenant_id=ctx.tenant_id,
                user_id=user.id,
                role_id=role.id,
                org_unit_id=org_uid,
                org_scope_key=scope_key,
                data_scope=data_scope,
                expires_at=exp_at,
                granted_by=ctx.user_id,
            )
        )

    membership.authz_version += 1
    await session.flush()
    invalidate_tenant_authz_cache(ctx.tenant_id, user.id)
    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="USER_ROLES_UPDATED",
        resource_type="user",
        resource_id=user.id,
        before_state={
            "roles": sorted(set(before_roles)),
            "role_bindings": _serialize_role_bindings_for_audit(before_bindings),
        },
        after_state={
            "roles": new_codes,
            "role_bindings": _serialize_role_bindings_for_audit(prepared),
        },
    )
    await session.commit()
    return await _build_user_summary(session, tenant_id=ctx.tenant_id, user=user, membership=membership)


async def admin_reset_user_password(
    session: AsyncSession,
    *,
    ctx: IdentityContext,
    target_user_id: UUID,
    payload: ResetPasswordRequest,
) -> dict[str, bool]:
    """Reset user password with strict cross-tenant takeover protection."""
    tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == ctx.tenant_id))
    row = (
        await session.execute(
            select(IAMUser, IAMTenantMembership)
            .join(
                IAMTenantMembership,
                (IAMTenantMembership.user_id == IAMUser.id) & (IAMTenantMembership.tenant_id == ctx.tenant_id),
            )
            .where(IAMUser.id == target_user_id)
        )
    ).first()
    if not tenant or not row:
        raise NotFoundError("User not found in current tenant")
    user, _membership = row

    # Prevent cross-tenant account takeover: non-platform admin can ONLY reset users homed in their tenant
    if not ctx.is_platform_admin and user.home_tenant_id != ctx.tenant_id:
        raise ForbiddenError(
            "Cannot reset password for a group account whose home entity is another tenant"
        )

    validate_password_strength(payload.new_password, tenant.security_policy)
    user.password_hash = hash_password(payload.new_password)
    user.password_changed_at = datetime.now(timezone.utc)
    user.must_change_password = payload.must_change_password
    user.failed_login_count = 0
    user.locked_until = None
    if user.status == "LOCKED":
        user.status = "ACTIVE"
    user.token_version += 1
    new_ver = user.token_version

    now = datetime.now(timezone.utc)
    sessions = (
        await session.execute(
            select(IAMRefreshSession).where(
                IAMRefreshSession.tenant_id == ctx.tenant_id,
                IAMRefreshSession.user_id == user.id,
                IAMRefreshSession.status == "ACTIVE",
            )
        )
    ).scalars().all()
    for s in sessions:
        s.status = "REVOKED"
        s.revoked_at = now
        s.revoke_reason = "ADMIN_PASSWORD_RESET"
        revoke_session_id(s.id)

    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="USER_PASSWORD_RESET_BY_ADMIN",
        resource_type="user",
        resource_id=user.id,
        after_state={"must_change_password": user.must_change_password, "token_version": new_ver},
    )
    await session.commit()
    publish_user_token_version(user.id, new_ver)
    return {"password_reset": True}


async def admin_revoke_user_sessions(
    session: AsyncSession, *, ctx: IdentityContext, target_user_id: UUID
) -> dict[str, int]:
    row = (
        await session.execute(
            select(IAMUser, IAMTenantMembership)
            .join(
                IAMTenantMembership,
                (IAMTenantMembership.user_id == IAMUser.id) & (IAMTenantMembership.tenant_id == ctx.tenant_id),
            )
            .where(IAMUser.id == target_user_id)
        )
    ).first()
    if not row:
        raise NotFoundError("User not found in current tenant")
    user, _membership = row

    now = datetime.now(timezone.utc)
    sessions = (
        await session.execute(
            select(IAMRefreshSession).where(
                IAMRefreshSession.tenant_id == ctx.tenant_id,
                IAMRefreshSession.user_id == user.id,
                IAMRefreshSession.status == "ACTIVE",
            )
        )
    ).scalars().all()
    for s in sessions:
        s.status = "REVOKED"
        s.revoked_at = now
        s.revoke_reason = "ADMIN_FORCED_LOGOUT"
        revoke_session_id(s.id)

    bumped_ver: int | None = None
    if ctx.is_platform_admin or user.home_tenant_id == ctx.tenant_id:
        user.token_version += 1
        bumped_ver = user.token_version

    await record_audit_log(
        session,
        tenant_id=ctx.tenant_id,
        action="USER_SESSIONS_REVOKED_BY_ADMIN",
        resource_type="user",
        resource_id=user.id,
        after_state={"revoked_sessions": len(sessions), "token_version": bumped_ver},
    )
    await session.commit()
    if bumped_ver is not None:
        publish_user_token_version(user.id, bumped_ver)
    return {"revoked_sessions": len(sessions)}
