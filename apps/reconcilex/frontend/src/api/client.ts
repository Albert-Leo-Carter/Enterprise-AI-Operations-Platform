import axios from 'axios'

export const apiClient = axios.create({
  baseURL: '/api/v1',
  timeout: 60000,
})

apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem('reconcilex_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

apiClient.interceptors.response.use(
  (resp) => resp,
  (err) => {
    if (axios.isAxiosError(err) && err.response?.status === 401 && !err.config?.url?.includes('/auth/login')) {
      localStorage.removeItem('reconcilex_token')
      if (typeof window !== 'undefined' && window.location.pathname !== '/login') {
        window.location.href = '/login'
      }
    }
    return Promise.reject(err)
  }
)

const pendingIdempotencyKeys = new Map<string, string>()

export function createIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `idem_${Date.now()}_${Math.random().toString(36).slice(2, 12)}`
}

/**
 * Return a stable Idempotency-Key for a logical write operation scope so retries/double-clicks
 * reuse the exact same key until the request succeeds and clears the scope (RX2-06).
 */
export function getOrCreateScopedIdempotencyKey(scopeKey: string): string {
  const existing = pendingIdempotencyKeys.get(scopeKey)
  if (existing) return existing
  const fresh = createIdempotencyKey()
  pendingIdempotencyKeys.set(scopeKey, fresh)
  return fresh
}

export function clearScopedIdempotencyKey(scopeKey: string): void {
  pendingIdempotencyKeys.delete(scopeKey)
}

export function extractErrorMessage(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const data = err.response?.data as { message?: string; detail?: string } | undefined
    return data?.message || data?.detail || err.message || '请求失败'
  }
  return err instanceof Error ? err.message : '未知错误'
}
