import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios'
import type { ApiResponse, TokenPairResponse } from '@/types/iam'

const STORAGE_ACCESS = 'eaop_console_access_token'
const STORAGE_REFRESH = 'eaop_console_refresh_token'

export const IAM_API_BASE = import.meta.env.VITE_IAM_API_BASE || '/iam-api'
export const AI_API_BASE = import.meta.env.VITE_AI_API_BASE || '/ai-api'
export const AGENT_API_BASE = import.meta.env.VITE_AGENT_API_BASE || '/agent-api'
export const ORCH_API_BASE = import.meta.env.VITE_ORCH_API_BASE || '/orch-api'
export const RAG_API_BASE = import.meta.env.VITE_RAG_API_BASE || '/rag-api'
export const OBS_API_BASE = import.meta.env.VITE_OBS_API_BASE || '/obs-api'
export const WF_API_BASE = import.meta.env.VITE_WF_API_BASE || '/wf-api'
export const DATA_API_BASE = import.meta.env.VITE_DATA_API_BASE || '/data-api'
export const TASKFLOW_API_BASE = import.meta.env.VITE_TASKFLOW_API_BASE || '/taskflow-api'
export const DATASYNC_API_BASE = import.meta.env.VITE_DATASYNC_API_BASE || '/datasync-api'
export const PORTAL_HEALTH_BASE = import.meta.env.VITE_PORTAL_HEALTH_BASE || '/portal-health'

function createTraceId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `eaop-${crypto.randomUUID().slice(0, 12)}`
  }
  return `eaop-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}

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

interface AuthLifecycleCallbacks {
  onExpired: () => void
  onRefreshed: (pair: TokenPairResponse) => void
}

let authCallbacks: AuthLifecycleCallbacks | null = null

export function registerAuthCallbacks(callbacks: AuthLifecycleCallbacks): void {
  authCallbacks = callbacks
}

export const iamHttpClient = axios.create({
  baseURL: IAM_API_BASE,
  timeout: 15000,
  headers: {
    'Content-Type': 'application/json',
  },
})

export const aiGatewayClient = axios.create({
  baseURL: AI_API_BASE,
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

export const agentEngineClient = axios.create({
  baseURL: AGENT_API_BASE,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

export const orchClient = axios.create({
  baseURL: ORCH_API_BASE,
  timeout: 90000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

export const ragClient = axios.create({
  baseURL: RAG_API_BASE,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

export const obsClient = axios.create({
  baseURL: OBS_API_BASE,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

export const wfClient = axios.create({
  baseURL: WF_API_BASE,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

export const dataClient = axios.create({
  baseURL: DATA_API_BASE,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

export const taskflowClient = axios.create({
  baseURL: TASKFLOW_API_BASE,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

export const datasyncClient = axios.create({
  baseURL: DATASYNC_API_BASE,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  },
})

// Single-flight promise prevents concurrent 401 refresh races from triggering Refresh Token reuse circuit breaker
let inflightRefresh: Promise<string | null> | null = null

export function resetInflightRefreshForTest(): void {
  inflightRefresh = null
}

async function performTokenRefresh(): Promise<string | null> {
  const refreshToken = getStoredRefreshToken()
  if (!refreshToken) return null
  try {
    const { data } = await axios.post<ApiResponse<TokenPairResponse>>(
      `${IAM_API_BASE}/api/v1/auth/refresh`,
      { refresh_token: refreshToken },
      {
        timeout: 10000,
        headers: {
          'Content-Type': 'application/json',
          'X-Trace-Id': createTraceId(),
        },
      }
    )
    const pair = data.data
    saveTokens(pair.access_token, pair.refresh_token)
    authCallbacks?.onRefreshed(pair)
    return pair.access_token
  } catch {
    clearTokens()
    authCallbacks?.onExpired()
    return null
  }
}

interface RetryableRequestConfig extends InternalAxiosRequestConfig {
  _authRetried?: boolean
  _netRetryCount?: number
}

function attachGatewayInterceptors(client: typeof iamHttpClient): void {
  client.interceptors.request.use((config: InternalAxiosRequestConfig) => {
    const token = getStoredAccessToken()
    if (token && !config.headers.Authorization) {
      config.headers.Authorization = `Bearer ${token}`
    }
    if (!config.headers['X-Trace-Id']) {
      config.headers['X-Trace-Id'] = createTraceId()
    }
    return config
  })

  client.interceptors.response.use(
    (response) => response,
    async (error: AxiosError<{ code?: string; message?: string; detail?: unknown }>) => {
      const original = error.config as RetryableRequestConfig | undefined
      const status = error.response?.status
      const url = original?.url || ''

      const isAuthEndpoint =
        url.includes('/api/v1/auth/login') ||
        url.includes('/api/v1/auth/refresh') ||
        url.includes('/api/v1/auth/logout')

      // 1. Safe single-flight Refresh Token rotation on 401
      if (status === 401 && original && !original._authRetried && !isAuthEndpoint) {
        original._authRetried = true
        if (!inflightRefresh) {
          inflightRefresh = performTokenRefresh().finally(() => {
            inflightRefresh = null
          })
        }
        const newToken = await inflightRefresh
        if (newToken) {
          original.headers.Authorization = `Bearer ${newToken}`
          return client(original)
        }
      }

      // 2. Bounded single retry for idempotent GET requests on transient network/503 error
      const method = (original?.method || 'get').toLowerCase()
      const isTransient = !error.response || status === 502 || status === 503 || status === 504
      if (original && method === 'get' && isTransient && (original._netRetryCount ?? 0) < 1) {
        original._netRetryCount = (original._netRetryCount ?? 0) + 1
        await new Promise((resolve) => setTimeout(resolve, 250))
        return client(original)
      }

      return Promise.reject(error)
    }
  )
}

attachGatewayInterceptors(iamHttpClient)
attachGatewayInterceptors(aiGatewayClient)
attachGatewayInterceptors(agentEngineClient)
attachGatewayInterceptors(orchClient)
attachGatewayInterceptors(ragClient)
attachGatewayInterceptors(obsClient)
attachGatewayInterceptors(wfClient)
attachGatewayInterceptors(dataClient)
attachGatewayInterceptors(taskflowClient)
attachGatewayInterceptors(datasyncClient)

export interface ParsedApiError {
  status: number | null
  code: string
  message: string
}

export function parseApiError(err: unknown, fallback = '请求失败，请检查网络或权限后重试'): ParsedApiError {
  if (axios.isAxiosError(err)) {
    const status = err.response?.status ?? null
    const payload = err.response?.data as
      | {
          code?: string
          error_code?: string
          message?: string
          error?: { code?: string; message?: string }
          detail?: unknown
        }
      | undefined
    if (payload?.error?.message) {
      const code = payload.error.code || (status ? `HTTP_${status}` : 'API_ERROR')
      return {
        status,
        code,
        message: `[${code}] ${payload.error.message}`,
      }
    }
    if (payload?.message) {
      const code = payload.code || payload.error_code || (status ? `HTTP_${status}` : 'API_ERROR')
      return {
        status,
        code,
        message: payload.code || payload.error_code ? `[${code}] ${payload.message}` : payload.message,
      }
    }
    if (Array.isArray(payload?.detail) && payload.detail.length > 0) {
      const first = payload.detail[0] as { msg?: string }
      return {
        status,
        code: 'VALIDATION_ERROR',
        message: first.msg || fallback,
      }
    }
    if (status === 403) {
      return { status, code: 'FORBIDDEN', message: '无权执行该操作或访问跨租户资源（后端已强制拦截）' }
    }
    if (status === 401) {
      return { status, code: 'UNAUTHORIZED', message: '认证已失效，请重新登录 EAOP 统一身份中心' }
    }
    if (!err.response) {
      return { status: null, code: 'NETWORK_ERROR', message: '服务暂不可达或请求超时，请检查网关连通性' }
    }
    return { status, code: `HTTP_${status}`, message: err.message || fallback }
  }
  if (err instanceof Error) {
    return { status: null, code: 'CLIENT_ERROR', message: err.message }
  }
  return { status: null, code: 'UNKNOWN_ERROR', message: fallback }
}

export function extractErrorMessage(err: unknown, fallback = '操作失败，请稍后重试'): string {
  return parseApiError(err, fallback).message
}
