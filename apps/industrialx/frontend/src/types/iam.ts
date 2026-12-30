export interface ApiResponse<T> {
  code: string
  message?: string
  data: T
  trace_id: string
}

export interface UserOrgBindingSummary {
  org_unit_id: string
  org_code: string
  org_name: string
  org_path: string
  is_primary: boolean
  position_title?: string | null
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
