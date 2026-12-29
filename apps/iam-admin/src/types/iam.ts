export interface ApiResponse<T> {
  code: string
  message: string
  data: T
  trace_id: string
}

export interface PaginatedData<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface UserListPage extends PaginatedData<UserSummary> {
  active_total?: number
}

export interface UserOrgBindingSummary {
  org_unit_id: string
  org_code: string
  org_name: string
  org_path: string
  is_primary: boolean
  position_title?: string | null
}

export interface UserRoleBindingSummary {
  role_id: string
  role_code: string
  role_name: string
  app_code?: string | null
  org_unit_id?: string | null
  data_scope: string
  expires_at?: string | null
}

export interface TenantMembershipBrief {
  tenant_id: string
  tenant_code: string
  tenant_name: string
  tenant_type: 'PLATFORM' | 'GROUP_HQ' | 'SUBSIDIARY' | string
  status: string
  can_switch: boolean
}

export interface IAMUserProfile {
  user_id: string
  tenant_id: string
  tenant_code: string
  tenant_name: string
  tenant_type: 'PLATFORM' | 'GROUP_HQ' | 'SUBSIDIARY' | string
  parent_tenant_id?: string | null
  hq_tenant_id?: string | null
  is_hq_supervisory_session: boolean
  email: string
  username?: string | null
  display_name: string
  identity_type: string
  must_change_password: boolean
  primary_org_id?: string | null
  orgs: UserOrgBindingSummary[]
  roles: string[]
  permissions: string[]
  enabled_apps: string[]
  available_tenants: TenantMembershipBrief[]
}

export interface TokenPairResponse {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
  refresh_expires_in: number
  session_id: string
  profile: IAMUserProfile
}

export interface SessionSummary {
  session_id: string
  token_family_id: string
  status: string
  device_info?: string | null
  client_ip?: string | null
  created_at: string
  expires_at: string
  is_current: boolean
}

export interface TenantSummary {
  id: string
  tenant_code: string
  name: string
  tenant_type: 'PLATFORM' | 'GROUP_HQ' | 'SUBSIDIARY' | string
  parent_tenant_id?: string | null
  status: string
  is_system_tenant: boolean
  security_policy: Record<string, unknown>
  enabled_apps: string[]
  created_at: string
}

export interface SubsidiaryOverviewItem {
  id: string
  tenant_code: string
  name: string
  status: string
  enabled_apps: string[]
  user_count: number
  active_user_count: number
  org_count: number
  pending_personnel_changes: number
  created_at: string
}

export interface ApplicationSummary {
  id: string
  app_code: string
  name: string
  description?: string | null
  client_type: string
  callback_urls: string[]
  status: string
  created_at: string
}

export interface OrgUnitNode {
  id: string
  parent_id?: string | null
  org_code: string
  name: string
  org_type: string
  org_path: string
  depth: number
  sort_order: number
  leader_user_id?: string | null
  status: string
  children: OrgUnitNode[]
}

export interface OrgMemberItem {
  user_id: string
  email: string
  display_name: string
  employee_no?: string | null
  membership_status: string
  org_unit_id: string
  org_name: string
  org_path: string
  is_primary: boolean
  position_title?: string | null
}

export interface UserSummary {
  id: string
  email: string
  username?: string | null
  display_name: string
  identity_type: string
  user_status: string
  membership_status: string
  employee_no?: string | null
  home_tenant_id?: string | null
  orgs: UserOrgBindingSummary[]
  role_bindings: UserRoleBindingSummary[]
  last_login_at?: string | null
  created_at: string
}

export interface PermissionSummary {
  id: string
  app_code: string
  code: string
  resource: string
  action: string
  name: string
  description?: string | null
  is_sensitive: boolean
  status: string
}

export interface RoleSummary {
  id: string
  code: string
  name: string
  description?: string | null
  role_scope: string
  app_code?: string | null
  is_system: boolean
  is_human_assignable: boolean
  status: string
  permissions: string[]
}

export interface SodPolicySummary {
  id: string
  name: string
  rule_type: 'MUTUALLY_EXCLUSIVE_ROLES' | 'MUTUALLY_EXCLUSIVE_PERMS' | string
  left_code: string
  right_code: string
  enforcement: 'BLOCK' | 'WARN' | string
  is_active: boolean
  created_at: string
}

export type PersonnelChangeType =
  | 'PROMOTE_TO_HQ'
  | 'DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY'
  | 'TRANSFER_BETWEEN_SUBSIDIARIES'
  | 'ROLE_CHANGE_REQUEST'

export interface PersonnelChangeSummary {
  id: string
  hq_tenant_id: string
  source_tenant_id: string
  source_tenant_code: string
  target_tenant_id: string
  target_tenant_code: string
  target_user_id: string
  target_user_email: string
  target_user_name: string
  change_type: PersonnelChangeType
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'CANCELLED' | string
  revoke_source_membership: boolean
  target_org_unit_id?: string | null
  target_role_codes: string[]
  reason: string
  requested_by: string
  requester_name: string
  requested_from_tenant_id: string
  reviewed_by?: string | null
  reviewer_name?: string | null
  review_comment?: string | null
  reviewed_at?: string | null
  executed_at?: string | null
  execution_summary?: Record<string, unknown> | null
  created_at: string
}

export interface LoginLogSummary {
  id: string
  tenant_id: string
  user_id?: string | null
  login_identifier: string
  event_type: string
  failure_reason?: string | null
  session_id?: string | null
  client_ip?: string | null
  user_agent?: string | null
  trace_id: string
  created_at: string
}

export interface AuditLogSummary {
  id: string
  tenant_id: string
  actor_type: string
  actor_id: string
  action: string
  resource_type: string
  resource_id?: string | null
  before_state?: Record<string, unknown> | null
  after_state?: Record<string, unknown> | null
  trace_id: string
  client_ip?: string | null
  created_at: string
}
