import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRouter: () => ({ push: vi.fn() }),
  }
})

vi.mock('@/api/portalHealth', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/portalHealth')>()
  return {
    ...actual,
    probeAllPortalServicesHealthApi: vi.fn().mockResolvedValue({
      reconcilex: { key: 'reconcilex', status: 'ONLINE', http_status: 200, latency_ms: 12, service_name: 'reconcilex-api', detail: 'db=ok', checked_at: '2026-12-31T00:00:00Z' },
      supplychainx: { key: 'supplychainx', status: 'ONLINE', http_status: 200, latency_ms: 15, service_name: 'eaop-supplychainx-api', detail: 'db=ok', checked_at: '2026-12-31T00:00:00Z' },
      financex: { key: 'financex', status: 'ONLINE', http_status: 200, latency_ms: 14, service_name: 'eaop-financex-api', detail: 'db=ok', checked_at: '2026-12-31T00:00:00Z' },
      industrialx: { key: 'industrialx', status: 'ONLINE', http_status: 200, latency_ms: 18, service_name: 'eaop-industrialx-api', detail: 'db=ok', checked_at: '2026-12-31T00:00:00Z' },
      assetx: { key: 'assetx', status: 'ONLINE', http_status: 200, latency_ms: 16, service_name: 'eaop-assetx-api', detail: 'db=ok', checked_at: '2026-12-31T00:00:00Z' },
      modelgate: { key: 'modelgate', status: 'ONLINE', http_status: 200, latency_ms: 9, service_name: 'eaop-modelgate-proxy', detail: 'redis=ok', checked_at: '2026-12-31T00:00:00Z' },
    }),
  }
})

import ApplicationsView from '@/views/applications/ApplicationsView.vue'
import OrchestrationView from '@/views/orchestration/OrchestrationView.vue'
import { useAuthStore } from '@/stores/auth'
import { useConsoleStore } from '@/stores/console'

describe('EAOP Console Core Views & Honest Data Compliance', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'tok',
      refresh_token: 'ref',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 's1',
      profile: {
        user_id: 'u1',
        tenant_id: 't1',
        tenant_code: 'group_hq',
        tenant_name: 'EAOP Group HQ',
        tenant_type: 'GROUP_HQ',
        is_hq_supervisory_session: false,
        email: 'hq@eaop.internal',
        display_name: 'HQ Admin',
        identity_type: 'HUMAN',
        must_change_password: false,
        orgs: [],
        roles: ['GROUP_ADMIN'],
        permissions: ['reconcilex:datasource:read'],
        enabled_apps: ['eaop_iam', 'reconcilex'],
        available_tenants: [],
      },
    })
  })

  it('renders all 5 GA business apps and Go ModelGate Proxy with zero PLANNED labels in Business Systems Center', async () => {
    const wrapper = mount(ApplicationsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('ReconcileX 跨系统智能对账平台')
    expect(text).toContain('SupplyChainX')
    expect(text).toContain('IndustrialX')
    expect(text).toContain('FinanceX')
    expect(text).toContain('AssetX')
    expect(text).toContain('ModelGate Proxy')
    expect(text).not.toContain('PLANNED')
  })

  it('defaults Multi-Agent Monitor to honest offline state when M5 is unreachable and toggles interactive schema preview', async () => {
    const wrapper = mount(OrchestrationView, {
      global: { plugins: [ElementPlus] },
    })
    expect(wrapper.text()).toContain('M5 编排服务暂未连接')
    expect(wrapper.find('svg.graph-svg').exists()).toBe(false)

    // Toggle explicit schema preview button
    const btn = wrapper.findAll('button').find((b) => b.text().includes('契约结构预览'))
    expect(btn).toBeTruthy()
    await btn!.trigger('click')

    expect(wrapper.find('svg.graph-svg').exists()).toBe(true)
    expect(wrapper.text()).toContain('非实时运行数据')
    expect(wrapper.findAll('g.graph-node').length).toBe(5)
  })

  it('toggles sidebar collapse and reduced motion preference cleanly', () => {
    const ui = useConsoleStore()
    expect(ui.sidebarCollapsed).toBe(false)
    ui.toggleSidebar()
    expect(ui.sidebarCollapsed).toBe(true)

    expect(ui.reducedMotion).toBe(false)
    ui.toggleReducedMotion()
    expect(ui.reducedMotion).toBe(true)
    expect(document.documentElement.getAttribute('data-motion')).toBe('reduced')
  })
})
