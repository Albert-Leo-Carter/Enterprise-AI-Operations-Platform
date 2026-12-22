import axios, { AxiosError, InternalAxiosRequestConfig } from 'axios'
import type { ApiResponse, TokenPairResponse } from '@/types/iam'

const STORAGE_ACCESS = 'eaop_iam_access_token'
const STORAGE_REFRESH = 'eaop_iam_refresh_token'

export const API_BASE = import.meta.env.VITE_IAM_API_BASE || '/iam-api'

export const httpClient = axios.create({
  baseURL: API_BASE,
  timeout: 15000,
  headers: {
    'Content-Type': 'application/json',
  },
})

export function getStoredAccessToken(): string | null {
  return localStorage.getItem(STORAGE_ACCESS)
}

export function getStoredRefreshToken(): string | null {
  return localStorage.getItem(STORAGE_REFRESH)
}

export function saveTokens(accessToken: string, refreshToken: string): void {
  localStorage.setItem(STORAGE_ACCESS, accessToken)
  localStorage.setItem(STORAGE_REFRESH, refreshToken)
}

export function clearTokens(): void {
  localStorage.removeItem(STORAGE_ACCESS)
  localStorage.removeItem(STORAGE_REFRESH)
}

let onSessionExpired: (() => void) | null = null
let onTokensRefreshed: ((pair: TokenPairResponse) => void) | null = null

export function registerAuthCallbacks(callbacks: {
  onExpired: () => void
  onRefreshed: (pair: TokenPairResponse) => void
}): void {
  onSessionExpired = callbacks.onExpired
  onTokensRefreshed = callbacks.onRefreshed
}

// Single-flight promise to coalesce concurrent 401 refresh calls so one-time Refresh Token rotation never races
let inflightRefresh: Promise<string | null> | null = null

async function performTokenRefresh(): Promise<string | null> {
  const refreshToken = getStoredRefreshToken()
  if (!refreshToken) return null
  try {
    const { data } = await axios.post<ApiResponse<TokenPairResponse>>(
      `${API_BASE}/api/v1/auth/refresh`,
      { refresh_token: refreshToken },
      { timeout: 10000 }
    )
    const pair = data.data
    saveTokens(pair.access_token, pair.refresh_token)
    onTokensRefreshed?.(pair)
    return pair.access_token
  } catch {
    clearTokens()
    onSessionExpired?.()
    return null
  }
}

httpClient.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = getStoredAccessToken()
  if (token && !config.headers.Authorization) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

interface RetryableConfig extends InternalAxiosRequestConfig {
  _retried?: boolean
}

httpClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError<{ code?: string; message?: string; detail?: unknown }>) => {
    const original = error.config as RetryableConfig | undefined
    const status = error.response?.status
    const url = original?.url || ''

    const isAuthEndpoint =
      url.includes('/api/v1/auth/login') ||
      url.includes('/api/v1/auth/refresh') ||
      url.includes('/api/v1/auth/logout')

    if (status === 401 && original && !original._retried && !isAuthEndpoint) {
      original._retried = true
      if (!inflightRefresh) {
        inflightRefresh = performTokenRefresh().finally(() => {
          inflightRefresh = null
        })
      }
      const newToken = await inflightRefresh
      if (newToken) {
        original.headers.Authorization = `Bearer ${newToken}`
        return httpClient(original)
      }
    }
    return Promise.reject(error)
  }
)

export function extractErrorMessage(err: unknown, fallback = '操作失败，请稍后重试'): string {
  if (axios.isAxiosError(err)) {
    const payload = err.response?.data as { message?: string; code?: string; detail?: unknown } | undefined
    if (payload?.message) {
      return payload.code ? `[${payload.code}] ${payload.message}` : payload.message
    }
    if (Array.isArray(payload?.detail) && payload.detail.length > 0) {
      const first = payload.detail[0] as { msg?: string; loc?: string[] }
      return first.msg || fallback
    }
    return err.message || fallback
  }
  if (err instanceof Error) return err.message
  return fallback
}
