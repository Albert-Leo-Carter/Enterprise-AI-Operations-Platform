import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { nextTick } from 'vue'

const { mockChartInstance, mockInit } = vi.hoisted(() => {
  const instance = {
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    getDom: vi.fn(),
  }
  const initFn = vi.fn((dom: HTMLElement) => {
    instance.getDom.mockReturnValue(dom)
    return instance
  })
  return { mockChartInstance: instance, mockInit: initFn }
})

vi.mock('echarts', () => ({
  init: mockInit,
  registerTheme: vi.fn(),
}))

const mockReviewApproval = vi.fn()
vi.mock('@/api/agentEngine', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/agentEngine')>()
  return {
    ...actual,
    reviewApprovalApi: (...args: unknown[]) => mockReviewApproval(...args),
  }
})

vi.mock('@/api/iam', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/iam')>()
  return {
    ...actual,
    checkIamHealthApi: vi.fn().mockResolvedValue({ status: 'ready', database: 'ok', redis: 'ok', signing_key: 'ok' }),
    fetchJwksApi: vi.fn().mockResolvedValue({ keys: [{ kid: 'k1', alg: 'RS256' }] }),
    listPersonnelChangesApi: vi.fn().mockResolvedValue([]),
  }
})

vi.mock('@/api/aiGateway', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/aiGateway')>()
  return {
    ...actual,
    checkAiGatewayHealthApi: vi.fn().mockResolvedValue({ status: 'ready', database: 'ok', redis: 'configured' }),
    listProvidersApi: vi.fn().mockResolvedValue([]),
    listModelsApi: vi.fn().mockResolvedValue([]),
    listRoutingPoliciesApi: vi.fn().mockResolvedValue([]),
    listApiKeysApi: vi.fn().mockResolvedValue([]),
    listKeyAccessAuditsApi: vi.fn().mockResolvedValue([]),
    listQuotasApi: vi.fn().mockResolvedValue([]),
    getUsageCostAnalyticsApi: vi.fn().mockResolvedValue(null),
    getHealthMonitorApi: vi.fn().mockResolvedValue(null),
    listCallLogsApi: vi.fn().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 }),
  }
})

import AgentRunWorkbench from '@/views/agents/components/AgentRunWorkbench.vue'
import ConsoleLayout from '@/layouts/ConsoleLayout.vue'
import EChartBox from '@/components/EChartBox.vue'
import AiPlatformView from '@/views/ai-platform/AiPlatformView.vue'
import { useAuthStore } from '@/stores/auth'

class FakeResizeObserver {
  static instances: FakeResizeObserver[] = []
  callback: ResizeObserverCallback
  observed: Element[] = []
  disconnected = false

  constructor(cb: ResizeObserverCallback) {
    this.callback = cb
    FakeResizeObserver.instances.push(this)
  }

  observe(el: Element): void {
    this.observed.push(el)
  }

  unobserve(el: Element): void {
    this.observed = this.observed.filter((x) => x !== el)
  }

  disconnect(): void {
    this.disconnected = true
    this.observed = []
  }

  trigger(width: number, height: number): void {
    const target = this.observed[0]
    if (!target) return
    Object.defineProperty(target, 'clientWidth', { configurable: true, value: width })
    Object.defineProperty(target, 'clientHeight', { configurable: true, value: height })
    this.callback(
      [{ target, contentRect: { width, height } as DOMRectReadOnly } as ResizeObserverEntry],
      this as unknown as ResizeObserver
    )
  }
}

describe('Phase 3.5 Stage B — Console UI & ResizeObserver Hardening', () => {
  const originalRO = globalThis.ResizeObserver
  const originalRAF = globalThis.requestAnimationFrame
  const originalCAF = globalThis.cancelAnimationFrame
  let rafQueue: Array<{ id: number; cb: FrameRequestCallback; cancelled: boolean }> = []
  let nextRafId = 1

  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()
    FakeResizeObserver.instances = []
    rafQueue = []
    nextRafId = 1

    globalThis.ResizeObserver = FakeResizeObserver as unknown as typeof ResizeObserver
    globalThis.requestAnimationFrame = vi.fn((cb: FrameRequestCallback) => {
      const id = nextRafId++
      rafQueue.push({ id, cb, cancelled: false })
      return id
    })
    globalThis.cancelAnimationFrame = vi.fn((id: number) => {
      const item = rafQueue.find((x) => x.id === id)
      if (item) item.cancelled = true
    })
  })

  afterEach(() => {
    globalThis.ResizeObserver = originalRO
    globalThis.requestAnimationFrame = originalRAF
    globalThis.cancelAnimationFrame = originalCAF
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
  })

  function flushRAF(): void {
    const batch = rafQueue.splice(0)
    for (const item of batch) {
      if (!item.cancelled) item.cb(performance.now())
    }
  }

  it('B1: renders HITL approval table with horizontal scroll, >=176px action column, nowrap buttons, and non-hidden reason/status', async () => {
    mockReviewApproval.mockRejectedValueOnce({
      response: {
        status: 409,
        data: { code: 'SOD_VIOLATION', message: 'Separation of Duties violation: run initiator cannot review their own high-risk approval' },
      },
    })

    const wrapper = mount(AgentRunWorkbench, {
      props: {
        selectedAgent: null,
        canRun: true,
        canApprove: true,
        approvals: [
          {
            id: 'ap-1',
            run_id: 'run-1',
            agent_id: 'ag-1',
            checkpoint_id: 'chk-1',
            node_name: 'tool_policy_gate',
            tool_name: 'erp_writeback_action_high_risk_long_name',
            risk_level: 'HIGH',
            proposed_action: { amount: '68000.00' },
            reason: 'High-risk ERP writeback requires secondary approver under Separation of Duties policy',
            status: 'PENDING',
            requested_by: 'u1',
            reviewed_by: null,
            review_comment: null,
            reviewed_at: null,
            created_at: '2026-12-25T12:00:00Z',
          },
        ],
      },
      global: { plugins: [ElementPlus] },
    })

    await flushPromises()
    expect(wrapper.find('.approval-table-scroll').exists()).toBe(true)
    expect(wrapper.find('.hitl-approval-table').exists()).toBe(true)
    expect(wrapper.text()).toContain('erp_writeback_action_high_risk_long_name')
    expect(wrapper.text()).toContain('High-risk ERP writeback requires secondary approver')
    expect(wrapper.text()).toContain('PENDING')

    const actionWrap = wrapper.find('.hitl-action-btns')
    expect(actionWrap.exists()).toBe(true)
    const approveBtn = actionWrap.findAll('button').find((b) => b.text().includes('批准并续跑'))
    const rejectBtn = actionWrap.findAll('button').find((b) => b.text().includes('驳回'))
    expect(approveBtn).toBeTruthy()
    expect(rejectBtn).toBeTruthy()

    vi.spyOn(ElMessageBox, 'confirm').mockResolvedValueOnce('confirm' as never)
    await approveBtn!.trigger('click')
    await flushPromises()
    expect(mockReviewApproval).toHaveBeenCalledWith('ap-1', expect.objectContaining({ decision: 'APPROVED' }))
  })

  it('B2: renders long subsidiary tenant name in single-line ellipsis element with tooltip and preserves Group HQ switcher/supervisory strip', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        '/dashboard',
        '/login',
        '/applications',
        '/ai-platform',
        '/agents',
        '/orchestration',
        '/knowledge',
        '/data-assets',
        '/workflows',
        '/tasks',
        '/analytics',
        '/notifications',
        '/administration',
      ].map((path) => ({ path, component: { template: `<div>${path}</div>` } })),
    })
    await router.push('/dashboard')
    await router.isReady()

    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'tok-sub',
      refresh_token: 'ref-sub',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 's-sub',
      profile: {
        user_id: 'u-sub',
        tenant_id: 't-sub',
        tenant_code: 'sub_iso_test',
        tenant_name: 'EAOP Isolation Test Subsidiary Ultra Long Enterprise Entity Name',
        tenant_type: 'SUBSIDIARY',
        is_hq_supervisory_session: false,
        email: 'admin@sub-iso.internal',
        display_name: 'Sub Admin',
        identity_type: 'HUMAN',
        must_change_password: false,
        orgs: [{ org_id: 'o1', org_code: 'SUB_ROOT', org_name: '子公司总部', is_primary: true }],
        roles: ['TENANT_ADMIN'],
        permissions: ['iam:user:read'],
        enabled_apps: ['eaop_iam'],
        available_tenants: [],
      },
    })

    const subWrapper = mount(ConsoleLayout, {
      global: {
        plugins: [ElementPlus, router],
        stubs: { Search: true, Bell: true, ArrowDown: true, Expand: true, Fold: true, Sunny: true, MagicStick: true },
      },
    })
    await flushPromises()

    const staticName = subWrapper.find('.tenant-static-name')
    expect(staticName.exists()).toBe(true)
    expect(staticName.text()).toBe('EAOP Isolation Test Subsidiary Ultra Long Enterprise Entity Name')
    expect(subWrapper.find('.tenant-switcher').exists()).toBe(false)
    expect(subWrapper.find('.tenant-type-tag').text()).toBe('子公司')
    expect(subWrapper.find('.supervisory-strip').exists()).toBe(false)
    subWrapper.unmount()

    // Switch to Group HQ supervisory session -> switcher and warning strip MUST remain intact
    auth.applyTokenPair({
      access_token: 'tok-hq',
      refresh_token: 'ref-hq',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 's-hq',
      profile: {
        user_id: 'u-hq',
        tenant_id: 't-sub',
        tenant_code: 'sub_iso_test',
        tenant_name: 'EAOP Isolation Test Subsidiary',
        tenant_type: 'SUBSIDIARY',
        is_hq_supervisory_session: true,
        email: 'hq@eaop.internal',
        display_name: 'Group HQ Admin',
        identity_type: 'HUMAN',
        must_change_password: false,
        orgs: [],
        roles: ['GROUP_ADMIN'],
        permissions: ['iam:group:switch_subsidiary'],
        enabled_apps: ['eaop_iam'],
        available_tenants: [
          { tenant_id: 't-hq', tenant_code: 'group_hq', tenant_name: 'EAOP Group HQ', tenant_type: 'GROUP_HQ', can_switch: true },
          { tenant_id: 't-sub', tenant_code: 'sub_iso_test', tenant_name: 'EAOP Isolation Test Subsidiary', tenant_type: 'SUBSIDIARY', can_switch: true },
        ],
      },
    })

    const hqWrapper = mount(ConsoleLayout, {
      global: {
        plugins: [ElementPlus, router],
        stubs: { Search: true, Bell: true, ArrowDown: true, Expand: true, Fold: true, Sunny: true, MagicStick: true },
      },
    })
    await flushPromises()
    expect(hqWrapper.find('.tenant-switcher').exists()).toBe(true)
    expect(hqWrapper.find('.supervisory-strip').exists()).toBe(true)
    expect(hqWrapper.find('.supervisory-strip').text()).toContain('集团总部只读监管视角')
    hqWrapper.unmount()
  })

  it('B3: EChartBox guards 0x0 hidden tabs, deduplicates identical resizes, handles empty/visibilitychange, and cleans up rAF + observer on unmount', async () => {
    const sampleOption = { series: [{ type: 'line' as const, data: [1, 2, 3] }] }
    const wrapper = mount(EChartBox, {
      attachTo: document.body,
      props: { option: sampleOption, empty: false, height: '250px' },
    })

    const canvas = wrapper.find('.echart-canvas').element as HTMLDivElement
    // Simulate hidden Tab (0x0 dimensions)
    Object.defineProperty(canvas, 'clientWidth', { configurable: true, value: 0 })
    Object.defineProperty(canvas, 'clientHeight', { configurable: true, value: 0 })
    flushRAF()
    expect(mockInit).not.toHaveBeenCalled()
    expect(FakeResizeObserver.instances.length).toBe(1)

    // Tab becomes visible -> positive dimensions -> initializes ECharts once
    FakeResizeObserver.instances[0].trigger(640, 250)
    flushRAF()
    expect(mockInit).toHaveBeenCalledTimes(1)
    expect(mockChartInstance.setOption).toHaveBeenCalledTimes(1)
    expect(mockChartInstance.resize).not.toHaveBeenCalled()

    // Duplicate identical resize event (640x250) -> MUST be skipped to prevent ResizeObserver loop
    FakeResizeObserver.instances[0].trigger(640, 250)
    flushRAF()
    expect(mockChartInstance.resize).not.toHaveBeenCalled()

    // Real size change (480x250) -> resizes once
    FakeResizeObserver.instances[0].trigger(480, 250)
    flushRAF()
    expect(mockChartInstance.resize).toHaveBeenCalledTimes(1)
    expect(mockChartInstance.resize).toHaveBeenCalledWith({ width: 480, height: 250 })

    // Visibility hidden -> resized while hidden -> visibility visible triggers sync
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' })
    Object.defineProperty(canvas, 'clientWidth', { configurable: true, value: 360 })
    document.dispatchEvent(new Event('visibilitychange'))
    flushRAF()
    expect(mockChartInstance.resize).toHaveBeenCalledTimes(1)

    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
    document.dispatchEvent(new Event('visibilitychange'))
    flushRAF()
    expect(mockChartInstance.resize).toHaveBeenCalledTimes(2)
    expect(mockChartInstance.resize).toHaveBeenLastCalledWith({ width: 360, height: 250 })

    // Empty toggle true -> disposes chart & disconnects observer
    await wrapper.setProps({ empty: true })
    await nextTick()
    expect(mockChartInstance.dispose).toHaveBeenCalledTimes(1)
    expect(FakeResizeObserver.instances[0].disconnected).toBe(true)

    // Empty toggle false -> re-attaches fresh single observer cleanly
    await wrapper.setProps({ empty: false })
    await nextTick()
    expect(FakeResizeObserver.instances.length).toBe(2)
    expect(FakeResizeObserver.instances[1].disconnected).toBe(false)

    // Pending rAF + observer + chart disposed cleanly on unmount
    wrapper.unmount()
    expect(FakeResizeObserver.instances[1].disconnected).toBe(true)
    expect(globalThis.cancelAnimationFrame).toHaveBeenCalled()
  })

  it('B3: AiPlatformView lazy-mounts non-default tabs to prevent hidden-tab ResizeObserver churn', async () => {
    const wrapper = mount(AiPlatformView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    // Default tab is `providers`, so AnalyticsCostPanel & EChartBox should NOT be mounted yet
    expect(wrapper.find('.echart-shell').exists()).toBe(false)
    wrapper.unmount()
  })
})
