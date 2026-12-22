import { iamHttpClient } from './client'
import type {
  ApiResponse,
  AuditLogSummary,
  IAMHealthStatus,
  IAMUserProfile,
  JwksKeyInfo,
  LoginLogSummary,
  OrgUnitNode,
  PaginatedData,
  PersonnelChangeSummary,
  SubsidiaryOverviewItem,
  TenantSummary,
  TokenPairResponse,
  UserSummary,
} from '@/types/iam'

export async function loginApi(payload: {
  tenant_code: string
  identifier: string
  password: string
  app_code?: string
}): Promise<TokenPairResponse> {
  const { data } = await iamHttpClient.post<ApiResponse<TokenPairResponse>>('/api/v1/auth/login', payload)
  return data.data
}

export async function logoutApi(): Promise<void> {
  await iamHttpClient.post('/api/v1/auth/logout')
}

export async function fetchMeApi(): Promise<IAMUserProfile> {
  const { data } = await iamHttpClient.get<ApiResponse<IAMUserProfile>>('/api/v1/auth/me')
  return data.data
}

export async function switchTenantApi(target_tenant_code: string): Promise<TokenPairResponse> {
  const { data } = await iamHttpClient.post<ApiResponse<TokenPairResponse>>('/api/v1/auth/switch-tenant', {
    target_tenant_code,
  })
  return data.data
}

export async function checkIamHealthApi(): Promise<IAMHealthStatus> {
  const { data } = await iamHttpClient.get<IAMHealthStatus>('/health/ready')
  return data
}

export async function fetchJwksApi(): Promise<{ keys: JwksKeyInfo[] }> {
  const { data } = await iamHttpClient.get<{ keys: JwksKeyInfo[] }>('/.well-known/jwks.json')
  return data
}

export async function getOrgTreeApi(include_archived = false): Promise<OrgUnitNode[]> {
  const { data } = await iamHttpClient.get<ApiResponse<OrgUnitNode[]>>('/api/v1/orgs/tree', {
    params: { include_archived },
  })
  return data.data
}

export async function listSubsidiariesApi(): Promise<SubsidiaryOverviewItem[]> {
  const { data } = await iamHttpClient.get<ApiResponse<SubsidiaryOverviewItem[]>>('/api/v1/tenants/subsidiaries')
  return data.data
}

export async function listTenantsApi(params?: {
  status?: string
  page?: number
  page_size?: number
}): Promise<PaginatedData<TenantSummary>> {
  const { data } = await iamHttpClient.get<ApiResponse<PaginatedData<TenantSummary>>>('/api/v1/tenants', { params })
  return data.data
}

export async function listUsersApi(params?: {
  keyword?: string
  page?: number
  page_size?: number
}): Promise<PaginatedData<UserSummary>> {
  const { data } = await iamHttpClient.get<ApiResponse<PaginatedData<UserSummary>>>('/api/v1/users', { params })
  return data.data
}

export async function listPersonnelChangesApi(status?: string): Promise<PersonnelChangeSummary[]> {
  const { data } = await iamHttpClient.get<ApiResponse<PersonnelChangeSummary[]>>('/api/v1/personnel-changes', {
    params: status ? { status } : undefined,
  })
  return data.data
}

export async function listLoginLogsApi(params?: {
  event_type?: string
  page?: number
  page_size?: number
}): Promise<PaginatedData<LoginLogSummary>> {
  const { data } = await iamHttpClient.get<ApiResponse<PaginatedData<LoginLogSummary>>>('/api/v1/audit/login-logs', {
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
  const { data } = await iamHttpClient.get<ApiResponse<PaginatedData<AuditLogSummary>>>('/api/v1/audit/logs', {
    params,
  })
  return data.data
}
