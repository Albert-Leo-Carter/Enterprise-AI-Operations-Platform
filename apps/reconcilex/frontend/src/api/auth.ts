import { apiClient } from './client'
import type { ApiResponse, RuntimeMode, TokenResponse, UserProfile } from '@/types/api'

export async function getRuntimeModeApi(): Promise<RuntimeMode> {
  const { data } = await apiClient.get<ApiResponse<RuntimeMode>>('/auth/runtime-mode')
  return data.data
}

export async function loginApi(payload: {
  tenant_code: string
  email: string
  password: string
}): Promise<TokenResponse> {
  const { data } = await apiClient.post<ApiResponse<TokenResponse>>('/auth/login', payload)
  return data.data
}

export async function logoutApi(): Promise<void> {
  await apiClient.post('/auth/logout')
}

export async function bootstrapTenantApi(payload: {
  tenant_code: string
  tenant_name: string
  admin_email: string
  admin_name: string
  admin_password: string
}): Promise<TokenResponse> {
  const { data } = await apiClient.post<ApiResponse<TokenResponse>>('/auth/bootstrap-tenant', payload)
  return data.data
}

export async function fetchMeApi(): Promise<UserProfile> {
  const { data } = await apiClient.get<ApiResponse<UserProfile>>('/auth/me')
  return data.data
}
