import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import axios from 'axios'
import * as aiGatewayApi from '@/api/aiGateway'
import AiPlatformView from '@/views/ai-platform/AiPlatformView.vue'
import ProvidersPanel from '@/views/ai-platform/components/ProvidersPanel.vue'
import ModelsRegistryPanel from '@/views/ai-platform/components/ModelsRegistryPanel.vue'
import RoutingPoliciesPanel from '@/views/ai-platform/components/RoutingPoliciesPanel.vue'
import InvokePlaygroundPanel from '@/views/ai-platform/components/InvokePlaygroundPanel.vue'
import { useAuthStore } from '@/stores/auth'
import type { GatewayModel, GatewayProvider, GatewayRoutingPolicy } from '@/types/aiGateway'

function makeProvider(overrides: Partial<GatewayProvider> = {}): GatewayProvider {
  return {
    id: 'p-qwen',
    code: 'qwen-prod',
    name: '通义千问 DashScope',
    provider_type: 'qwen',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    protocol: 'openai_compatible',
    status: 'ACTIVE',
    health_status: 'HEALTHY',
    last_health_check_at: null,
    last_health_message: null,
    active_key_masked: 'sk-****1234',
    active_key_version: 1,
    created_at: '2026-12-30T00:00:00Z',
    updated_at: '2026-12-30T00:00:00Z',
    ...overrides,
  }
}

function makeModel(overrides: Partial<GatewayModel> = {}): GatewayModel {
  return {
    id: 'm-chat-1',
    model_id: 'm-chat-1',
    provider_id: 'p-qwen',
    provider_code: 'qwen-prod',
    model_name: 'qwen-max',
    display_name: 'Qwen Max 主力模型',
    model_type: 'CHAT',
    endpoint: '/chat/completions',
    protocol: 'openai_compatible',
    capabilities: {
      chat: true,
      streaming: true,
      embedding: false,
      reranking: false,
      vision: false,
      tool_calling: true,
      structured_output: true,
    },
    context_window: 128000,
    max_output_tokens: 4096,
    pricing_config: {
      currency: 'CNY',
      input_price_per_1m: '2.000000',
      output_price_per_1m: '6.000000',
      cached_input_price_per_1m: '0.500000',
      version: 1,
    },
    timeout_config: { connect_seconds: 5, read_seconds: 30 },
    rpm_limit: 120,
    tpm_limit: 200000,
    max_concurrency: 20,
    status: 'ACTIVE',
    health_status: 'HEALTHY',
    avg_latency_ms: 180,
    created_at: '2026-12-30T00:00:00Z',
    updated_at: '2026-12-30T00:00:00Z',
    ...overrides,
  }
}

const sampleModels: GatewayModel[] = [
  makeModel({
    id: 'm-chat-1',
    model_id: 'm-chat-1',
    model_name: 'deepseek-chat',
    display_name: 'DeepSeek Chat',
    model_type: 'CHAT',
  }),
  makeModel({
    id: 'm-embed-1',
    model_id: 'm-embed-1',
    model_name: 'text-embedding-v3',
    display_name: '通义向量 v3',
    model_type: 'EMBEDDING',
    capabilities: {
      chat: false,
      streaming: false,
      embedding: true,
      reranking: false,
      vision: false,
      tool_calling: false,
      structured_output: false,
    },
  }),
  makeModel({
    id: 'm-rerank-1',
    model_id: 'm-rerank-1',
    model_name: 'bge-reranker-v2-m3',
    display_name: 'BGE Reranker v2-m3',
    model_type: 'RERANK',
    capabilities: {
      chat: false,
      streaming: false,
      embedding: false,
      reranking: true,
      vision: false,
      tool_calling: false,
      structured_output: false,
    },
  }),
]

describe('EAOP Console Model Type Guidance & Anti-Confusion UX', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'rs256-access',
      refresh_token: 'rs256-refresh',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 'sid-guidance',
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
        permissions: ['ai:model:read', 'ai:model:manage', 'ai:model:invoke'],
        enabled_apps: ['eaop_iam', 'reconcilex'],
        available_tenants: [],
      },
    })
  })

  it('renders top readiness strip with active counts and business impact hints when types are missing', async () => {
    vi.spyOn(aiGatewayApi, 'checkAiGatewayHealthApi').mockResolvedValue({
      status: 'ready',
      service: 'EAOP-Model-Gateway',
      database: 'ok',
      redis: 'ok',
    })
    vi.spyOn(aiGatewayApi, 'listProvidersApi').mockResolvedValue([makeProvider()])
    // Only 1 EMBEDDING model active; CHAT = 0 and RERANK = 0
    vi.spyOn(aiGatewayApi, 'listModelsApi').mockResolvedValue([sampleModels[1]])
    vi.spyOn(aiGatewayApi, 'listRoutingPoliciesApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'listApiKeysApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'listKeyAccessAuditsApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'listQuotasApi').mockResolvedValue([])
    vi.spyOn(aiGatewayApi, 'getHealthMonitorApi').mockResolvedValue({ providers: [], models: [] })
    vi.spyOn(aiGatewayApi, 'listCallLogsApi').mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 })
    vi.spyOn(aiGatewayApi, 'getUsageCostAnalyticsApi').mockResolvedValue({
      window_days: 30,
      summary: {
        total_calls: 0,
        failed_calls: 0,
        fallback_calls: 0,
        failure_rate_pct: 0,
        avg_latency_ms: 0,
        input_tokens: 0,
        output_tokens: 0,
        cached_tokens: 0,
        total_tokens: 0,
        costs_by_currency: {},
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

    const bar = wrapper.get('[data-testid="model-type-readiness-bar"]')
    const chatCard = bar.get('[data-testid="readiness-card-chat"]')
    const embedCard = bar.get('[data-testid="readiness-card-embedding"]')
    const rerankCard = bar.get('[data-testid="readiness-card-rerank"]')

    expect(chatCard.text()).toContain('大语言模型 (Chat)')
    expect(chatCard.text()).toContain('已启用 0 个')
    expect(chatCard.text()).toContain('未配置 Chat LLM 时，业务系统将自动降级为确定性规则引擎')

    expect(embedCard.text()).toContain('向量模型 (Embedding)')
    expect(embedCard.text()).toContain('已启用 1 个')
    expect(embedCard.text()).toContain('已就绪')

    expect(rerankCard.text()).toContain('重排模型 (Rerank)')
    expect(rerankCard.text()).toContain('已启用 0 个')
    expect(rerankCard.text()).toContain('未配置 Rerank 模型时，Hybrid RAG 将自动跳过重排仅保留 RRF 融合')
  })

  it('renders three model type badges, supports filtering, and dynamically updates guidance when switching model type in register dialog', async () => {
    const providers = [
      makeProvider({ id: 'p-qwen', code: 'qwen-prod', name: '通义千问', provider_type: 'qwen' }),
      makeProvider({ id: 'p-ds', code: 'ds-prod', name: 'DeepSeek', provider_type: 'deepseek' }),
    ]

    const wrapper = mount(ModelsRegistryPanel, {
      props: {
        models: sampleModels,
        providers,
        canManage: true,
      },
      attachTo: document.body,
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    // 1. All 3 colored Chinese badges render in table
    const tableText = wrapper.text()
    expect(tableText).toContain('大语言模型 (Chat)')
    expect(tableText).toContain('向量模型 (Embedding)')
    expect(tableText).toContain('重排模型 (Rerank)')
    expect(tableText).toContain('M6 Hybrid RAG 召回结果二次精排打分')

    // 2. Filter by RERANK
    const filterInputs = wrapper.findAll('[data-testid="model-type-filter"] input[type="radio"]')
    const rerankFilter = filterInputs.find((i) => (i.element as HTMLInputElement).value === 'RERANK')
    expect(rerankFilter).toBeDefined()
    await rerankFilter!.setValue(true)
    await flushPromises()
    expect(wrapper.find('.el-table__body').text()).toContain('bge-reranker-v2-m3')
    expect(wrapper.find('.el-table__body').text()).not.toContain('deepseek-chat')

    // 3. Open register model dialog and switch CHAT -> EMBEDDING -> RERANK
    const openBtn = wrapper.findAll('button').find((b) => b.text().includes('+ 注册模型'))
    expect(openBtn).toBeDefined()
    await openBtn!.trigger('click')
    await flushPromises()

    const bodyText = () => document.body.querySelector('[data-testid="model-type-guidance-box"]')?.textContent || ''
    const modelNameInput = () =>
      document.body.querySelector('input[placeholder*="deepseek-chat"], input[placeholder*="text-embedding"], input[placeholder*="bge-reranker"]') as HTMLInputElement | null

    // Default CHAT
    expect(bodyText()).toContain('用于 Agent 推理、多 Agent 编排')
    expect(bodyText()).toContain('deepseek-chat')
    expect(modelNameInput()?.placeholder).toContain('deepseek-chat')

    // Switch to EMBEDDING
    const dialogRadios = Array.from(
      document.body.querySelectorAll('[data-testid="register-model-type-group"] input[type="radio"]')
    ) as HTMLInputElement[]
    const embedRadio = dialogRadios.find((r) => r.value === 'EMBEDDING')
    expect(embedRadio).toBeDefined()
    embedRadio!.click()
    await flushPromises()

    expect(bodyText()).toContain('专用于 M6 知识库切片向量化')
    expect(bodyText()).toContain('text-embedding-v3')
    expect(modelNameInput()?.placeholder).toContain('text-embedding-3-small')

    // Switch to RERANK
    const rerankRadio = dialogRadios.find((r) => r.value === 'RERANK')
    expect(rerankRadio).toBeDefined()
    rerankRadio!.click()
    await flushPromises()

    expect(bodyText()).toContain('专用于 M6 Hybrid RAG 召回结果二次精排打分')
    expect(bodyText()).toContain('Rerank / Embedding 与大语言模型协议不同')
    expect(bodyText()).toContain('bge-reranker-v2-m3')
    expect(modelNameInput()?.placeholder).toContain('bge-reranker-v2-m3')

    wrapper.unmount()
  })

  it('shows supported model types per provider in ProvidersPanel', async () => {
    const wrapper = mount(ProvidersPanel, {
      props: {
        providers: [
          makeProvider({ id: 'p-ds', code: 'ds-prod', name: 'DeepSeek', provider_type: 'deepseek' }),
          makeProvider({ id: 'p-qwen', code: 'qwen-prod', name: '通义千问', provider_type: 'qwen' }),
        ],
        canManage: true,
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('大语言模型 / LLM')
    expect(wrapper.text()).toContain('向量模型 / Embedding')
    expect(wrapper.text()).toContain('重排模型 / Rerank')
  })

  it('displays model type badges and flags mixed model types in RoutingPoliciesPanel', async () => {
    const policies: GatewayRoutingPolicy[] = [
      {
        id: 'pol-1',
        policy_code: 'rag_rerank_route',
        name: 'RAG 精排路由',
        strategy: 'PRIORITY_FALLBACK',
        task_type: 'rag_rerank',
        required_capabilities: [],
        primary_model_id: 'm-rerank-1',
        fallback_model_ids: ['m-chat-1'], // Intentional mix-up to verify warning
        max_retries: 1,
        timeout_seconds: 30,
        is_active: true,
      },
    ]

    const wrapper = mount(RoutingPoliciesPanel, {
      props: {
        policies,
        models: sampleModels,
        canManage: true,
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('bge-reranker-v2-m3')
    expect(text).toContain('重排模型 / Rerank')
    expect(text).toContain('deepseek-chat')
    expect(text).toContain('大语言模型 / LLM')
    expect(wrapper.find('[data-testid="policy-mismatch-tag"]').exists()).toBe(true)
  })

  it('switches active debug type and filters available models strictly in InvokePlaygroundPanel', async () => {
    const wrapper = mount(InvokePlaygroundPanel, {
      props: {
        models: sampleModels,
        policies: [],
        canInvoke: true,
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const banner = () => wrapper.get('[data-testid="playground-active-type-banner"]').text()
    expect(banner()).toContain('当前调试类型：')
    expect(banner()).toContain('大语言模型 (Chat)')
    expect(banner()).toContain('已过滤可用活跃模型：1 个')

    // Switch to EMBEDDING
    const radios = wrapper.findAll('[data-testid="playground-type-switcher"] input[type="radio"]')
    const embedRadio = radios.find((r) => (r.element as HTMLInputElement).value === 'EMBEDDING')
    await embedRadio!.setValue(true)
    await flushPromises()

    expect(banner()).toContain('向量模型 (Embedding)')
    const specialized = wrapper.get('[data-testid="playground-specialized-panel"]').text()
    expect(specialized).toContain('text-embedding-v3')
    expect(specialized).not.toContain('deepseek-chat')
    expect(specialized).not.toContain('bge-reranker-v2-m3')

    // Switch to RERANK
    const rerankRadio = radios.find((r) => (r.element as HTMLInputElement).value === 'RERANK')
    await rerankRadio!.setValue(true)
    await flushPromises()

    expect(banner()).toContain('重排模型 (Rerank)')
    const specializedRerank = wrapper.get('[data-testid="playground-specialized-panel"]').text()
    expect(specializedRerank).toContain('bge-reranker-v2-m3')
    expect(specializedRerank).not.toContain('deepseek-chat')
    expect(specializedRerank).not.toContain('text-embedding-v3')
  })
})
