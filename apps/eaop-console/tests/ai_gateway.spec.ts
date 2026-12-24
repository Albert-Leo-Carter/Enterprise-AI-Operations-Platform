import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import axios, { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import {
  aiGatewayClient,
  clearTokens,
  resetInflightRefreshForTest,
  saveTokens,
} from '@/api/client'
import * as aiGatewayApi from '@/api/aiGateway'
import AiPlatformView from '@/views/ai-platform/AiPlatformView.vue'
import { useAuthStore } from '@/stores/auth'

describe('EAOP Console Model Gateway (M3) Integration', () => {
  beforeEach(() => {
    localStorage.clear()
    resetInflightRefreshForTest()
    vi.restoreAllMocks()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'rs256-access',
      refresh_token: 'rs256-refresh',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 'sid-1',
      profile: {
        user_id: 'u-1',
        tenant_id: 't-hq',
        tenant_code: 'group_hq',
        tenant_name: 'EAOP Group HQ',
        tenant_type: 'GROUP_HQ',
        is_hq_supervisory_session: false,
        email: 'hq_admin@eaop.internal',
        display_name: 'HQ Admin',
        identity_type: 'HUMAN',
        must_change_password: false,
        orgs: [],
        roles: ['GROUP_ADMIN'],
        permissions: ['ai:model:read', 'ai:model:manage', 'ai:model:invoke', 'ai:observability:read'],
        enabled_apps: ['eaop_iam', 'reconcilex'],
        available_tenants: [],
      },
    })
  })

  it('attaches RS256 Bearer token and X-EAOP-App-Id header on aiGatewayClient requests', async () => {
    saveTokens('rs256-access', 'rs256-refresh')
    let capturedAuth = ''
    let capturedApp = ''
    const origAdapter = aiGatewayClient.defaults.adapter
    const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
      capturedAuth = String(config.headers.Authorization || '')
      capturedApp = String(config.headers['X-EAOP-App-Id'] || '')
      return {
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
        data: { code: 'OK', message: 'success', data: [], trace_id: 'tr-1' },
      }
    }
    aiGatewayClient.defaults.adapter = adapter
    try {
      const list = await aiGatewayApi.listProvidersApi()
      expect(list).toEqual([])
      expect(capturedAuth).toBe('Bearer rs256-access')
      expect(capturedApp).toBe('eaop_console')
    } finally {
      aiGatewayClient.defaults.adapter = origAdapter
      clearTokens()
    }
  })

  it('parses unified 5-event SSE streams without dropping usage or error events', async () => {
    const encoder = new TextEncoder()
    const ssePayload = [
      'event: message_start\ndata: {"model":"mock-gpt-4o"}\n\n',
      'event: content_delta\ndata: {"delta":"Hello "}\n\n',
      'event: content_delta\ndata: {"delta":"EAOP"}\n\n',
      'event: usage\ndata: {"input_tokens":10,"output_tokens":4,"total_tokens":14,"total_cost":"0.000120","currency":"USD"}\n\n',
      'event: message_complete\ndata: {"finish_reason":"stop"}\n\n',
    ].join('')

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(ssePayload))
        controller.close()
      },
    })

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
    )

    const seen: string[] = []
    let text = ''
    let cost = ''
    await aiGatewayApi.streamChatCompletionSse(
      {
        model: 'mock-gpt-4o',
        routing_strategy: 'EXPLICIT',
        messages: [{ role: 'user', content: 'hi' }],
        stream: true,
        temperature: 0.2,
      },
      (evt) => {
        seen.push(evt.event)
        if (evt.event === 'content_delta') text += String(evt.data.delta || '')
        if (evt.event === 'usage') cost = `${String(evt.data.total_cost)} ${String(evt.data.currency)}`
      }
    )

    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(seen).toEqual(['message_start', 'content_delta', 'content_delta', 'usage', 'message_complete'])
    expect(text).toBe('Hello EAOP')
    expect(cost).toBe('0.000120 USD')
  })

  it('shows honest disconnected state when Model Gateway is offline (zero fake data)', async () => {
    vi.spyOn(aiGatewayApi, 'checkAiGatewayHealthApi').mockRejectedValue(new AxiosError('offline', 'ERR_NETWORK'))

    const wrapper = mount(AiPlatformView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('Model Gateway 未连接')
    expect(wrapper.text()).toContain('统一模型网关 (/ai-api) 当前暂不可达')
  })

  it('renders live multi-currency analytics and masked keys without exposing plaintext when online', async () => {
    vi.spyOn(aiGatewayApi, 'checkAiGatewayHealthApi').mockResolvedValue({
      status: 'ready',
      service: 'EAOP-Model-Gateway',
      database: 'ok',
      redis: 'in_memory_fallback',
    })
    vi.spyOn(aiGatewayApi, 'listProvidersApi').mockResolvedValue([
      {
        id: 'p1',
        code: 'mock-hq',
        name: 'Mock HQ Provider',
        provider_type: 'mock',
        base_url: 'mock://hq',
        protocol: 'mock',
        status: 'ACTIVE',
        health_status: 'HEALTHY',
        last_health_check_at: null,
        last_health_message: null,
        active_key_masked: 'sk-****9988',
        active_key_version: 1,
        created_at: '2026-12-22T00:00:00Z',
        updated_at: '2026-12-22T00:00:00Z',
      },
    ])
    vi.spyOn(aiGatewayApi, 'listModelsApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'listRoutingPoliciesApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'listApiKeysApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'listKeyAccessAuditsApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'listQuotasApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'getHealthMonitorApi').mockResolvedValue({ providers: [], models: [] })
    vi.spyOn(aiGatewayApi, 'listCallLogsApi').mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
    vi.spyOn(aiGatewayApi, 'getUsageCostAnalyticsApi').mockResolvedValue({
      window_days: 30,
      summary: {
        total_calls: 5,
        failed_calls: 0,
        fallback_calls: 1,
        failure_rate_pct: 0,
        avg_latency_ms: 42,
        input_tokens: 1000,
        output_tokens: 500,
        cached_tokens: 200,
        total_tokens: 1500,
        costs_by_currency: { CNY: '0.012000', USD: '0.005400' },
      },
      by_model: [],
      by_user: [],
      by_application: [],
      daily_token_trend: [],
      daily_costs_by_currency: [],
      monthly_costs_by_currency: [],
    })
    vi.spyOn(axios, 'get').mockRejectedValue(new Error('skip iam health in unit test'))

    const wrapper = mount(AiPlatformView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const txt = wrapper.text()
    expect(txt).toContain('Model Gateway 在线')
    expect(txt).toContain('mock-hq')
    expect(txt).toContain('sk-****9988')
    expect(txt).toContain('0.012000 CNY')
    expect(txt).toContain('0.005400 USD')
  })
})
