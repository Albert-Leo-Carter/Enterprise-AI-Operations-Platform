import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'

import * as agentApi from '@/api/agentEngine'
import * as iamApi from '@/api/iam'
import * as aiGatewayApi from '@/api/aiGateway'
import * as obsApi from '@/api/observability'
import AgentRunWorkbench from '@/views/agents/components/AgentRunWorkbench.vue'
import AgentRunInspectorPanel from '@/views/agents/components/AgentRunInspectorPanel.vue'
import DashboardView from '@/views/dashboard/DashboardView.vue'
import { useAuthStore } from '@/stores/auth'
import { useConsoleStore } from '@/stores/console'
import type { AgentApprovalRecord, AgentRunRecord } from '@/types/agentEngine'

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  }
})

vi.mock('@/views/dashboard/DashboardChartsGrid.vue', () => ({
  default: { name: 'DashboardChartsGrid', template: '<div class="charts-stub" />' },
}))

vi.mock('@/views/orchestration/LangGraphCanvas.vue', () => ({
  default: {
    name: 'LangGraphCanvas',
    props: ['graph'],
    template: '<div class="graph-stub">{{ graph?.run_id }}</div>',
  },
}))

function makeRun(id: string, status: AgentRunRecord['status'] = 'SUCCEEDED'): AgentRunRecord {
  return {
    id,
    run_id: id,
    tenant_id: 't-1',
    agent_id: 'ag-1',
    agent_code: 'fin_agent',
    agent_version: 1,
    user_id: 'u-alice-12345678',
    application_id: 'eaop_console',
    session_id: 'sess-u-alice',
    trace_id: `tr-${id}`,
    idempotency_key: null,
    idempotent_reused: false,
    status,
    input_payload: { prompt: 'test' },
    output_payload: { answer: `ans-${id}` },
    error_code: null,
    error_message: null,
    current_node: 'finalize_run',
    current_checkpoint_id: `chk-${id}`,
    step_count: 2,
    retry_count: 0,
    max_steps: 10,
    timeout_seconds: 120,
    worker_id: 'w1',
    fencing_token: 1,
    total_input_tokens: 10,
    total_output_tokens: 10,
    total_tokens: 20,
    total_cost: '0.001000',
    currency: 'USD',
    started_at: '2026-12-29T00:00:00Z',
    completed_at: '2026-12-29T00:00:02Z',
    created_at: '2026-12-29T00:00:00Z',
    updated_at: '2026-12-29T00:00:02Z',
  }
}

describe('EAOP BQR-C Console Regressions (AI01, AI03, AI09, AI10, AI11, UI01, UI02)', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.restoreAllMocks()
    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'tok-1',
      refresh_token: 'ref-1',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 'sid-1',
      profile: {
        user_id: 'u-alice-12345678',
        tenant_id: 't-1',
        tenant_code: 'sub_alpha',
        tenant_name: 'EAOP Alpha Technology Subsidiary Co., Ltd.',
        tenant_type: 'SUBSIDIARY',
        is_hq_supervisory_session: false,
        email: 'alice@eaop.internal',
        display_name: 'Alice',
        identity_type: 'HUMAN',
        must_change_password: false,
        orgs: [],
        roles: ['TENANT_ADMIN'],
        permissions: [
          'ai:agent:read',
          'ai:agent:run',
          'ai:agent:manage',
          'ai:approval:review',
          'iam:user:read',
          'iam:org:read',
        ],
        enabled_apps: ['eaop_iam', 'reconcilex'],
        available_tenants: [],
      },
    })
  })

  it('AI01: AgentRunWorkbench does NOT use hardcoded shared console-sess-01 and scopes default session_id to user', async () => {
    const wrapper = mount(AgentRunWorkbench, {
      props: { selectedAgent: null, approvals: [], canRun: true, canApprove: true },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    const inputs = wrapper.findAll('input')
    const sessionInput = inputs.find((i) => (i.element as HTMLInputElement).placeholder.includes('sess'))
    expect(sessionInput).toBeTruthy()
    const val = (sessionInput!.element as HTMLInputElement).value
    expect(val).not.toBe('console-sess-01')
    expect(val).toContain('u-alice-')
  })

  it('AI03 + AI09: hides manual resume for WAITING runs, shows initiator/runId/sanitized args, and confirms before approving', async () => {
    const ap1: AgentApprovalRecord = {
      id: 'ap-ord-1',
      run_id: 'run-aaa111222333',
      agent_id: 'ag-1',
      checkpoint_id: 'chk-1',
      node_name: 'tool_policy_gate',
      tool_name: 'erp_writeback_action',
      risk_level: 'HIGH',
      proposed_action: {
        tool_name: 'erp_writeback_action',
        arguments: { order_no: 'ORD-2026-001', amount: '12500.00', api_token: 'secret-xyz' },
      },
      reason: 'High-risk tool requires approval',
      status: 'PENDING',
      requested_by: 'user-initiator-9999',
      reviewed_by: null,
      review_comment: null,
      reviewed_at: null,
      created_at: '2026-12-29T10:00:00Z',
    }
    const ap2: AgentApprovalRecord = {
      ...ap1,
      id: 'ap-ord-2',
      run_id: 'run-bbb444555666',
      proposed_action: {
        tool_name: 'erp_writeback_action',
        arguments: { order_no: 'ORD-2026-002', amount: '98000.00' },
      },
    }

    const reviewSpy = vi.spyOn(agentApi, 'reviewApprovalApi').mockResolvedValue({
      approval: { ...ap1, status: 'APPROVED' },
      run: makeRun('run-aaa111222333', 'SUCCEEDED'),
    })
    const confirmSpy = vi.spyOn(ElMessageBox, 'confirm').mockRejectedValueOnce('cancel')

    const wrapper = mount(AgentRunWorkbench, {
      props: { selectedAgent: null, approvals: [ap1, ap2], canRun: true, canApprove: true },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const txt = wrapper.text()
    // AI09: Both distinct business documents & run IDs & initiator visible, secret redacted
    expect(txt).toContain('ORD-2026-001')
    expect(txt).toContain('ORD-2026-002')
    expect(txt).toContain('run-aaa11122')
    expect(txt).toContain('user-initiat')
    expect(txt).not.toContain('secret-xyz')

    // Click approve -> triggers confirmation dialog; cancelling aborts API call
    const approveBtn = wrapper.findAll('.hitl-action-btns button').find((b) => b.text().includes('批准并续跑'))
    expect(approveBtn).toBeTruthy()
    await approveBtn!.trigger('click')
    await flushPromises()
    expect(confirmSpy).toHaveBeenCalledTimes(1)
    expect(reviewSpy).not.toHaveBeenCalled()

    // Confirming proceeds with approval
    confirmSpy.mockResolvedValueOnce('confirm' as never)
    await approveBtn!.trigger('click')
    await flushPromises()
    expect(reviewSpy).toHaveBeenCalledWith('ap-ord-1', expect.objectContaining({ decision: 'APPROVED' }))
  })

  it('AI03 + AI10 + AI11: inspector hides WAITING resume, emits pagination/run_id query, and discards stale out-of-order responses', async () => {
    const run1 = makeRun('run-111111111111', 'WAITING')
    const run2 = makeRun('run-222222222222', 'FAILED')

    let resolveRun1Graph!: (val: unknown) => void
    const run1GraphPromise = new Promise((r) => {
      resolveRun1Graph = r
    })

    vi.spyOn(agentApi, 'getRunGraphApi').mockImplementation((id: string) => {
      if (id === run1.id) return run1GraphPromise as never
      return Promise.resolve({
        run_id: run2.id,
        orchestration_mode: 'SINGLE_REACT',
        is_schema_preview: false,
        status: 'FAILED',
        nodes: [],
        edges: [],
      })
    })
    vi.spyOn(agentApi, 'getRunToolCallsApi').mockResolvedValue([])
    vi.spyOn(agentApi, 'getRunCheckpointsApi').mockResolvedValue([
      {
        id: 'c1',
        run_id: run1.id,
        checkpoint_id: 'chk-1',
        parent_checkpoint_id: null,
        node_name: 'tool_policy_gate',
        step_number: 1,
        checkpoint_type: 'langgraph',
        state_summary: {},
        pending_writes_count: 0,
        created_at: '2026-12-29T00:00:00Z',
      },
    ])
    vi.spyOn(agentApi, 'getRunEventsApi').mockResolvedValue([])

    const wrapper = mount(AgentRunInspectorPanel, {
      props: {
        runsPage: { items: [run1, run2], total: 45, page: 1, page_size: 20 },
        summary: null,
        canRun: true,
        canManage: true,
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    // AI10: pagination & run_id search input exist
    expect(wrapper.find('.el-pagination').exists()).toBe(true)
    const searchInput = wrapper.find('input[placeholder*="Run ID"]')
    expect(searchInput.exists()).toBe(true)

    // AI03: run1 is WAITING -> manual checkpoint resume button must NOT be rendered
    expect(wrapper.text()).not.toContain('从此断点续跑')

    // AI11: Click run2 while run1 graph is still pending -> run2 loads immediately
    const drillBtns = wrapper.findAll('button').filter((b) => b.text().includes('下钻检查'))
    await drillBtns[1].trigger('click')
    await flushPromises()
    expect(wrapper.find('.graph-stub').text()).toBe(run2.id)

    // Now stale run1 graph resolves late -> MUST be discarded so run2 stays displayed!
    resolveRun1Graph({
      run_id: run1.id,
      orchestration_mode: 'SINGLE_REACT',
      is_schema_preview: false,
      status: 'WAITING_APPROVAL',
      nodes: [],
      edges: [],
    })
    await flushPromises()
    expect(wrapper.find('.graph-stub').text()).toBe(run2.id)
  })

  it('UI01 + UI02: Dashboard prefers backend active_total, avoids fake 100-cap total, and discards stale window responses', async () => {
    const ui = useConsoleStore()
    ui.reducedMotion = true
    vi.spyOn(ui, 'refreshHealth').mockResolvedValue()
    vi.spyOn(iamApi, 'getOrgTreeApi').mockResolvedValue([])
    vi.spyOn(iamApi, 'listUsersApi').mockResolvedValue({
      items: Array.from({ length: 100 }, (_, i) => ({
        id: `u-${i}`,
        email: `u${i}@test.local`,
        display_name: `User ${i}`,
        identity_type: 'HUMAN',
        user_status: 'ACTIVE',
        membership_status: 'ACTIVE',
        orgs: [],
        created_at: '2026-12-29T00:00:00Z',
      })),
      total: 250,
      active_total: 238,
      page: 1,
      page_size: 100,
    })
    vi.spyOn(aiGatewayApi, 'checkAiGatewayHealthApi').mockResolvedValue({
      status: 'ready',
      service: 'gw',
      database: 'ok',
      redis: 'ok',
    })
    const analyticsSpy = vi.spyOn(aiGatewayApi, 'getUsageCostAnalyticsApi').mockResolvedValue(null as never)
    vi.spyOn(obsApi, 'checkObsHealthApi').mockResolvedValue({
      status: 'ready',
      service: 'obs',
      database: 'ok',
      redis: 'ok',
    })
    let resolveSlow7d!: (v: unknown) => void
    const obsSpy = vi.spyOn(obsApi, 'getObsOverviewApi').mockImplementation((params) => {
      if (params?.window_hours === 168) {
        return new Promise((r) => {
          resolveSlow7d = r
        }) as never
      }
      return Promise.resolve({
        scope: 'TENANT',
        window_hours: params?.window_hours ?? 24,
        observed_tenant_count: 1,
        total_requests: params?.window_hours === 720 ? 7200 : 240,
        unique_traces: 10,
        error_requests: 0,
        error_rate_pct: 0,
        avg_hallucination_rate: 0,
        latency_ms: { p50: 10, p95: 20, p99: 30, avg: 15 },
        tokens: { input: 100, output: 100, cached: 0, total: 200 },
        cost_by_currency: { USD: '1.000000' },
        by_module: [],
        alerts_triggered_count: 0,
        critical_alerts_count: 0,
        eval_runs_count: 0,
        avg_eval_accuracy: null,
      }) as never
    })
    vi.spyOn(obsApi, 'listAlertEventsApi').mockResolvedValue({ items: [], total: 0 })

    const wrapper = mount(DashboardView, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          KpiMetricCard: {
            props: ['label', 'value', 'unit', 'subtitle', 'sourceLabel'],
            template: '<div class="kpi-stub">{{ label }}|{{ value }}|{{ unit }}|{{ subtitle }}|{{ sourceLabel }}</div>',
          },
        },
      },
    })
    await flushPromises()

    // UI01: Uses backend active_total (238) instead of items.length (100)!
    expect(wrapper.text()).toContain('238')
    expect(wrapper.text()).toContain('/ 250 人')
    // UI02: IAM snapshot cards explicitly marked as 快照
    expect(wrapper.text()).toContain('当前快照')

    // UI02: Switch to 7d (slow), then immediately switch to 30d (fast) -> 7200 displayed, late 7d discarded!
    const radios = wrapper.findAll('.el-radio-button__original-radio')
    const radio7d = radios.find((r) => (r.element as HTMLInputElement).value === '7d')
    const radio30d = radios.find((r) => (r.element as HTMLInputElement).value === '30d')
    await radio7d!.setValue(true)
    await radio30d!.setValue(true)
    await flushPromises()
    expect(wrapper.text()).toContain('7200')
    expect(analyticsSpy).toHaveBeenCalledWith(30)

    resolveSlow7d({
      scope: 'TENANT',
      window_hours: 168,
      observed_tenant_count: 1,
      total_requests: 99999,
      unique_traces: 1,
      error_requests: 0,
      error_rate_pct: 0,
      avg_hallucination_rate: 0,
      latency_ms: { p50: 1, p95: 1, p99: 1, avg: 1 },
      tokens: { input: 1, output: 1, cached: 0, total: 2 },
      cost_by_currency: {},
      by_module: [],
      alerts_triggered_count: 0,
      critical_alerts_count: 0,
      eval_runs_count: 0,
      avg_eval_accuracy: null,
    })
    await flushPromises()
    expect(wrapper.text()).toContain('7200')
    expect(wrapper.text()).not.toContain('99999')
    expect(obsSpy).toHaveBeenCalled()
  })

  it('UI01 fallback: when backend omits active_total and total > 100, honestly flags sample instead of treating 100 as full total', async () => {
    const ui = useConsoleStore()
    ui.reducedMotion = true
    vi.spyOn(ui, 'refreshHealth').mockResolvedValue()
    vi.spyOn(iamApi, 'getOrgTreeApi').mockResolvedValue([])
    vi.spyOn(iamApi, 'listUsersApi').mockResolvedValue({
      items: Array.from({ length: 100 }, (_, i) => ({
        id: `u-${i}`,
        email: `u${i}@test.local`,
        display_name: `User ${i}`,
        identity_type: 'HUMAN',
        user_status: 'ACTIVE',
        membership_status: 'ACTIVE',
        orgs: [],
        created_at: '2026-12-29T00:00:00Z',
      })),
      total: 320,
      page: 1,
      page_size: 100,
    })
    vi.spyOn(aiGatewayApi, 'checkAiGatewayHealthApi').mockRejectedValue(new Error('offline'))
    vi.spyOn(obsApi, 'checkObsHealthApi').mockRejectedValue(new Error('offline'))

    const wrapper = mount(DashboardView, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          KpiMetricCard: {
            props: ['label', 'value', 'unit', 'subtitle', 'sourceLabel'],
            template: '<div class="kpi-stub">{{ label }}|{{ value }}|{{ unit }}|{{ subtitle }}|{{ sourceLabel }}</div>',
          },
        },
      },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('≥100')
    expect(wrapper.text()).toContain('/ 320 人')
    expect(wrapper.text()).toContain('未返回全量活跃数')
  })
})
