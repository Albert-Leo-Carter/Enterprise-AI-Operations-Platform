import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import { AxiosError, type AxiosAdapter, type InternalAxiosRequestConfig } from 'axios'
import { agentEngineClient, clearTokens, resetInflightRefreshForTest, saveTokens } from '@/api/client'
import * as agentApi from '@/api/agentEngine'
import AgentsView from '@/views/agents/AgentsView.vue'
import { useAuthStore } from '@/stores/auth'

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

describe('EAOP Console Agent Engine (M4) Integration', () => {
  beforeEach(() => {
    localStorage.clear()
    resetInflightRefreshForTest()
    vi.restoreAllMocks()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'rs256-agent-tok',
      refresh_token: 'rs256-ref',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 'sid-a1',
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
        permissions: ['ai:agent:read', 'ai:agent:manage', 'ai:agent:run', 'ai:approval:review'],
        enabled_apps: ['eaop_iam', 'reconcilex'],
        available_tenants: [],
      },
    })
  })

  it('attaches RS256 Bearer token and X-EAOP-App-Id on agentEngineClient', async () => {
    saveTokens('rs256-agent-tok', 'rs256-ref')
    let authHdr = ''
    let appHdr = ''
    const orig = agentEngineClient.defaults.adapter
    const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
      authHdr = String(config.headers.Authorization || '')
      appHdr = String(config.headers['X-EAOP-App-Id'] || '')
      return {
        status: 200,
        statusText: 'OK',
        headers: {},
        config,
        data: { code: 'OK', message: 'success', data: [], trace_id: 'tr-ag' },
      }
    }
    agentEngineClient.defaults.adapter = adapter
    try {
      const agents = await agentApi.listAgentsApi()
      expect(agents).toEqual([])
      expect(authHdr).toBe('Bearer rs256-agent-tok')
      expect(appHdr).toBe('eaop_console')
    } finally {
      agentEngineClient.defaults.adapter = orig
      clearTokens()
    }
  })

  it('shows honest disconnected state when Agent Engine is offline (zero fake runs)', async () => {
    vi.spyOn(agentApi, 'checkAgentEngineHealthApi').mockRejectedValue(new AxiosError('offline', 'ERR_NETWORK'))

    const wrapper = mount(AgentsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('M4 Agent Engine 未连接')
    expect(wrapper.text()).toContain('统一 Agent Engine (/agent-api) 当前暂不可达')
  })

  it('renders live registered agents, observability KPIs, and HITL approvals when online', async () => {
    vi.spyOn(agentApi, 'checkAgentEngineHealthApi').mockResolvedValue({
      status: 'ready',
      service: 'EAOP-Agent-Engine',
      database: 'ok',
      redis: 'in_memory_fallback',
      model_gateway: 'http://127.0.0.1:8095',
    })
    vi.spyOn(agentApi, 'listAgentsApi').mockResolvedValue([
      {
        id: 'ag-1',
        agent_id: 'ag-1',
        tenant_id: 't-hq',
        application_id: 'eaop_console',
        agent_code: 'reconcile_analyst',
        agent_name: '业财异常分析 Agent',
        description: '只读取证分析',
        agent_type: 'SINGLE_REACT',
        version: 2,
        model_policy: {
          routing_strategy: 'EXPLICIT',
          model_name: 'mock-gpt-4o',
          policy_code: null,
          temperature: 0.2,
          max_tokens: 1024,
        },
        tool_permissions: ['reconcile_summary_query'],
        system_prompt: 'Analyze safely',
        system_prompt_version: 'v2',
        configuration: {
          max_steps: 10,
          timeout_seconds: 120,
          max_context_messages: 20,
          max_token_budget: 16000,
          memory_enabled: true,
          require_approval_for_high_risk: true,
        },
        status: 'ACTIVE',
        created_by: 'u-1',
        created_at: '2026-12-24T00:00:00Z',
        updated_at: '2026-12-24T00:00:00Z',
      },
    ])
    vi.spyOn(agentApi, 'listAgentVersionsApi').mockResolvedValue([])
    vi.spyOn(agentApi, 'listAgentToolsApi').mockResolvedValue([])
    vi.spyOn(agentApi, 'listAgentRunsApi').mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
    vi.spyOn(agentApi, 'listApprovalsApi').mockResolvedValue([])
    vi.spyOn(agentApi, 'getAgentObservabilitySummaryApi').mockResolvedValue({
      total_agents: 1,
      active_agents: 1,
      total_runs: 3,
      running_runs: 0,
      waiting_runs: 1,
      succeeded_runs: 2,
      failed_runs: 0,
      success_rate_pct: 66.67,
      pending_approvals: 1,
      total_tokens: 420,
      costs_by_currency: { USD: '0.002400' },
      failure_breakdown: [],
    })

    const wrapper = mount(AgentsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const txt = wrapper.text()
    expect(txt).toContain('Agent Engine 在线')
    expect(txt).toContain('业财异常分析 Agent')
    expect(txt).toContain('reconcile_analyst')
    expect(txt).toContain('66.67%')
    expect(txt).toContain('0.002400 USD')
  })
})
