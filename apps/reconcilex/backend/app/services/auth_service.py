"""Authentication, tenant bootstrap, role seeding, and user management services."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit_log
from app.core.decimal_utils import ZERO_DECIMAL, format_money, parse_money
from app.core.exceptions import ConflictError, NotFoundError, ReconcileXError, UnauthorizedError
from app.core.security import (
    ROLE_PERMISSIONS,
    account_login_rate_limiter,
    create_access_token,
    hash_password,
    login_rate_limiter,
    verify_dummy_password,
    verify_password,
)
from app.core.tenant import apply_async_rls_context
from app.models.tenant import Role, Tenant, User, UserRole
from app.schemas.auth import (
    ApprovalPolicyUpdate,
    BootstrapTenantRequest,
    CreateUserRequest,
    LoginRequest,
    TenantRegistrationReceipt,
    TenantUserSummary,
    TokenResponse,
    UpdateUserRequest,
    UserProfile,
)

ROLE_DISPLAY_NAMES: dict[str, str] = {
    "TENANT_ADMIN": "租户管理员",
    "RECON_OPERATOR": "财务对账专员",
    "FINANCE_APPROVER": "财务审批人（主管）",
    "SENIOR_APPROVER": "高级审批人（总监）",
    "OPS_VIEWER": "业务运营",
    "AUDITOR": "审计员",
    "SYSTEM_AI_AGENT": "AI 智能体（只读建议）",
}


async def ensure_canonical_roles(session: AsyncSession) -> dict[str, Role]:
    result = await session.execute(select(Role))
    existing = {role.code: role for role in result.scalars().all()}

    for code, perms in ROLE_PERMISSIONS.items():
        if code not in existing:
            role = Role(code=code, name=ROLE_DISPLAY_NAMES.get(code, code), permissions=perms)
            session.add(role)
            existing[code] = role
        elif list(existing[code].permissions or []) != list(perms):
            existing[code].permissions = list(perms)
    await session.flush()
    return existing


async def _create_tenant_with_admin(
    session: AsyncSession,
    payload: BootstrapTenantRequest,
    *,
    tenant_status: str,
    admin_active: bool,
    audit_action: str,
    actor_id: str,
) -> tuple[Tenant, User]:
    tenant_code = payload.tenant_code.strip()
    existing_tenant = await session.scalar(select(Tenant).where(Tenant.tenant_code == tenant_code))
    if existing_tenant:
        raise ConflictError(f"Tenant code '{tenant_code}' already exists")

    roles_map = await ensure_canonical_roles(session)

    tenant = Tenant(
        tenant_code=tenant_code,
        name=payload.tenant_name.strip(),
        status=tenant_status,
        approval_policy={
            "low_risk_threshold": "10000.0000",
            "high_risk_threshold": "50000.0000",
        },
    )
    session.add(tenant)
    await session.flush()

    await apply_async_rls_context(session, tenant.id)

    admin_user = User(
        tenant_id=tenant.id,
        email=payload.admin_email.lower().strip(),
        full_name=payload.admin_name.strip(),
        password_hash=hash_password(payload.admin_password),
        is_active=admin_active,
    )
    session.add(admin_user)
    await session.flush()

    admin_role = roles_map["TENANT_ADMIN"]
    session.add(UserRole(tenant_id=tenant.id, user_id=admin_user.id, role_id=admin_role.id))

    await write_audit_log(
        session,
        tenant_id=tenant.id,
        actor_type="SYSTEM",
        actor_id=actor_id,
        action=audit_action,
        resource_type="tenant",
        resource_id=tenant.id,
        after_state={
            "tenant_code": tenant.tenant_code,
            "status": tenant.status,
            "admin_email": admin_user.email,
            "admin_active": admin_active,
        },
    )
    await session.commit()
    return tenant, admin_user


async def bootstrap_tenant(session: AsyncSession, payload: BootstrapTenantRequest) -> TokenResponse:
    tenant, admin_user = await _create_tenant_with_admin(
        session,
        payload,
        tenant_status="ACTIVE",
        admin_active=True,
        audit_action="TENANT_BOOTSTRAPPED",
        actor_id="dev:bootstrap-endpoint",
    )
    profile = await _build_user_profile(session, tenant, admin_user)
    token = create_access_token(
        user_id=admin_user.id,
        tenant_id=tenant.id,
        email=admin_user.email,
        roles=profile.roles,
        permissions=profile.permissions,
    )
    return TokenResponse(access_token=token, profile=profile)


async def bootstrap_tenant_via_cli(session: AsyncSession, payload: BootstrapTenantRequest) -> UserProfile:
    tenant, admin_user = await _create_tenant_with_admin(
        session,
        payload,
        tenant_status="ACTIVE",
        admin_active=True,
        audit_action="TENANT_BOOTSTRAPPED",
        actor_id="cli:init_tenant",
    )
    return await _build_user_profile(session, tenant, admin_user)


async def register_tenant(
    session: AsyncSession, payload: BootstrapTenantRequest
) -> TenantRegistrationReceipt:
    """Self-service tenant registration creates a PENDING_REVIEW tenant with NO active JWT."""
    tenant, admin_user = await _create_tenant_with_admin(
        session,
        payload,
        tenant_status="PENDING_REVIEW",
        admin_active=False,
        audit_action="TENANT_REGISTERED",
        actor_id="self-service:register",
    )
    return TenantRegistrationReceipt(
        tenant_id=tenant.id,
        tenant_code=tenant.tenant_code,
        tenant_name=tenant.name,
        status=tenant.status,
        admin_email=admin_user.email,
        message="Tenant registration submitted and pending administrator review",
    )


async def authenticate_user(
    session: AsyncSession,
    payload: LoginRequest,
    *,
    client_ip: str | None = None,
) -> TokenResponse:
    tenant_code = payload.tenant_code.strip()
    email = payload.email.lower().strip()
    rate_key = f"ip:{tenant_code}:{email}:{client_ip or 'unknown'}"
    account_rate_key = f"acct:{tenant_code}:{email}"
    login_rate_limiter.check_allowed(rate_key)
    account_login_rate_limiter.check_allowed(account_rate_key)

    tenant = await session.scalar(
        select(Tenant).where(Tenant.tenant_code == tenant_code, Tenant.status == "ACTIVE")
    )
    if not tenant:
        verify_dummy_password(payload.password)
        login_rate_limiter.record_failure(rate_key)
        account_login_rate_limiter.record_failure(account_rate_key)
        raise UnauthorizedError("Invalid tenant code or credentials")

    await apply_async_rls_context(session, tenant.id)

    user = await session.scalar(
        select(User).where(
            User.tenant_id == tenant.id,
            User.email == email,
            User.is_active.is_(True),
        )
    )
    if not user:
        verify_dummy_password(payload.password)
        login_rate_limiter.record_failure(rate_key)
        account_login_rate_limiter.record_failure(account_rate_key)
        await write_audit_log(
            session,
            tenant_id=tenant.id,
            actor_type="USER",
            actor_id=email,
            action="USER_LOGIN_FAILED",
            resource_type="user",
            after_state={"reason": "user_not_found_or_inactive"},
            client_ip=client_ip,
        )
        await session.commit()
        raise UnauthorizedError("Invalid tenant code or credentials")

    if not verify_password(payload.password, user.password_hash):
        login_rate_limiter.record_failure(rate_key)
        account_login_rate_limiter.record_failure(account_rate_key)
        await write_audit_log(
            session,
            tenant_id=tenant.id,
            actor_type="USER",
            actor_id=str(user.id),
            action="USER_LOGIN_FAILED",
            resource_type="user",
            resource_id=user.id,
            after_state={"reason": "invalid_password"},
            client_ip=client_ip,
        )
        await session.commit()
        raise UnauthorizedError("Invalid tenant code or credentials")

    login_rate_limiter.reset(rate_key)
    account_login_rate_limiter.reset(account_rate_key)
    profile = await _build_user_profile(session, tenant, user)
    token = create_access_token(
        user_id=user.id,
        tenant_id=tenant.id,
        email=user.email,
        roles=profile.roles,
        permissions=profile.permissions,
    )

    await write_audit_log(
        session,
        tenant_id=tenant.id,
        actor_type="USER",
        actor_id=str(user.id),
        action="USER_LOGIN",
        resource_type="user",
        resource_id=user.id,
        client_ip=client_ip,
    )
    await session.commit()
    return TokenResponse(access_token=token, profile=profile)


async def get_user_profile(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    override_roles: list[str] | None = None,
    override_permissions: list[str] | None = None,
) -> UserProfile:
    tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
    user = await session.scalar(select(User).where(User.id == user_id, User.tenant_id == tenant_id))
    if not tenant or not user:
        raise NotFoundError("User or tenant not found")
    profile = await _build_user_profile(session, tenant, user)
    if override_roles is not None or override_permissions is not None:
        return UserProfile(
            user_id=profile.user_id,
            tenant_id=profile.tenant_id,
            tenant_code=profile.tenant_code,
            tenant_name=profile.tenant_name,
            email=profile.email,
            full_name=profile.full_name,
            roles=sorted(set(override_roles)) if override_roles is not None else profile.roles,
            permissions=(
                sorted(set(override_permissions)) if override_permissions is not None else profile.permissions
            ),
            approval_policy=profile.approval_policy,
        )
    return profile


async def create_tenant_user(
    session: AsyncSession, *, tenant_id: UUID, payload: CreateUserRequest
) -> TenantUserSummary:
    roles_map = await ensure_canonical_roles(session)
    for rc in payload.role_codes:
        if rc not in roles_map or rc == "SYSTEM_AI_AGENT":
            raise ConflictError(f"Invalid assignable role: {rc}")

    email = payload.email.lower().strip()
    existing = await session.scalar(
        select(User).where(User.tenant_id == tenant_id, User.email == email)
    )
    if existing:
        raise ConflictError(f"User email '{email}' already exists in tenant")

    user = User(
        tenant_id=tenant_id,
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    session.add(user)
    await session.flush()

    for rc in sorted(set(payload.role_codes)):
        session.add(UserRole(tenant_id=tenant_id, user_id=user.id, role_id=roles_map[rc].id))

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="USER_CREATED",
        resource_type="user",
        resource_id=user.id,
        after_state={"email": email, "roles": payload.role_codes},
    )
    await session.commit()
    return TenantUserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        roles=sorted(set(payload.role_codes)),
        created_at=user.created_at,
    )


async def list_tenant_users(session: AsyncSession, *, tenant_id: UUID) -> list[TenantUserSummary]:
    users = (
        await session.execute(select(User).where(User.tenant_id == tenant_id).order_by(User.created_at.desc()))
    ).scalars().all()
    if not users:
        return []

    rows = (
        await session.execute(
            select(UserRole.user_id, Role.code)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.tenant_id == tenant_id)
        )
    ).all()
    role_by_user: dict[UUID, list[str]] = {}
    for uid, rcode in rows:
        role_by_user.setdefault(uid, []).append(rcode)

    return [
        TenantUserSummary(
            id=u.id,
            email=u.email,
            full_name=u.full_name,
            is_active=u.is_active,
            roles=sorted(role_by_user.get(u.id, [])),
            created_at=u.created_at,
        )
        for u in users
    ]


async def update_tenant_user(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    target_user_id: UUID,
    payload: UpdateUserRequest,
) -> TenantUserSummary:
    user = await session.scalar(
        select(User).where(User.tenant_id == tenant_id, User.id == target_user_id)
    )
    if not user:
        raise NotFoundError("User not found in current tenant")

    if payload.is_active is False and target_user_id == actor_user_id:
        raise ConflictError("Cannot deactivate your own active administrator account")

    before_roles = (
        await session.execute(
            select(Role.code)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.tenant_id == tenant_id, UserRole.user_id == target_user_id)
        )
    ).scalars().all()
    before_state = {
        "full_name": user.full_name,
        "is_active": user.is_active,
        "roles": sorted(before_roles),
    }

    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)

    final_roles = sorted(before_roles)
    if payload.role_codes is not None:
        roles_map = await ensure_canonical_roles(session)
        cleaned_roles = sorted(set(payload.role_codes))
        for rc in cleaned_roles:
            if rc not in roles_map or rc == "SYSTEM_AI_AGENT":
                raise ConflictError(f"Invalid assignable role: {rc}")
        if target_user_id == actor_user_id and "TENANT_ADMIN" not in cleaned_roles:
            raise ConflictError("Cannot revoke TENANT_ADMIN from your own account")
        await session.execute(
            delete(UserRole).where(
                UserRole.tenant_id == tenant_id, UserRole.user_id == target_user_id
            )
        )
        for rc in cleaned_roles:
            session.add(UserRole(tenant_id=tenant_id, user_id=target_user_id, role_id=roles_map[rc].id))
        final_roles = cleaned_roles

    await session.flush()
    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="USER_UPDATED",
        resource_type="user",
        resource_id=user.id,
        before_state=before_state,
        after_state={
            "full_name": user.full_name,
            "is_active": user.is_active,
            "roles": final_roles,
            "password_reset": payload.password is not None,
        },
    )
    await session.commit()
    return TenantUserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        roles=final_roles,
        created_at=user.created_at,
    )


async def update_tenant_approval_policy(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    payload: ApprovalPolicyUpdate,
) -> dict[str, str]:
    try:
        low_dec = parse_money(payload.low_risk_threshold)
        high_dec = parse_money(payload.high_risk_threshold)
    except Exception as exc:
        raise ReconcileXError("VALIDATION_422", f"Invalid threshold amount: {exc}", status_code=422) from exc

    if low_dec <= ZERO_DECIMAL or high_dec <= low_dec:
        raise ReconcileXError(
            "VALIDATION_422",
            "Approval policy requires 0 < low_risk_threshold < high_risk_threshold",
            status_code=422,
        )

    tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
    if not tenant:
        raise NotFoundError("Tenant not found")

    before_policy = dict(tenant.approval_policy or {})
    new_policy = {
        **before_policy,
        "low_risk_threshold": format_money(low_dec),
        "high_risk_threshold": format_money(high_dec),
    }
    tenant.approval_policy = new_policy
    await session.flush()
    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="TENANT_APPROVAL_POLICY_UPDATED",
        resource_type="tenant",
        resource_id=tenant.id,
        before_state=before_policy,
        after_state=new_policy,
    )
    await session.commit()
    return new_policy


async def _build_user_profile(session: AsyncSession, tenant: Tenant, user: User) -> UserProfile:
    rows = (
        await session.execute(
            select(Role.code, Role.permissions)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.tenant_id == tenant.id, UserRole.user_id == user.id)
        )
    ).all()

    roles: list[str] = []
    perms: set[str] = set()
    for code, role_perms in rows:
        roles.append(code)
        perms.update(role_perms or [])

    return UserProfile(
        user_id=user.id,
        tenant_id=tenant.id,
        tenant_code=tenant.tenant_code,
        tenant_name=tenant.name,
        email=user.email,
        full_name=user.full_name,
        roles=sorted(set(roles)),
        permissions=sorted(perms),
        approval_policy=tenant.approval_policy,
    )
