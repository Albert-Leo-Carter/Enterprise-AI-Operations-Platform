import { IAM_APP_CODE, iamHttpClient } from './client'
import type { ApiResponse, IAMUserProfile, TokenPairResponse } from '@/types/iam'

export async function loginApi(payload: {
  tenant_code: string
  identifier: string
  password: string
  app_code?: string
}): Promise<TokenPairResponse> {
  const { data } = await iamHttpClient.post<ApiResponse<TokenPairResponse>>('/api/v1/auth/login', {
    ...payload,
    app_code: payload.app_code || IAM_APP_CODE,
  })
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
