"""Request and response schemas for Auth, Tenant, Organization, User, RBAC, SoD, Audit, and Internal AuthZ."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from app.schemas.common import PaginatedData
from pydantic import BaseModel, Field


# --- Auth & Sessions ---
class LoginRequest(BaseModel):
    tenant_code: str = Field(..., min_length=2, max_length=64)
    identifier: str = Field(..., min_length=2, max_length=255, description="Email or username")
    password: str = Field(..., min_length=6, max_length=128)
    app_code: str | None = Field(default=None, max_length=64)
    device_info: str | None = Field(default=None, max_length=255)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=32, max_length=256)
    app_code: str | None = Field(default=None, max_length=64)


class SwitchTenantRequest(BaseModel):
    target_tenant_code: str = Field(..., min_length=2, max_length=64)
    app_code: str | None = Field(default=None, max_length=64)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=6, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class UserOrgBindingSummary(BaseModel):
    org_unit_id: UUID
    org_code: str
    org_name: str
    org_path: str
    is_primary: bool
    position_title: str | None = None


class UserRoleBindingSummary(BaseModel):
    role_id: UUID
    role_code: str
    role_name: str
    app_code: str | None = None
    org_unit_id: UUID | None = None
    data_scope: str
    expires_at: datetime | None = None


class TenantMembershipBrief(BaseModel):
    tenant_id: UUID
    tenant_code: str
    tenant_name: str
    tenant_type: str
    status: str
    can_switch: bool = False


class IAMUserProfile(BaseModel):
    user_id: UUID
    tenant_id: UUID
    tenant_code: str
    tenant_name: str
    tenant_type: str
    parent_tenant_id: UUID | None = None
    hq_tenant_id: UUID | None = None
    is_hq_supervisory_session: bool = False
    email: str
    username: str | None = None
    display_name: str
    identity_type: str
    must_change_password: bool
    primary_org_id: UUID | None = None
    orgs: list[UserOrgBindingSummary] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    enabled_apps: list[str] = Field(default_factory=list)
    available_tenants: list[TenantMembershipBrief] = Field(default_factory=list)


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_expires_in: int
    session_id: UUID
    profile: IAMUserProfile


class SessionSummary(BaseModel):
    session_id: UUID
    token_family_id: UUID
    status: str
    device_info: str | None = None
    client_ip: str | None = None
    created_at: datetime
    expires_at: datetime
    is_current: bool = False


# --- Tenants & Applications ---
class CreateTenantRequest(BaseModel):
    tenant_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    tenant_name: str = Field(..., min_length=2, max_length=128)
    tenant_type: str = Field(default="SUBSIDIARY", pattern=r"^(GROUP_HQ|SUBSIDIARY)$")
    parent_tenant_id: UUID | None = None
    admin_email: str = Field(..., min_length=3, max_length=255)
    admin_name: str = Field(..., min_length=1, max_length=100)
    admin_password: str = Field(..., min_length=8, max_length=128)
    enabled_app_codes: list[str] = Field(default_factory=lambda: ["eaop_iam", "reconcilex"])
    status: str = Field(default="ACTIVE", pattern=r"^(PENDING_REVIEW|ACTIVE)$")


class UpdateTenantStatusRequest(BaseModel):
    status: str = Field(..., pattern=r"^(PENDING_REVIEW|ACTIVE|SUSPENDED|ARCHIVED)$")


class UpdateTenantSelfRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    security_policy: dict[str, Any] | None = None


class ToggleTenantAppRequest(BaseModel):
    status: str = Field(..., pattern=r"^(ACTIVE|SUSPENDED)$")
    app_config: dict[str, Any] | None = None


class TenantSummary(BaseModel):
    id: UUID
    tenant_code: str
    name: str
    tenant_type: str
    parent_tenant_id: UUID | None = None
    status: str
    is_system_tenant: bool
    security_policy: dict[str, Any]
    enabled_apps: list[str] = Field(default_factory=list)
    created_at: datetime


class SubsidiaryOverviewItem(BaseModel):
    id: UUID
    tenant_code: str
    name: str
    status: str
    enabled_apps: list[str] = Field(default_factory=list)
    user_count: int = 0
    active_user_count: int = 0
    org_count: int = 0
    pending_personnel_changes: int = 0
    created_at: datetime


class CreateApplicationRequest(BaseModel):
    app_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(..., min_length=2, max_length=128)
    description: str | None = None
    client_type: str = Field(default="FIRST_PARTY", pattern=r"^(FIRST_PARTY|EXTERNAL)$")
    callback_urls: list[str] = Field(default_factory=list)


class ApplicationSummary(BaseModel):
    id: UUID
    app_code: str
    name: str
    description: str | None = None
    client_type: str
    callback_urls: list[str]
    status: str
    created_at: datetime


class PermissionSpec(BaseModel):
    code: str = Field(..., min_length=5, max_length=128, pattern=r"^[a-z0-9_]+:[a-z0-9_]+:[a-z0-9_]+$")
    name: str = Field(..., min_length=1, max_length=128)
    description: str | None = None
    is_sensitive: bool = False


class SyncPermissionsRequest(BaseModel):
    permissions: list[PermissionSpec] = Field(..., min_length=1)


# --- Organization Tree ---
class CreateOrgUnitRequest(BaseModel):
    parent_id: UUID | None = None
    org_code: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(..., min_length=1, max_length=128)
    org_type: str = Field(
        default="DEPARTMENT",
        pattern=r"^(GROUP|SUBSIDIARY|LEGAL_ENTITY|DEPARTMENT|COST_CENTER)$",
    )
    sort_order: int = 0
    leader_user_id: UUID | None = None


class UpdateOrgUnitRequest(BaseModel):
    parent_id: UUID | None = None
    move_to_root: bool = False
    name: str | None = Field(default=None, min_length=1, max_length=128)
    org_type: str | None = Field(
        default=None,
        pattern=r"^(GROUP|SUBSIDIARY|LEGAL_ENTITY|DEPARTMENT|COST_CENTER)$",
    )
    sort_order: int | None = None
    leader_user_id: UUID | None = None
    status: str | None = Field(default=None, pattern=r"^(ACTIVE|ARCHIVED)$")


class OrgUnitNode(BaseModel):
    id: UUID
    parent_id: UUID | None = None
    org_code: str
    name: str
    org_type: str
    org_path: str
    depth: int
    sort_order: int
    leader_user_id: UUID | None = None
    status: str
    children: list[OrgUnitNode] = Field(default_factory=list)


OrgUnitNode.model_rebuild()


# --- Users ---
class OrgAssignmentInput(BaseModel):
    org_unit_id: UUID
    is_primary: bool = False
    position_title: str | None = Field(default=None, max_length=64)


class RoleBindingInput(BaseModel):
    role_code: str = Field(..., min_length=2, max_length=64)
    org_unit_id: UUID | None = None
    data_scope: str = Field(
        default="ALL_TENANT",
        pattern=r"^(ALL_TENANT|ORG_AND_CHILDREN|ORG_ONLY|SELF_ONLY)$",
    )
    expires_at: datetime | None = None


class CreateUserRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    username: str | None = Field(default=None, min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    display_name: str = Field(..., min_length=1, max_length=100)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    employee_no: str | None = Field(default=None, max_length=64)
    orgs: list[OrgAssignmentInput] = Field(default_factory=list)
    role_bindings: list[RoleBindingInput] = Field(..., min_length=1)


class UpdateUserRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    employee_no: str | None = Field(default=None, max_length=64)
    membership_status: str | None = Field(default=None, pattern=r"^(ACTIVE|SUSPENDED|REMOVED)$")


class ReplaceUserOrgsRequest(BaseModel):
    orgs: list[OrgAssignmentInput]


class ReplaceUserRolesRequest(BaseModel):
    role_bindings: list[RoleBindingInput] = Field(..., min_length=1)


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)
    must_change_password: bool = True


class UserSummary(BaseModel):
    id: UUID
    email: str
    username: str | None = None
    display_name: str
    identity_type: str
    user_status: str
    membership_status: str
    employee_no: str | None = None
    home_tenant_id: UUID | None = None
    orgs: list[UserOrgBindingSummary] = Field(default_factory=list)
    role_bindings: list[UserRoleBindingSummary] = Field(default_factory=list)
    last_login_at: datetime | None = None
    created_at: datetime


class UserListPage(PaginatedData[UserSummary]):
    active_total: int = 0


# --- RBAC & SoD ---
class PermissionSummary(BaseModel):
    id: UUID
    app_code: str
    code: str
    resource: str
    action: str
    name: str
    description: str | None = None
    is_sensitive: bool
    status: str


class CreateRoleRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=64, pattern=r"^[A-Z0-9_]+$")
    name: str = Field(..., min_length=1, max_length=128)
    description: str | None = None
    app_code: str | None = Field(default=None, max_length=64)
    permission_codes: list[str] = Field(default_factory=list)


class UpdateRoleRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    status: str | None = Field(default=None, pattern=r"^(ACTIVE|DISABLED)$")


class ReplaceRolePermissionsRequest(BaseModel):
    permission_codes: list[str]


class RoleSummary(BaseModel):
    id: UUID
    code: str
    name: str
    description: str | None = None
    role_scope: str
    app_code: str | None = None
    is_system: bool
    is_human_assignable: bool
    status: str
    permissions: list[str] = Field(default_factory=list)


class CreateSodPolicyRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    rule_type: str = Field(..., pattern=r"^(MUTUALLY_EXCLUSIVE_ROLES|MUTUALLY_EXCLUSIVE_PERMS)$")
    left_code: str = Field(..., min_length=2, max_length=128)
    right_code: str = Field(..., min_length=2, max_length=128)
    enforcement: str = Field(default="BLOCK", pattern=r"^(BLOCK|WARN)$")


class SodPolicySummary(BaseModel):
    id: UUID
    name: str
    rule_type: str
    left_code: str
    right_code: str
    enforcement: str
    is_active: bool
    created_at: datetime


# --- Audit & Login Logs ---
class LoginLogSummary(BaseModel):
    id: UUID
    tenant_id: UUID
    user_id: UUID | None = None
    login_identifier: str
    event_type: str
    failure_reason: str | None = None
    session_id: UUID | None = None
    client_ip: str | None = None
    user_agent: str | None = None
    trace_id: str
    created_at: datetime


class AuditLogSummary(BaseModel):
    id: UUID
    tenant_id: UUID
    actor_type: str
    actor_id: str
    action: str
    resource_type: str
    resource_id: UUID | None = None
    before_state: dict[str, Any] | None = None
    after_state: dict[str, Any] | None = None
    trace_id: str
    client_ip: str | None = None
    created_at: datetime


# --- Internal Service AuthZ ---
class InternalAuthzCheckRequest(BaseModel):
    tenant_id: UUID
    user_id: UUID
    app_code: str = Field(..., min_length=2, max_length=64)
    permission: str = Field(..., min_length=5, max_length=128)
    target_org_path: str | None = None
    target_owner_user_id: UUID | None = None


class InternalAuthzCheckResponse(BaseModel):
    allowed: bool
    reason: str
    roles: list[str] = Field(default_factory=list)
    data_scopes: list[str] = Field(default_factory=list)


class EffectiveAuthzResponse(BaseModel):
    tenant_id: UUID
    user_id: UUID
    app_code: str
    email: str
    display_name: str
    token_version: int
    authz_version: int
    primary_org_id: UUID | None = None
    primary_org_path: str | None = None
    roles: list[str]
    permissions: list[str]
    pver: str
    role_scopes: list[dict[str, Any]] = Field(default_factory=list)


# --- Group HQ <-> Subsidiary Personnel Change Requests ---
class CreatePersonnelChangeRequest(BaseModel):
    target_user_id: UUID
    change_type: str = Field(
        ...,
        pattern=r"^(PROMOTE_TO_HQ|DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY|TRANSFER_BETWEEN_SUBSIDIARIES|ROLE_CHANGE_REQUEST)$",
    )
    target_tenant_code: str | None = Field(
        default=None,
        min_length=2,
        max_length=64,
        description="Required for DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY and TRANSFER_BETWEEN_SUBSIDIARIES; auto-resolved to parent HQ for PROMOTE_TO_HQ",
    )
    target_org_unit_id: UUID | None = None
    target_role_codes: list[str] = Field(..., min_length=1)
    revoke_source_membership: bool = True
    reason: str = Field(..., min_length=4, max_length=1000)


class ReviewPersonnelChangeRequest(BaseModel):
    decision: str = Field(..., pattern=r"^(APPROVE|REJECT)$")
    comment: str | None = Field(default=None, max_length=1000)
    override_target_role_codes: list[str] | None = None
    override_target_org_unit_id: UUID | None = None


class PersonnelChangeSummary(BaseModel):
    id: UUID
    hq_tenant_id: UUID
    source_tenant_id: UUID
    source_tenant_code: str
    target_tenant_id: UUID
    target_tenant_code: str
    target_user_id: UUID
    target_user_email: str
    target_user_name: str
    change_type: str
    status: str
    revoke_source_membership: bool
    target_org_unit_id: UUID | None = None
    target_role_codes: list[str]
    reason: str
    requested_by: UUID
    requester_name: str = ""
    requested_from_tenant_id: UUID
    reviewed_by: UUID | None = None
    reviewer_name: str | None = None
    review_comment: str | None = None
    reviewed_at: datetime | None = None
    executed_at: datetime | None = None
    execution_summary: dict[str, Any] | None = None
    created_at: datetime
