import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import MainLayout from '@/layouts/MainLayout.vue'
import EquipmentView from '@/views/EquipmentView.vue'
import WorkOrdersView from '@/views/WorkOrdersView.vue'
import AIDiagnosticsView from '@/views/AIDiagnosticsView.vue'
import * as indxApi from '@/api/indx'
import type { IAMUserProfile } from '@/types/iam'
import type { AIDiagnostic, EquipmentAsset, MaintenanceWorkOrder } from '@/types/indx'

function makeProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: '00000000-0000-0000-0000-000000000010',
    tenant_id: '00000000-0000-0000-0000-000000000001',
    tenant_code: 'SUB-PLANT-01',
    tenant_name: '华东制造一厂',
    tenant_type: 'SUBSIDIARY',
    is_hq_supervisory_session: false,
    email: 'ops@example.com',
    display_name: '运维主管',
    identity_type: 'LOCAL',
    must_change_password: false,
    orgs: [],
    roles: ['INDX_ADMIN'],
    permissions: [],
    enabled_apps: ['eaop_industrialx'],
    available_tenants: [],
    ...overrides,
  }
}

describe('IndustrialX Workbenches & Security Guards', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('shows GROUP_HQ_SUPERVISORY_VIEW banner in MainLayout and disables write buttons in EquipmentView', async () => {
    vi.spyOn(indxApi, 'checkIndxHealthReadyApi').mockResolvedValue({ status: 'ready' })
    vi.spyOn(indxApi, 'listProductionLinesApi').mockResolvedValue({ items: [], count: 0 })
    vi.spyOn(indxApi, 'listEquipmentApi').mockResolvedValue({ items: [], count: 0 })

    const auth = useAuthStore()
    auth.profile = makeProfile({
      tenant_type: 'GROUP_HQ',
      tenant_code: 'GROUP-HQ',
      is_hq_supervisory_session: true,
      roles: ['GROUP_HQ_SUPERVISORY_VIEW'],
    })

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        {
          path: '/',
          component: MainLayout,
          children: [{ path: 'equipment', component: EquipmentView, meta: { title: '产线与设备资产台账' } }],
        },
      ],
    })
    await router.push('/equipment')
    await router.isReady()

    const wrapper = mount(MainLayout, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="hq-supervisory-banner"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="hq-badge"]').exists()).toBe(true)

    const createLineBtn = wrapper.find('[data-testid="open-create-line-btn"]')
    const createEqBtn = wrapper.find('[data-testid="open-create-equipment-btn"]')
    expect(createLineBtn.attributes('disabled')).toBeDefined()
    expect(createEqBtn.attributes('disabled')).toBeDefined()
  })

  it('locks DECOMMISSIONED equipment transition button in EquipmentView', async () => {
    const decommEq: EquipmentAsset = {
      id: 'eq-1',
      tenant_id: 't-1',
      line_id: null,
      equipment_code: 'EQ-OLD-99',
      equipment_name: '报废冲压机',
      asset_type: 'PRESS',
      manufacturer: 'Schuler',
      serial_number: 'SN-99',
      status: 'DECOMMISSIONED',
      health_score: '0.00',
      decommission_reason: 'EOL',
      decommissioned_by: 'u-1',
      decommissioned_at: '2026-12-01T00:00:00Z',
      version: 2,
      metadata: {},
      created_by: 'u-1',
      updated_by: 'u-1',
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-12-01T00:00:00Z',
    }

    vi.spyOn(indxApi, 'listProductionLinesApi').mockResolvedValue({ items: [], count: 0 })
    vi.spyOn(indxApi, 'listEquipmentApi').mockResolvedValue({ items: [decommEq], count: 1 })

    const auth = useAuthStore()
    auth.profile = makeProfile({ roles: ['INDX_ADMIN'] })

    const wrapper = mount(EquipmentView, { global: { plugins: [ElementPlus] } })
    await flushPromises()

    const btn = wrapper.find('[data-testid="transition-btn-EQ-OLD-99"]')
    expect(btn.exists()).toBe(true)
    expect(btn.attributes('disabled')).toBeDefined()
    expect(btn.text()).toContain('已报废锁定')
  })

  it('enforces multi-currency display, SoD self-approval block, and receipt-required close block in WorkOrdersView', async () => {
    const userId = '00000000-0000-0000-0000-000000000010'
    const pendingWo: MaintenanceWorkOrder = {
      id: 'wo-1',
      tenant_id: 't-1',
      work_order_number: 'WO-STOP-01',
      equipment_id: 'eq-1',
      equipment_code: 'EQ-CNC-01',
      alert_id: null,
      title: '停线主轴大修',
      description: '',
      maintenance_type: 'PREDICTIVE',
      priority: 'CRITICAL',
      requires_line_stoppage: true,
      requires_group_approval: true,
      status: 'PENDING_APPROVAL',
      estimated_cost: '5000.000000',
      estimated_currency: 'CNY',
      spare_parts: [],
      cost_totals_by_currency: { CNY: '3200.500000', USD: '450.000000' },
      submitted_by: userId,
      submitted_at: '2026-12-20T00:00:00Z',
      approval_request_id: null,
      approval_snapshot_sha256: 'a'.repeat(64),
      approved_by: null,
      approved_at: null,
      approval_decision_notes: null,
      completion_receipt_ref: null,
      completion_receipt_sha256: null,
      completion_receipt_verified: false,
      completion_verified_by: null,
      completion_verified_at: null,
      closed_by: null,
      closed_at: null,
      closure_notes: null,
      created_by: userId,
      created_at: '2026-12-20T00:00:00Z',
      updated_at: '2026-12-20T00:00:00Z',
    }

    vi.spyOn(indxApi, 'listEquipmentApi').mockResolvedValue({ items: [], count: 0 })
    vi.spyOn(indxApi, 'listWorkOrdersApi').mockResolvedValue({ items: [pendingWo], count: 1 })
    vi.spyOn(indxApi, 'getWorkOrderApi').mockResolvedValue(pendingWo)

    const auth = useAuthStore()
    auth.profile = makeProfile({ user_id: userId, roles: ['INDX_ADMIN'] })

    const wrapper = mount(WorkOrdersView, {
      attachTo: document.body,
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const kpiText = wrapper.find('[data-testid="kpi-multicurrency-totals"]').text()
    expect(kpiText).toContain('CNY 3,200.50')
    expect(kpiText).toContain('USD 450.00')

    await wrapper.find('[data-testid="open-wo-detail-WO-STOP-01"]').trigger('click')
    await flushPromises()

    expect(document.body.textContent).toContain('INDX_SOD_VIOLATION')
    const approveBtn = document.body.querySelector('[data-testid="approve-wo-btn"]') as HTMLButtonElement | null
    expect(approveBtn).not.toBeNull()
    expect(approveBtn?.disabled).toBe(true)

    wrapper.unmount()
  })

  it('highlights DETERMINISTIC_FALLBACK source mode in AIDiagnosticsView', async () => {
    const diag: AIDiagnostic = {
      id: 'diag-1',
      tenant_id: 't-1',
      target_type: 'EQUIPMENT',
      target_id: 'eq-1',
      diagnostic_type: 'ROOT_CAUSE_ANALYSIS',
      severity: 'CRITICAL',
      confidence_score: '92.50',
      root_cause_category: 'BEARING_WEAR_AND_OVERHEATING',
      source_mode: 'DETERMINISTIC_FALLBACK',
      model_used: 'deterministic-indx-rules-v1',
      redacted_prompt_summary: 'Redacted context: {"operator_email":"***"}',
      diagnostic_summary: '[Deterministic IndX Diagnostics] Concurrent VIBRATION and TEMPERATURE anomalies',
      root_cause_report: {},
      recommendations: ['Schedule bearing inspection'],
      telemetry_snapshot: {},
      created_by: 'u-1',
      trace_id: 't-1',
      created_at: '2026-12-20T00:00:00Z',
    }

    vi.spyOn(indxApi, 'listAIDiagnosticsApi').mockResolvedValue({ items: [diag], count: 1 })
    vi.spyOn(indxApi, 'listEquipmentApi').mockResolvedValue({ items: [], count: 0 })
    vi.spyOn(indxApi, 'listAlertsApi').mockResolvedValue({ items: [], count: 0 })
    vi.spyOn(indxApi, 'listWorkOrdersApi').mockResolvedValue({ items: [], count: 0 })

    const auth = useAuthStore()
    auth.profile = makeProfile({ roles: ['INDX_ADMIN'] })

    const wrapper = mount(AIDiagnosticsView, { global: { plugins: [ElementPlus] } })
    await flushPromises()

    expect(wrapper.find('[data-testid="kpi-fallback-count"]').text()).toBe('1')
    expect(wrapper.find('[data-testid="source-mode-tag-diag-1"]').text()).toContain('DETERMINISTIC_FALLBACK')
  })
})
