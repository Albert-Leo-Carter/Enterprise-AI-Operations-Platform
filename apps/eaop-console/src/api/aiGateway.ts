import { AI_API_BASE, aiGatewayClient, getStoredAccessToken } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  GatewayApiKey,
  GatewayCallLogsPage,
  GatewayChatInvokePayload,
  GatewayChatInvokeResult,
  GatewayHealthMonitorSnapshot,
  GatewayHealthReady,
  GatewayKeyAccessAudit,
  GatewayModel,
  GatewayModelCreatePayload,
  GatewayProvider,
  GatewayProviderCreatePayload,
  GatewayProviderHealthProbe,
  GatewayQuota,
  GatewayQuotaPayload,
  GatewayRoutingPolicy,
  GatewayRoutingPolicyPayload,
  GatewayStreamEventItem,
  GatewayUsageCostAnalytics,
  ModelPricingVersion,
} from '@/types/aiGateway'

export async function checkAiGatewayHealthApi(): Promise<GatewayHealthReady> {
  const { data } = await aiGatewayClient.get<GatewayHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

// 1. Providers
export async function listProvidersApi(): Promise<GatewayProvider[]> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayProvider[]>>('/api/v1/ai/providers')
  return data.data
}

export async function createProviderApi(payload: GatewayProviderCreatePayload): Promise<GatewayProvider> {
  const { data } = await aiGatewayClient.post<ApiResponse<GatewayProvider>>('/api/v1/ai/providers', payload)
  return data.data
}

export async function updateProviderStatusApi(
  providerId: string,
  status: 'ACTIVE' | 'DISABLED'
): Promise<GatewayProvider> {
  const { data } = await aiGatewayClient.patch<ApiResponse<GatewayProvider>>(`/api/v1/ai/providers/${providerId}`, {
    status,
  })
  return data.data
}

export async function healthCheckProviderApi(providerId: string): Promise<GatewayProviderHealthProbe> {
  const { data } = await aiGatewayClient.post<ApiResponse<GatewayProviderHealthProbe>>(
    `/api/v1/ai/providers/${providerId}/health-check`
  )
  return data.data
}

// 2. Models & Pricing Versions
export async function listModelsApi(modelType?: string): Promise<GatewayModel[]> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayModel[]>>('/api/v1/ai/models', {
    params: modelType ? { model_type: modelType } : undefined,
  })
  return data.data
}

export async function registerModelApi(payload: GatewayModelCreatePayload): Promise<GatewayModel> {
  const { data } = await aiGatewayClient.post<ApiResponse<GatewayModel>>('/api/v1/ai/models', payload)
  return data.data
}

export async function updateModelStatusApi(
  modelId: string,
  status: 'ACTIVE' | 'DISABLED' | 'MAINTENANCE'
): Promise<GatewayModel> {
  const { data } = await aiGatewayClient.patch<ApiResponse<GatewayModel>>(`/api/v1/ai/models/${modelId}`, { status })
  return data.data
}

export async function listPricingVersionsApi(modelId: string): Promise<ModelPricingVersion[]> {
  const { data } = await aiGatewayClient.get<ApiResponse<ModelPricingVersion[]>>(
    `/api/v1/ai/models/${modelId}/pricing-versions`
  )
  return data.data
}

export async function createPricingVersionApi(
  modelId: string,
  payload: {
    currency: string
    input_price_per_1m: string
    output_price_per_1m: string
    cached_input_price_per_1m: string
    effective_from?: string
  }
): Promise<ModelPricingVersion> {
  const { data } = await aiGatewayClient.post<ApiResponse<ModelPricingVersion>>(
    `/api/v1/ai/models/${modelId}/pricing-versions`,
    payload
  )
  return data.data
}

// 3. Routing Policies
export async function listRoutingPoliciesApi(): Promise<GatewayRoutingPolicy[]> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayRoutingPolicy[]>>('/api/v1/ai/routing-policies')
  return data.data
}

export async function upsertRoutingPolicyApi(payload: GatewayRoutingPolicyPayload): Promise<GatewayRoutingPolicy> {
  const { data } = await aiGatewayClient.post<ApiResponse<GatewayRoutingPolicy>>('/api/v1/ai/routing-policies', payload)
  return data.data
}

// 4. API Keys & Key Access Audits (Zero Plaintext Exposure)
export async function listApiKeysApi(providerId?: string): Promise<GatewayApiKey[]> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayApiKey[]>>('/api/v1/ai/api-keys', {
    params: providerId ? { provider_id: providerId } : undefined,
  })
  return data.data
}

export async function createOrRotateApiKeyApi(payload: {
  provider_id: string
  key_name: string
  api_key: string
}): Promise<GatewayApiKey> {
  const { data } = await aiGatewayClient.post<ApiResponse<GatewayApiKey>>('/api/v1/ai/api-keys', payload)
  return data.data
}

export async function rotateMasterEncryptionApi(): Promise<{
  reencrypted_keys: number
  active_encryption_key_id: string
}> {
  const { data } = await aiGatewayClient.post<
    ApiResponse<{ reencrypted_keys: number; active_encryption_key_id: string }>
  >('/api/v1/ai/api-keys/rotate-master')
  return data.data
}

export async function revokeApiKeyApi(apiKeyId: string): Promise<GatewayApiKey> {
  const { data } = await aiGatewayClient.post<ApiResponse<GatewayApiKey>>(`/api/v1/ai/api-keys/${apiKeyId}/revoke`)
  return data.data
}

export async function listKeyAccessAuditsApi(limit = 50): Promise<GatewayKeyAccessAudit[]> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayKeyAccessAudit[]>>('/api/v1/ai/key-audits', {
    params: { limit },
  })
  return data.data
}

// 5 & 6. Token & Multi-Currency Cost Analytics
export async function getUsageCostAnalyticsApi(days = 30): Promise<GatewayUsageCostAnalytics> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayUsageCostAnalytics>>('/api/v1/ai/analytics/usage-cost', {
    params: { days },
  })
  return data.data
}

// 7. Health Monitor
export async function getHealthMonitorApi(): Promise<GatewayHealthMonitorSnapshot> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayHealthMonitorSnapshot>>('/api/v1/ai/health-monitor')
  return data.data
}

// 8. Append-Only Call Logs
export async function listCallLogsApi(params?: {
  model_name?: string
  status?: string
  page?: number
  page_size?: number
}): Promise<GatewayCallLogsPage> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayCallLogsPage>>('/api/v1/ai/call-logs', { params })
  return data.data
}

// 9. Tenant / User / Model Quotas
export async function listQuotasApi(): Promise<GatewayQuota[]> {
  const { data } = await aiGatewayClient.get<ApiResponse<GatewayQuota[]>>('/api/v1/ai/quotas')
  return data.data
}

export async function upsertQuotaApi(payload: GatewayQuotaPayload): Promise<GatewayQuota> {
  const { data } = await aiGatewayClient.post<ApiResponse<GatewayQuota>>('/api/v1/ai/quotas', payload)
  return data.data
}

// Live Invocation (JSON + Unified 5-Event SSE Stream)
export async function invokeChatCompletionApi(payload: GatewayChatInvokePayload): Promise<GatewayChatInvokeResult> {
  const { data } = await aiGatewayClient.post<ApiResponse<GatewayChatInvokeResult>>('/api/v1/ai/chat/completions', {
    ...payload,
    stream: false,
  })
  return data.data
}

export async function streamChatCompletionSse(
  payload: GatewayChatInvokePayload,
  onEvent: (evt: GatewayStreamEventItem) => void,
  signal?: AbortSignal
): Promise<void> {
  const token = getStoredAccessToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    'X-EAOP-App-Id': 'eaop_console',
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const resp = await fetch(`${AI_API_BASE}/api/v1/ai/chat/completions`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ ...payload, stream: true }),
    signal,
  })
  if (!resp.ok) {
    let errText = `HTTP ${resp.status}`
    try {
      const parsed = (await resp.json()) as { code?: string; message?: string }
      if (parsed.message) {
        errText = parsed.code ? `[${parsed.code}] ${parsed.message}` : parsed.message
      }
    } catch {
      // Keep status message
    }
    throw new Error(errText)
  }

  const reader = resp.body?.getReader()
  if (!reader) {
    throw new Error('Browser response stream unavailable')
  }
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let currentEvent: GatewayStreamEventItem['event'] | null = null

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() ?? ''

    for (const rawLine of lines) {
      const line = rawLine.trim()
      if (!line) continue
      if (line.startsWith('event:')) {
        currentEvent = line.slice(6).trim() as GatewayStreamEventItem['event']
      } else if (line.startsWith('data:') && currentEvent) {
        try {
          const parsed = JSON.parse(line.slice(5).trim()) as Record<string, unknown>
          onEvent({ event: currentEvent, data: parsed })
        } catch {
          // Skip malformed chunk
        }
        currentEvent = null
      }
    }
  }
}
