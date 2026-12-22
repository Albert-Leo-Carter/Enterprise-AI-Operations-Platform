import { httpClient } from './client'
import type {
  ApiResponse,
  ApplicationSummary,
  AuditLogSummary,
  IAMUserProfile,
  LoginLogSummary,
  OrgMemberItem,
  OrgUnitNode,
  PaginatedData,
  PermissionSummary,
  PersonnelChangeSummary,
  PersonnelChangeType,
  RoleSummary,
  SessionSummary,
  SodPolicySummary,
  SubsidiaryOverviewItem,
  TenantSummary,
  TokenPairResponse,
  UserSummary,
} from '@/types/iam'

// --- Auth & Sessions ---
export async function loginApi(payload: {
  tenant_code: string
  identifier: string
  password: string
  app_code?: string
}): Promise<TokenPairResponse> {
  const { data } = await httpClient.post<ApiResponse<TokenPairResponse>>('/api/v1/auth/login', payload)
  return data.data
}

export async function logoutApi(): Promise<void> {
  await httpClient.post('/api/v1/auth/logout')
}

export async function logoutAllApi(): Promise<{ revoked_sessions: number; token_version: number }> {
  const { data } = await httpClient.post<ApiResponse<{ revoked_sessions: number; token_version: number }>>(
    '/api/v1/auth/logout-all'
  )
  return data.data
}

export async function fetchMeApi(): Promise<IAMUserProfile> {
  const { data } = await httpClient.get<ApiResponse<IAMUserProfile>>('/api/v1/auth/me')
  return data.data
}

export async function switchTenantApi(target_tenant_code: string): Promise<TokenPairResponse> {
  const { data } = await httpClient.post<ApiResponse<TokenPairResponse>>('/api/v1/auth/switch-tenant', {
    target_tenant_code,
  })
  return data.data
}

export async function changeOwnPasswordApi(old_password: string, new_password: string): Promise<void> {
  await httpClient.put('/api/v1/auth/me/password', { old_password, new_password })
}

export async function listOwnSessionsApi(): Promise<SessionSummary[]> {
  const { data } = await httpClient.get<ApiResponse<SessionSummary[]>>('/api/v1/auth/me/sessions')
  return data.data
}

export async function revokeOwnSessionApi(sid: string): Promise<void> {
  await httpClient.delete(`/api/v1/auth/me/sessions/${sid}`)
}

// --- Tenants, Subsidiaries & Applications ---
export async function listTenantsApi(params?: { status?: string; page?: number; page_size?: number }): Promise<PaginatedData<TenantSummary>> {
  const { data } = await httpClient.get<ApiResponse<PaginatedData<TenantSummary>>>('/api/v1/tenants', { params })
  return data.data
}

export async function createTenantApi(payload: {
  tenant_code: string
  tenant_name: string
  tenant_type: 'GROUP_HQ' | 'SUBSIDIARY'
  parent_tenant_id?: string | null
  admin_email: string
  admin_name: string
  admin_password: string
  enabled_app_codes: string[]
}): Promise<TenantSummary> {
  const { data } = await httpClient.post<ApiResponse<TenantSummary>>('/api/v1/tenants', payload)
  return data.data
}

export async function updateTenantStatusApi(tenantId: string, status: string): Promise<TenantSummary> {
  const { data } = await httpClient.patch<ApiResponse<TenantSummary>>(`/api/v1/tenants/${tenantId}/status`, { status })
  return data.data
}

export async function listSubsidiariesApi(): Promise<SubsidiaryOverviewItem[]> {
  const { data } = await httpClient.get<ApiResponse<SubsidiaryOverviewItem[]>>('/api/v1/tenants/subsidiaries')
  return data.data
}

export async function getCurrentTenantApi(): Promise<TenantSummary> {
  const { data } = await httpClient.get<ApiResponse<TenantSummary>>('/api/v1/tenants/me')
  return data.data
}

export async function updateCurrentTenantApi(payload: {
  name?: string
  security_policy?: Record<string, unknown>
}): Promise<TenantSummary> {
  const { data } = await httpClient.patch<ApiResponse<TenantSummary>>('/api/v1/tenants/me', payload)
  return data.data
}

export async function listApplicationsApi(): Promise<ApplicationSummary[]> {
  const { data } = await httpClient.get<ApiResponse<ApplicationSummary[]>>('/api/v1/applications')
  return data.data
}

export async function createApplicationApi(payload: {
  app_code: string
  name: string
  description?: string
  client_type: 'FIRST_PARTY' | 'EXTERNAL'
}): Promise<ApplicationSummary> {
  const { data } = await httpClient.post<ApiResponse<ApplicationSummary>>('/api/v1/applications', payload)
  return data.data
}

export async function rotateSigningKeyApi(grace_minutes = 120): Promise<{ active_kid: string; algorithm: string }> {
  const { data } = await httpClient.post<ApiResponse<{ active_kid: string; algorithm: string }>>(
    '/api/v1/signing-keys/rotate',
    null,
    { params: { grace_minutes } }
  )
  return data.data
}

export async function fetchJwksApi(): Promise<{ keys: Array<Record<string, unknown>> }> {
  const { data } = await httpClient.get<{ keys: Array<Record<string, unknown>> }>('/.well-known/jwks.json')
  return data
}

// --- Organization Tree ---
export async function getOrgTreeApi(include_archived = false): Promise<OrgUnitNode[]> {
  const { data } = await httpClient.get<ApiResponse<OrgUnitNode[]>>('/api/v1/orgs/tree', {
    params: { include_archived },
  })
  return data.data
}

export async function createOrgApi(payload: {
  parent_id?: string | null
  org_code: string
  name: string
  org_type: string
  sort_order?: number
  leader_user_id?: string | null
}): Promise<OrgUnitNode> {
  const { data } = await httpClient.post<ApiResponse<OrgUnitNode>>('/api/v1/orgs', payload)
  return data.data
}

export async function updateOrgApi(
  orgId: string,
  payload: {
    parent_id?: string | null
    move_to_root?: boolean
    name?: string
    org_type?: string
    sort_order?: number
    leader_user_id?: string | null
    status?: string
  }
): Promise<OrgUnitNode> {
  const { data } = await httpClient.patch<ApiResponse<OrgUnitNode>>(`/api/v1/orgs/${orgId}`, payload)
  return data.data
}

export async function archiveOrgApi(orgId: string): Promise<void> {
  await httpClient.delete(`/api/v1/orgs/${orgId}`)
}

export async function listOrgMembersApi(orgId: string, include_children = true): Promise<OrgMemberItem[]> {
  const { data } = await httpClient.get<ApiResponse<OrgMemberItem[]>>(`/api/v1/orgs/${orgId}/members`, {
    params: { include_children },
  })
  return data.data
}

// --- Tenant Users ---
export async function listUsersApi(params?: {
  keyword?: string
  org_unit_id?: string
  page?: number
  page_size?: number
}): Promise<PaginatedData<UserSummary>> {
  const { data } = await httpClient.get<ApiResponse<PaginatedData<UserSummary>>>('/api/v1/users', { params })
  return data.data
}

export async function createUserApi(payload: {
  email: string
  username?: string | null
  display_name: string
  password: string
  employee_no?: string | null
  orgs: Array<{ org_unit_id: string; is_primary: boolean; position_title?: string | null }>
  role_bindings: Array<{ role_code: string; org_unit_id?: string | null; data_scope: string; expires_at?: string | null }>
}): Promise<UserSummary> {
  const { data } = await httpClient.post<ApiResponse<UserSummary>>('/api/v1/users', payload)
  return data.data
}

export async function updateUserApi(
  userId: string,
  payload: { display_name?: string; employee_no?: string | null; membership_status?: string }
): Promise<UserSummary> {
  const { data } = await httpClient.patch<ApiResponse<UserSummary>>(`/api/v1/users/${userId}`, payload)
  return data.data
}

export async function replaceUserOrgsApi(
  userId: string,
  orgs: Array<{ org_unit_id: string; is_primary: boolean; position_title?: string | null }>
): Promise<UserSummary> {
  const { data } = await httpClient.put<ApiResponse<UserSummary>>(`/api/v1/users/${userId}/orgs`, { orgs })
  return data.data
}

export async function replaceUserRolesApi(
  userId: string,
  role_bindings: Array<{ role_code: string; org_unit_id?: string | null; data_scope: string; expires_at?: string | null }>
): Promise<UserSummary> {
  const { data } = await httpClient.put<ApiResponse<UserSummary>>(`/api/v1/users/${userId}/roles`, { role_bindings })
  return data.data
}

export async function resetUserPasswordApi(userId: string, new_password: string, must_change_password = true): Promise<void> {
  await httpClient.post(`/api/v1/users/${userId}/reset-password`, { new_password, must_change_password })
}

export async function revokeUserSessionsApi(userId: string): Promise<{ revoked_sessions: number }> {
  const { data } = await httpClient.post<ApiResponse<{ revoked_sessions: number }>>(
    `/api/v1/users/${userId}/revoke-sessions`
  )
  return data.data
}

// --- RBAC & SoD ---
export async function listPermissionsApi(app_code?: string): Promise<PermissionSummary[]> {
  const { data } = await httpClient.get<ApiResponse<PermissionSummary[]>>('/api/v1/permissions', {
    params: app_code ? { app_code } : undefined,
  })
  return data.data
}

export async function listRolesApi(): Promise<RoleSummary[]> {
  const { data } = await httpClient.get<ApiResponse<RoleSummary[]>>('/api/v1/roles')
  return data.data
}

export async function createRoleApi(payload: {
  code: string
  name: string
  description?: string
  app_code?: string | null
  permission_codes: string[]
}): Promise<RoleSummary> {
  const { data } = await httpClient.post<ApiResponse<RoleSummary>>('/api/v1/roles', payload)
  return data.data
}

export async function updateRoleApi(
  roleId: string,
  payload: { name?: string; description?: string; status?: string }
): Promise<RoleSummary> {
  const { data } = await httpClient.patch<ApiResponse<RoleSummary>>(`/api/v1/roles/${roleId}`, payload)
  return data.data
}

export async function deleteRoleApi(roleId: string): Promise<void> {
  await httpClient.delete(`/api/v1/roles/${roleId}`)
}

export async function replaceRolePermissionsApi(roleId: string, permission_codes: string[]): Promise<RoleSummary> {
  const { data } = await httpClient.put<ApiResponse<RoleSummary>>(`/api/v1/roles/${roleId}/permissions`, {
    permission_codes,
  })
  return data.data
}

export async function listSodPoliciesApi(): Promise<SodPolicySummary[]> {
  const { data } = await httpClient.get<ApiResponse<SodPolicySummary[]>>('/api/v1/sod-policies')
  return data.data
}

export async function createSodPolicyApi(payload: {
  name: string
  rule_type: 'MUTUALLY_EXCLUSIVE_ROLES' | 'MUTUALLY_EXCLUSIVE_PERMS'
  left_code: string
  right_code: string
  enforcement: 'BLOCK' | 'WARN'
}): Promise<SodPolicySummary> {
  const { data } = await httpClient.post<ApiResponse<SodPolicySummary>>('/api/v1/sod-policies', payload)
  return data.data
}

export async function deleteSodPolicyApi(policyId: string): Promise<void> {
  await httpClient.delete(`/api/v1/sod-policies/${policyId}`)
}

// --- Personnel Change Requests ---
export async function listPersonnelChangesApi(status?: string): Promise<PersonnelChangeSummary[]> {
  const { data } = await httpClient.get<ApiResponse<PersonnelChangeSummary[]>>('/api/v1/personnel-changes', {
    params: status ? { status } : undefined,
  })
  return data.data
}

export async function submitPersonnelChangeApi(payload: {
  target_user_id: string
  change_type: PersonnelChangeType
  target_tenant_code?: string | null
  target_org_unit_id?: string | null
  target_role_codes: string[]
  revoke_source_membership: boolean
  reason: string
}): Promise<PersonnelChangeSummary> {
  const { data } = await httpClient.post<ApiResponse<PersonnelChangeSummary>>('/api/v1/personnel-changes', payload)
  return data.data
}

export async function reviewPersonnelChangeApi(
  requestId: string,
  payload: {
    decision: 'APPROVE' | 'REJECT'
    comment?: string
    override_target_role_codes?: string[]
  }
): Promise<PersonnelChangeSummary> {
  const { data } = await httpClient.post<ApiResponse<PersonnelChangeSummary>>(
    `/api/v1/personnel-changes/${requestId}/review`,
    payload
  )
  return data.data
}

// --- Audit & Login Logs (strictly read-only) ---
export async function listLoginLogsApi(params?: {
  event_type?: string
  user_id?: string
  page?: number
  page_size?: number
}): Promise<PaginatedData<LoginLogSummary>> {
  const { data } = await httpClient.get<ApiResponse<PaginatedData<LoginLogSummary>>>('/api/v1/audit/login-logs', {
    params,
  })
  return data.data
}

export async function listAuditLogsApi(params?: {
  action?: string
  resource_type?: string
  page?: number
  page_size?: number
}): Promise<PaginatedData<AuditLogSummary>> {
  const { data } = await httpClient.get<ApiResponse<PaginatedData<AuditLogSummary>>>('/api/v1/audit/logs', {
    params,
  })
  return data.data
}
