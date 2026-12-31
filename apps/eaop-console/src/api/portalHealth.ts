import axios from 'axios'
import { PORTAL_HEALTH_BASE } from './client'

export type PortalServiceKey =
  | 'reconcilex'
  | 'supplychainx'
  | 'financex'
  | 'industrialx'
  | 'assetx'
  | 'modelgate'

export type PortalProbeStatus = 'ONLINE' | 'DEGRADED' | 'OFFLINE' | 'CHECKING'

export interface PortalHealthProbeResult {
  key: PortalServiceKey
  status: PortalProbeStatus
  http_status: number | null
  latency_ms: number | null
  service_name: string | null
  detail: string
  checked_at: string
}

export const PORTAL_HEALTH_TARGETS: readonly PortalServiceKey[] = [
  'reconcilex',
  'supplychainx',
  'financex',
  'industrialx',
  'assetx',
  'modelgate',
] as const

const portalProbeHttp = axios.create({
  baseURL: PORTAL_HEALTH_BASE,
  timeout: 3500,
  headers: {
    Accept: 'application/json',
  },
})

function summarizeChecks(payload: Record<string, unknown>): string {
  const checks = payload.checks
  if (checks && typeof checks === 'object' && !Array.isArray(checks)) {
    const entries = Object.entries(checks as Record<string, unknown>)
      .map(([k, v]) => `${k}=${String(v)}`)
      .join(' · ')
    if (entries) return entries
  }
  const parts: string[] = []
  if (typeof payload.database === 'string') parts.push(`db=${payload.database}`)
  if (typeof payload.redis === 'string') parts.push(`redis=${payload.redis}`)
  if (typeof payload.upstream === 'string') parts.push(`upstream=${payload.upstream}`)
  if (typeof payload.circuit_breaker === 'string') parts.push(`cb=${payload.circuit_breaker}`)
  if (parts.length > 0) return parts.join(' · ')
  if (typeof payload.status === 'string') return `status=${payload.status}`
  return 'ready'
}

export async function probePortalServiceHealthApi(key: PortalServiceKey): Promise<PortalHealthProbeResult> {
  const started = typeof performance !== 'undefined' ? performance.now() : Date.now()
  const checkedAt = new Date().toISOString()
  try {
    const resp = await portalProbeHttp.get<Record<string, unknown>>(`/${key}`)
    const elapsed = Math.max(
      1,
      Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - started)
    )
    const body = resp.data && typeof resp.data === 'object' ? resp.data : {}
    const rawStatus = String(body.status ?? 'ready').toLowerCase()
    const isHealthy = rawStatus === 'ready' || rawStatus === 'ok' || rawStatus === 'healthy' || rawStatus === 'alive'
    return {
      key,
      status: isHealthy ? 'ONLINE' : 'DEGRADED',
      http_status: resp.status,
      latency_ms: elapsed,
      service_name: typeof body.service === 'string' ? body.service : null,
      detail: summarizeChecks(body),
      checked_at: checkedAt,
    }
  } catch (err) {
    const elapsed = Math.max(
      1,
      Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - started)
    )
    if (axios.isAxiosError(err) && err.response) {
      const body =
        err.response.data && typeof err.response.data === 'object'
          ? (err.response.data as Record<string, unknown>)
          : {}
      const detail =
        err.response.status === 503
          ? `HTTP 503 Not Ready (${summarizeChecks(body)})`
          : `HTTP ${err.response.status} 探活异常`
      return {
        key,
        status: err.response.status === 503 ? 'DEGRADED' : 'OFFLINE',
        http_status: err.response.status,
        latency_ms: elapsed,
        service_name: typeof body.service === 'string' ? body.service : null,
        detail,
        checked_at: checkedAt,
      }
    }
    return {
      key,
      status: 'OFFLINE',
      http_status: null,
      latency_ms: null,
      service_name: null,
      detail: '服务暂未启动或 /health/ready 探针不可达',
      checked_at: checkedAt,
    }
  }
}

export async function probeAllPortalServicesHealthApi(): Promise<Record<PortalServiceKey, PortalHealthProbeResult>> {
  const settled = await Promise.all(PORTAL_HEALTH_TARGETS.map((key) => probePortalServiceHealthApi(key)))
  const map = {} as Record<PortalServiceKey, PortalHealthProbeResult>
  for (const item of settled) {
    map[item.key] = item
  }
  return map
}
