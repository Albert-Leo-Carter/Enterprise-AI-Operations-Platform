import { apiClient } from './client'
import type { ApiResponse, TenantUserSummary } from '@/types/api'

export async function listUsersApi(): Promise<TenantUserSummary[]> {
  const { data } = await apiClient.get<ApiResponse<TenantUserSummary[]>>('/auth/users')
  return data.data
}

export async function createUserApi(payload: {
  email: string
  full_name: string
  password: string
  role_codes: string[]
}): Promise<TenantUserSummary> {
  const { data } = await apiClient.post<ApiResponse<TenantUserSummary>>('/auth/users', payload)
  return data.data
}

export async function updateUserApi(
  userId: string,
  payload: {
    full_name?: string
    is_active?: boolean
    role_codes?: string[]
    password?: string
  }
): Promise<TenantUserSummary> {
  const { data } = await apiClient.patch<ApiResponse<TenantUserSummary>>(`/auth/users/${userId}`, payload)
  return data.data
}

export async function updateApprovalPolicyApi(payload: {
  low_risk_threshold: string
  high_risk_threshold: string
}): Promise<Record<string, string>> {
  const { data } = await apiClient.put<ApiResponse<Record<string, string>>>(
    '/tenants/me/approval-policy',
    payload
  )
  return data.data
}
