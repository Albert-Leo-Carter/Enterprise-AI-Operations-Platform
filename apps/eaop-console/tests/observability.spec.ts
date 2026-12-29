import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

vi.mock('echarts', () => ({
  init: vi.fn(() => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    getDom: vi.fn(),
  })),
  registerTheme: vi.fn(),
}))

const mockCheckObsHealth = vi.fn()
const mockGetObsOverview = vi.fn()
const mockGetCostLedger = vi.fn()
const mockExportCostLedgerCsv = vi.fn()
const mockListTraces = vi.fn()
const mockGetTraceDetail = vi.fn()
const mockListAlertRules = vi.fn()
const mockCreateAlertRule = vi.fn()
const mockUpdateAlertRule = vi.fn()
const mockEvaluateAlerts = vi.fn()
const mockListAlertEvents = vi.fn()
const mockListEvalDatasets = vi.fn()
const mockCreateEvalDataset = vi.fn()
const mockListEvalRuns = vi.fn()
const mockCreateEvalRun = vi.fn()
const mockGetEvalRunDetail = vi.fn()

vi.mock('@/api/observability', () => ({
  checkObsHealthApi: (...a: unknown[]) => mockCheckObsHealth(...a),
  getObsOverviewApi: (...a: unknown[]) => mockGetObsOverview(...a),
  getCostLedgerApi: (...a: unknown[]) => mockGetCostLedger(...a),
  exportCostLedgerCsvApi: (...a: unknown[]) => mockExportCostLedgerCsv(...a),
  listTracesApi: (...a: unknown[]) => mockListTraces(...a),
  getTraceDetailApi: (...a: unknown[]) => mockGetTraceDetail(...a),
  listAlertRulesApi: (...a: unknown[]) => mockListAlertRules(...a),
  createAlertRuleApi: (...a: unknown[]) => mockCreateAlertRule(...a),
  updateAlertRuleApi: (...a: unknown[]) => mockUpdateAlertRule(...a),
  evaluateAlertsApi: (...a: unknown[]) => mockEvaluateAlerts(...a),
  listAlertEventsApi: (...a: unknown[]) => mockListAlertEvents(...a),
  listEvalDatasetsApi: (...a: unknown[]) => mockListEvalDatasets(...a),
  createEvalDatasetApi: (...a: unknown[]) => mockCreateEvalDataset(...a),
  listEvalRunsApi: (...a: unknown[]) => mockListEvalRuns(...a),
  createEvalRunApi: (...a: unknown[]) => mockCreateEvalRun(...a),
  getEvalRunDetailApi: (...a: unknown[]) => mockGetEvalRunDetail(...a),
}))

vi.mock('@/api/iam', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/iam')>()
  return {
    ...actual,
    checkIamHealthApi: vi.fn().mockResolvedValue({ status: 'ready', database: 'ok', redis: 'ok', signing_key: 'ok' }),
    getOrgTreeApi: vi.fn().mockResolvedValue([]),
    listSubsidiariesApi: vi.fn().mockResolvedValue([]),
    listTenantsApi: vi.fn().mockResolvedValue({ items: [], total: 0 }),
    listUsersApi: vi.fn().mockResolvedValue({ items: [], total: 0 }),
    listPersonnelChangesApi: vi.fn().mockResolvedValue([]),
    listLoginLogsApi: vi.fn().mockResolvedValue({ items: [], total: 0 }),
    listAuditLogsApi: vi.fn().mockResolvedValue({ items: [], total: 0 }),
  }
})

vi.mock('@/api/aiGateway', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/aiGateway')>()
  return {
    ...actual,
    checkAiGatewayHealthApi: vi.fn().mockRejectedValue(new Error('offline')),
    getUsageCostAnalyticsApi: vi.fn().mockResolvedValue(null),
  }
})

import DashboardView from '@/views/dashboard/DashboardView.vue'
import AnalyticsView from '@/views/analytics/AnalyticsView.vue'
import CostLedgerPanel from '@/views/analytics/components/CostLedgerPanel.vue'
import TraceExplorerPanel from '@/views/analytics/components/TraceExplorerPanel.vue'
import AlertsPanel from '@/views/analytics/components/AlertsPanel.vue'
import EvaluationsPanel from '@/views/analytics/components/EvaluationsPanel.vue'
import { obsClient } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

function applyTestUser(overrides: {
  isSupervisory?: boolean
  roles?: string[]
  tenantType?: 'GROUP_HQ' | 'SUBSIDIARY'
} = {}) {
  const auth = useAuthStore()
  auth.applyTokenPair({
    access_token: 'tok-m7',
    refresh_token: 'ref-m7',
    token_type: 'bearer',
    expires_in: 900,
    refresh_expires_in: 604800,
    session_id: 'sid-m7',
    profile: {
      user_id: 'u-m7',
      tenant_id: '11111111-1111-1111-1111-111111111111',
      tenant_code: 'sub_alpha',
      tenant_name: 'Alpha 子公司',
      tenant_type: overrides.tenantType ?? 'SUBSIDIARY',
      is_hq_supervisory_session: overrides.isSupervisory ?? false,
      email: 'ops@alpha.internal',
      display_name: 'M7 Ops',
      identity_type: 'HUMAN',
      must_change_password: false,
      orgs: [],
      roles: overrides.roles ?? ['TENANT_ADMIN'],
      permissions: [
        'ai:obs:read',
        'ai:obs:cost:read',
        'ai:obs:trace:read',
        'ai:obs:alert:read',
        'ai:obs:alert:manage',
        'ai:obs:eval:read',
        'ai:obs:eval:manage',
      ],
      enabled_apps: ['eaop_iam', 'reconcilex'],
      available_tenants: [
        {
          tenant_id: '11111111-1111-1111-1111-111111111111',
          tenant_code: 'sub_alpha',
          tenant_name: 'Alpha 子公司',
          tenant_type: 'SUBSIDIARY',
          can_switch: true,
        },
      ],
    },
  })
}

const SAMPLE_OVERVIEW = {
  scope: 'TENANT_SCOPED',
  tenant_id: '11111111-1111-1111-1111-111111111111',
  observed_tenant_count: 1,
  window_hours: 24,
  total_requests: 128,
  unique_traces: 42,
  error_requests: 2,
  error_rate_pct: 1.56,
  latency_ms: { p50: 140.5, p95: 420.0, p99: 680.25, avg: 188.4 },
  tokens: { input: 12000, output: 6400, cached: 1200, total: 18400 },
  cost_by_currency: { CNY: '12.345600', USD: '3.250000' },
  by_module: [
    {
      source_module: 'model_gateway',
      request_count: 80,
      error_count: 1,
      error_rate_pct: 1.25,
      p50_latency_ms: 120,
      p95_latency_ms: 380,
      p99_latency_ms: 610,
      total_tokens: 12400,
      cost_by_currency: { USD: '3.250000' },
    },
    {
      source_module: 'rag_engine',
      request_count: 48,
      error_count: 1,
      error_rate_pct: 2.08,
      p50_latency_ms: 165,
      p95_latency_ms: 420,
      p99_latency_ms: 680.25,
      total_tokens: 6000,
      cost_by_currency: { CNY: '12.345600' },
    },
  ],
  alerts_triggered_count: 1,
  critical_alerts_count: 1,
  eval_runs_count: 2,
  avg_eval_accuracy: 0.92,
  avg_hallucination_rate: 0.04,
}

describe('EAOP Console M7 Observability UI (Dashboard & Analytics Center)', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()

    mockCheckObsHealth.mockResolvedValue({ status: 'ready', service: 'eaop-observability-api', database: 'ok', redis: 'ok' })
    mockGetObsOverview.mockResolvedValue(SAMPLE_OVERVIEW)
    mockGetCostLedger.mockResolvedValue({
      days: 7,
      rounding_mode: 'ROUND_HALF_EVEN',
      precision: 'Decimal(18,6)',
      totals_by_currency: [
        {
          currency: 'USD',
          record_count: 80,
          input_tokens: 8000,
          output_tokens: 4400,
          cached_tokens: 500,
          total_tokens: 12400,
          input_cost: '1.250000',
          output_cost: '2.000000',
          total_cost: '3.250000',
        },
        {
          currency: 'CNY',
          record_count: 48,
          input_tokens: 4000,
          output_tokens: 2000,
          cached_tokens: 700,
          total_tokens: 6000,
          input_cost: '5.345600',
          output_cost: '7.000000',
          total_cost: '12.345600',
        },
      ],
      breakdown: [
        {
          billing_date: '2026-12-29',
          currency: 'USD',
          source_module: 'model_gateway',
          model_code: 'gpt-4o',
          record_count: 80,
          input_tokens: 8000,
          output_tokens: 4400,
          total_tokens: 12400,
          total_cost: '3.250000',
        },
      ],
    })
    mockExportCostLedgerCsv.mockResolvedValue('billing_date,currency,source_module,model_code,total_cost\n2026-12-29,USD,model_gateway,gpt-4o,3.250000\n')
    mockListTraces.mockResolvedValue({
      total: 1,
      items: [
        {
          trace_id: 'tr_m7_demo_001',
          tenant_id: '11111111-1111-1111-1111-111111111111',
          span_count: 2,
          modules: ['model_gateway', 'rag_engine'],
          status: 'OK',
          total_latency_ms: 420,
          total_tokens: 650,
          cost_by_currency: { USD: '0.012500' },
          latest_at: '2026-12-29T08:00:00Z',
        },
      ],
    })
    mockGetTraceDetail.mockResolvedValue({
      trace_id: 'tr_m7_demo_001',
      tenant_id: '11111111-1111-1111-1111-111111111111',
      span_count: 2,
      modules: ['model_gateway', 'rag_engine'],
      total_latency_ms: 420,
      total_tokens: 650,
      cost_by_currency: { USD: '0.012500' },
      cross_module_eaop_ai_refs: { model_gateway: 1, rag_engine: 1 },
      spans: [
        {
          id: 'sp-1',
          tenant_id: '11111111-1111-1111-1111-111111111111',
          trace_id: 'tr_m7_demo_001',
          span_id: 'span_root_01',
          parent_span_id: null,
          source_module: 'rag_engine',
          operation_name: 'hybrid_rag_search',
          status: 'OK',
          application_id: 'eaop_console',
          model_code: 'text-embedding-3-small',
          provider_code: 'openai',
          agent_code: null,
          latency_ms: 140,
          input_tokens: 150,
          output_tokens: 0,
          cached_tokens: 0,
          total_tokens: 150,
          cost_decimal: '0.000500',
          currency: 'USD',
          hallucination_score: null,
          attributes_redacted: { top_k: 5 },
          error_message_redacted: null,
          started_at: '2026-12-29T08:00:00Z',
          ended_at: '2026-12-29T08:00:00.140Z',
          created_at: '2026-12-29T08:00:00Z',
        },
      ],
    })
    mockListAlertRules.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 'rule-1',
          tenant_id: '11111111-1111-1111-1111-111111111111',
          rule_code: 'p95_latency_guard',
          name: 'P95 延迟告警',
          description: '超过 300ms 触发',
          metric_type: 'LATENCY_P95_MS',
          source_module: 'model_gateway',
          threshold_value: '300.000000',
          currency: null,
          window_minutes: 60,
          severity: 'CRITICAL',
          cooldown_seconds: 300,
          webhook_url: null,
          enabled: true,
          created_at: '2026-12-29T07:00:00Z',
          updated_at: '2026-12-29T07:00:00Z',
        },
      ],
    })
    mockListAlertEvents.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 'ev-1',
          tenant_id: '11111111-1111-1111-1111-111111111111',
          rule_id: 'rule-1',
          rule_code: 'p95_latency_guard',
          trace_id: 'tr_alert_01',
          severity: 'CRITICAL',
          metric_type: 'LATENCY_P95_MS',
          source_module: 'model_gateway',
          observed_value: '420.000000',
          threshold_value: '300.000000',
          currency: null,
          status: 'TRIGGERED',
          summary_redacted: '[CRITICAL] p95_latency_guard: LATENCY_P95_MS=420 exceeded 300',
          details_redacted: {},
          created_at: '2026-12-29T08:05:00Z',
        },
      ],
    })
    mockEvaluateAlerts.mockResolvedValue({
      evaluated_rules: 1,
      triggered_count: 1,
      suppressed_by_cooldown: 0,
      triggered_events: [],
    })
    mockListEvalDatasets.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 'ds-1',
          tenant_id: '11111111-1111-1111-1111-111111111111',
          dataset_code: 'finance_rag_golden',
          name: '财务对账制度基准集',
          description: 'SoD 审批规则评测',
          domain: 'finance',
          version: 'v1',
          case_count: 3,
          created_at: '2026-12-29T07:00:00Z',
          updated_at: '2026-12-29T07:00:00Z',
        },
      ],
    })
    mockListEvalRuns.mockResolvedValue({
      total: 1,
      items: [
        {
          id: 'run-1',
          tenant_id: '11111111-1111-1111-1111-111111111111',
          dataset_id: 'ds-1',
          dataset_code: 'finance_rag_golden',
          trace_id: 'tr_eval_01',
          target_module: 'rag_engine',
          model_code: 'qwen-max',
          agent_code: null,
          status: 'COMPLETED',
          total_cases: 3,
          passed_cases: 3,
          accuracy_score: 1.0,
          faithfulness_score: 0.96,
          hallucination_rate: 0.04,
          avg_latency_ms: 115,
          p95_latency_ms: 140,
          total_tokens: 300,
          total_cost: '0.000300',
          currency: 'USD',
          created_at: '2026-12-29T07:30:00Z',
          completed_at: '2026-12-29T07:30:01Z',
        },
      ],
    })
    mockGetEvalRunDetail.mockResolvedValue({
      id: 'run-1',
      tenant_id: '11111111-1111-1111-1111-111111111111',
      dataset_id: 'ds-1',
      dataset_code: 'finance_rag_golden',
      trace_id: 'tr_eval_01',
      target_module: 'rag_engine',
      model_code: 'qwen-max',
      agent_code: null,
      status: 'COMPLETED',
      total_cases: 1,
      passed_cases: 1,
      accuracy_score: 1.0,
      faithfulness_score: 0.96,
      hallucination_rate: 0.04,
      avg_latency_ms: 115,
      p95_latency_ms: 140,
      total_tokens: 300,
      total_cost: '0.000300',
      currency: 'USD',
      created_at: '2026-12-29T07:30:00Z',
      completed_at: '2026-12-29T07:30:01Z',
      case_results: [
        {
          id: 'cr-1',
          case_index: 0,
          passed: true,
          similarity_score: 0.95,
          hallucination_score: 0.04,
          latency_ms: 115,
          tokens: 300,
          cost_decimal: '0.000300',
          currency: 'USD',
          input_preview_redacted: '大额异常是否需要双人复核',
          expected_preview_redacted: '需要财务总监双人复核',
          actual_preview_redacted: '需要财务总监双人复核',
          rationale_redacted: 'similarity=0.9500, hallucination=0.0400',
        },
      ],
    })
  })

  it('DashboardView renders live M7 overview, multi-currency Decimal cards & alerts, and shows honest empty state when M7 is offline', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/dashboard', component: DashboardView },
        { path: '/analytics', component: { template: '<div>Analytics</div>' } },
        { path: '/administration', component: { template: '<div>Admin</div>' } },
        { path: '/notifications', component: { template: '<div>Notify</div>' } },
      ],
    })
    await router.push('/dashboard')
    await router.isReady()
    applyTestUser()

    const wrapper = mount(DashboardView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('M7 观测在线')
    expect(wrapper.text()).toContain('独立调用链 42 条')
    expect(wrapper.text()).toContain('1.56%')
    expect(wrapper.text()).toContain('420 ms')
    expect(wrapper.text()).toContain('12.345600')
    expect(wrapper.text()).toContain('3.250000')
    expect(wrapper.text()).toContain('p95_latency_guard')
    wrapper.unmount()

    // Honest offline state (zero fake data)
    mockCheckObsHealth.mockRejectedValueOnce(new Error('ECONNREFUSED'))
    const offlineWrapper = mount(DashboardView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()

    expect(offlineWrapper.text()).toContain('M7 Observability 暂未连接')
    expect(offlineWrapper.text()).not.toContain('12.345600')
    expect(offlineWrapper.text()).not.toContain('p95_latency_guard')
    offlineWrapper.unmount()
  })

  it('DashboardView and AnalyticsView enforce HQ GROUP_HQ_SUPERVISORY_VIEW read-only banner and disable write buttons', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/dashboard', component: DashboardView },
        { path: '/analytics', component: AnalyticsView },
      ],
    })
    await router.push('/dashboard')
    await router.isReady()
    applyTestUser({ isSupervisory: true, roles: ['GROUP_HQ_SUPERVISORY_VIEW'], tenantType: 'GROUP_HQ' })

    const dashWrapper = mount(DashboardView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()
    expect(dashWrapper.find('.hq-supervisory-banner').exists()).toBe(true)
    expect(dashWrapper.text()).toContain('GROUP_HQ_SUPERVISORY_VIEW')
    dashWrapper.unmount()

    const analyticsWrapper = mount(AnalyticsView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()
    expect(analyticsWrapper.find('.hq-supervisory-banner').exists()).toBe(true)
    expect(analyticsWrapper.text()).toContain('所有写操作')
    analyticsWrapper.unmount()
  })

  it('AnalyticsView renders honest offline empty state when M7 is unreachable', async () => {
    mockCheckObsHealth.mockRejectedValueOnce(new Error('ECONNREFUSED'))
    applyTestUser()

    const wrapper = mount(AnalyticsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('M7 Observability 暂未连接')
    expect(wrapper.text()).toContain('严禁伪造假数据')
    expect(wrapper.text()).not.toContain('12.345600')
    wrapper.unmount()
  })

  it('CostLedgerPanel renders multi-currency Decimal totals and exports sanitized CSV', async () => {
    const origCreateObjectUrl = URL.createObjectURL
    const origRevokeObjectUrl = URL.revokeObjectURL
    URL.createObjectURL = vi.fn(() => 'blob:mock-csv')
    URL.revokeObjectURL = vi.fn()

    const wrapper = mount(CostLedgerPanel, {
      props: { days: 7 },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('3.250000')
    expect(wrapper.text()).toContain('12.345600')
    expect(wrapper.text()).toContain('gpt-4o')

    const exportBtn = wrapper.findAll('button').find((b) => b.text().includes('导出脱敏 CSV'))
    expect(exportBtn).toBeTruthy()
    await exportBtn!.trigger('click')
    await flushPromises()
    expect(mockExportCostLedgerCsv).toHaveBeenCalledTimes(1)

    wrapper.unmount()
    URL.createObjectURL = origCreateObjectUrl
    URL.revokeObjectURL = origRevokeObjectUrl
  })

  it('TraceExplorerPanel lists traces and loads Span timeline drawer on click', async () => {
    const wrapper = mount(TraceExplorerPanel, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('tr_m7_demo_001')
    expect(wrapper.text()).toContain('420 ms')

    const detailBtn = wrapper.findAll('button').find((b) => b.text().includes('Span 时间线'))
    expect(detailBtn).toBeTruthy()
    await detailBtn!.trigger('click')
    await flushPromises()

    expect(mockGetTraceDetail).toHaveBeenCalledWith('tr_m7_demo_001', undefined)
    wrapper.unmount()
  })

  it('AlertsPanel evaluates alerts when writable and disables all write actions in HQ supervisory read-only mode', async () => {
    const writable = mount(AlertsPanel, {
      props: { isReadonly: false, canManageAlerts: true },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(writable.text()).toContain('p95_latency_guard')
    const evalBtn = writable.findAll('button').find((b) => b.text().includes('立即评估试触发'))
    expect(evalBtn).toBeTruthy()
    expect(evalBtn!.attributes('disabled')).toBeUndefined()
    await evalBtn!.trigger('click')
    await flushPromises()
    expect(mockEvaluateAlerts).toHaveBeenCalledTimes(1)
    writable.unmount()

    const readonly = mount(AlertsPanel, {
      props: { isReadonly: true, canManageAlerts: false },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    const createBtn = readonly.findAll('button').find((b) => b.text().includes('新建告警规则'))
    const evalBtnRo = readonly.findAll('button').find((b) => b.text().includes('立即评估试触发'))
    expect(createBtn!.attributes('disabled')).toBeDefined()
    expect(evalBtnRo!.attributes('disabled')).toBeDefined()
    readonly.unmount()
  })

  it('EvaluationsPanel renders datasets/runs and disables write actions in HQ supervisory read-only mode', async () => {
    const readonly = mount(EvaluationsPanel, {
      props: { isReadonly: true, canManageEval: false },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(readonly.text()).toContain('finance_rag_golden')
    expect(readonly.text()).toContain('qwen-max')
    const createDsBtn = readonly.findAll('button').find((b) => b.text().includes('新建 Golden Dataset'))
    const runEvalBtn = readonly.findAll('button').find((b) => b.text().includes('执行 Eval Run 评测'))
    expect(createDsBtn!.attributes('disabled')).toBeDefined()
    expect(runEvalBtn!.attributes('disabled')).toBeDefined()
    readonly.unmount()
  })

  it('verifies obsClient baseURL and nginx.conf /obs-api/ proxy + v3.5.0-qsr 403 block rules', () => {
    expect(obsClient.defaults.baseURL).toBe('/obs-api')
    expect(obsClient.defaults.headers['X-EAOP-App-Id']).toBe('eaop_console')

    const nginxConf = readFileSync(resolve(__dirname, '../nginx.conf'), 'utf-8')
    expect(nginxConf).toContain('include /etc/nginx/security_headers.conf;')
    expect(nginxConf).toContain('location /obs-api/ {')
    expect(nginxConf).toContain('http://eaop-observability-api:8099;')

    const match = nginxConf.match(/location\s+~\s+([^\s{]+)\s*\{\s*return 403;/)
    expect(match).toBeTruthy()
    const regex = new RegExp(match![1])

    // Must block all /obs-api/ internal and metrics paths with or without trailing slash
    for (const blocked of [
      '/obs-api/metrics',
      '/obs-api/metrics/',
      '/obs-api/internal',
      '/obs-api/internal/',
      '/obs-api/api/v1/internal',
      '/obs-api/api/v1/internal/sync',
    ]) {
      expect(regex.test(blocked), `Expected 403 match for ${blocked}`).toBe(true)
    }

    // Must allow normal M7 public observability APIs
    for (const allowed of [
      '/obs-api/health/ready',
      '/obs-api/api/v1/ai/observability/overview',
      '/obs-api/api/v1/ai/observability/cost-ledger',
      '/obs-api/api/v1/ai/observability/traces',
      '/obs-api/api/v1/ai/observability/alerts/rules',
      '/obs-api/api/v1/ai/observability/evaluations',
    ]) {
      expect(regex.test(allowed), `Expected allow for ${allowed}`).toBe(false)
    }
  })
})
