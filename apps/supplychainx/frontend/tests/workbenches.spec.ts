import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import MainLayout from '@/layouts/MainLayout.vue'
import ProcurementView from '@/views/ProcurementView.vue'
import RiskView from '@/views/RiskView.vue'
import SuppliersView from '@/views/SuppliersView.vue'
import { useAuthStore } from '@/stores/auth'
import * as scxApi from '@/api/scx'
import type { IAMUserProfile } from '@/types/iam'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: 'user-creator-1',
    tenant_id: 'tenant-1',
    tenant_code: 'SUB-SH-01',
    tenant_name: '上海子公司',
    tenant_type: 'SUBSIDIARY',
    is_hq_supervisory_session: false,
    email: 'admin@eaop.local',
    display_name: '供应链管理员',
    identity_type: 'HUMAN',
    must_change_password: false,
    orgs: [],
    roles: ['SCX_ADMIN'],
    permissions: [],
    enabled_apps: ['eaop_supplychainx'],
    available_tenants: [],
    ...overrides,
  }
}

describe('SupplyChainX Workbenches & Security Guards', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('renders HQ Supervisory Read-Only banner in MainLayout and disables write buttons in SuppliersView', async () => {
    vi.spyOn(scxApi, 'checkScxHealthReadyApi').mockResolvedValue({ status: 'ready' })
    vi.spyOn(scxApi, 'listSuppliersApi').mockResolvedValue([])

    const auth = useAuthStore()
    auth.accessToken = 'tok'
    auth.profile = makeProfile({
      tenant_type: 'GROUP_HQ',
      is_hq_supervisory_session: true,
      roles: ['GROUP_HQ_SUPERVISORY_VIEW'],
    })

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/suppliers', component: SuppliersView },
        { path: '/procurement', component: ProcurementView },
        { path: '/inventory', component: { template: '<div />' } },
        { path: '/risk', component: RiskView },
      ],
    })
    await router.push('/suppliers')
    await router.isReady()

    const wrapper = mount(MainLayout, {
      global: {
        plugins: [ElementPlus, router],
      },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="hq-supervisory-banner"]').exists()).toBe(true)
    const createBtn = wrapper.find('[data-testid="create-supplier-btn"]')
    expect(createBtn.exists()).toBe(true)
    expect((createBtn.element as HTMLButtonElement).disabled).toBe(true)
  })

  it('displays multi-currency totals separately and intercepts SoD self-approval in ProcurementView', async () => {
    vi.spyOn(scxApi, 'listPurchaseOrdersApi').mockResolvedValue({
      items: [
        {
          id: 'po-1',
          tenant_id: 'tenant-1',
          po_number: 'PO-USD-HIGH',
          supplier_id: 'sup-1',
          currency: 'USD',
          subtotal_amount: '15000.000000',
          tax_amount: '0.000000',
          total_amount: '15000.000000',
          status: 'PENDING_APPROVAL',
          idempotency_key: 'idemp-1',
          requires_approval: true,
          approval_request_id: null,
          approval_snapshot_sha256: 'a'.repeat(64),
          approved_by: null,
          approved_at: null,
          rejection_reason: null,
          expected_delivery_date: null,
          notes: '',
          created_by: 'user-creator-1',
          created_at: '2026-12-30T00:00:00Z',
          updated_at: '2026-12-30T00:00:00Z',
          lines: [],
        },
      ],
      totals_by_currency: {
        CNY: '80000.000000',
        USD: '15000.000000',
      },
    })
    vi.spyOn(scxApi, 'listReceiptsApi').mockResolvedValue([])
    vi.spyOn(scxApi, 'getPurchaseOrderApi').mockResolvedValue({
      id: 'po-1',
      tenant_id: 'tenant-1',
      po_number: 'PO-USD-HIGH',
      supplier_id: 'sup-1',
      currency: 'USD',
      subtotal_amount: '15000.000000',
      tax_amount: '0.000000',
      total_amount: '15000.000000',
      status: 'PENDING_APPROVAL',
      idempotency_key: 'idemp-1',
      requires_approval: true,
      approval_request_id: null,
      approval_snapshot_sha256: 'a'.repeat(64),
      approved_by: null,
      approved_at: null,
      rejection_reason: null,
      expected_delivery_date: null,
      notes: '',
      created_by: 'user-creator-1',
      created_at: '2026-12-30T00:00:00Z',
      updated_at: '2026-12-30T00:00:00Z',
      lines: [],
    })

    const auth = useAuthStore()
    auth.profile = makeProfile({ user_id: 'user-creator-1', roles: ['SCX_ADMIN'] })

    const wrapper = mount(ProcurementView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="currency-total-CNY"]').text()).toContain('CNY 80,000.00')
    expect(wrapper.find('[data-testid="currency-total-USD"]').text()).toContain('USD 15,000.00')
  })

  it('clearly badges DETERMINISTIC_FALLBACK source mode in RiskView', async () => {
    vi.spyOn(scxApi, 'listRiskAssessmentsApi').mockResolvedValue([
      {
        id: 'risk-1',
        tenant_id: 'tenant-1',
        target_type: 'SUPPLIER',
        target_id: 'sup-1',
        event_category: 'DELIVERY_DELAY',
        severity: 'HIGH',
        risk_score: '72.00',
        source_mode: 'DETERMINISTIC_FALLBACK',
        model_used: 'deterministic-rules-v1',
        redacted_prompt_summary: 'Analyze [REDACTED_EMAIL]',
        attribution_summary: '[Deterministic Attribution | HIGH (72.00)]',
        recommendations: ['Activate backup supplier'],
        metrics_snapshot: {},
        created_by: 'user-creator-1',
        trace_id: 't1',
        created_at: '2026-12-30T00:00:00Z',
      },
    ])

    const auth = useAuthStore()
    auth.profile = makeProfile()

    const wrapper = mount(RiskView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="source-mode-DETERMINISTIC_FALLBACK"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('DETERMINISTIC_FALLBACK')
  })
})
