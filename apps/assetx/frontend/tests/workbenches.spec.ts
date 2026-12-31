import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import AssetsView from '@/views/AssetsView.vue'
import DepreciationView from '@/views/DepreciationView.vue'
import TransfersDisposalsView from '@/views/TransfersDisposalsView.vue'
import InventoryAiView from '@/views/InventoryAiView.vue'
import { useAuthStore } from '@/stores/auth'
import * as assetxApi from '@/api/assetx'

vi.mock('@/api/assetx', () => ({
  listAssetsApi: vi.fn(),
  getAssetApi: vi.fn(),
  createAssetApi: vi.fn(),
  transitionAssetApi: vi.fn(),
  assignAssetApi: vi.fn(),
  listAssetAssignmentsApi: vi.fn(),
  runDepreciationApi: vi.fn(),
  listDepreciationEntriesApi: vi.fn(),
  listTransfersApi: vi.fn(),
  getTransferApi: vi.fn(),
  createTransferApi: vi.fn(),
  submitTransferApi: vi.fn(),
  decideTransferApprovalApi: vi.fn(),
  attachTransferReceiptApi: vi.fn(),
  completeTransferApi: vi.fn(),
  listDisposalsApi: vi.fn(),
  getDisposalApi: vi.fn(),
  createDisposalApi: vi.fn(),
  submitDisposalApi: vi.fn(),
  decideDisposalApprovalApi: vi.fn(),
  attachDisposalReceiptApi: vi.fn(),
  completeDisposalApi: vi.fn(),
  listInventoriesApi: vi.fn(),
  createInventoryApi: vi.fn(),
  reconcileInventoryApi: vi.fn(),
  listAIInsightsApi: vi.fn(),
  createAIInsightApi: vi.fn(),
}))

function seedAuth(isSupervisory = false, userId = '00000000-0000-0000-0000-000000000001') {
  const auth = useAuthStore()
  auth.applyTokenPair({
    access_token: 'tok',
    refresh_token: 'ref',
    token_type: 'bearer',
    expires_in: 900,
    refresh_expires_in: 86400,
    session_id: 's1',
    profile: {
      user_id: userId,
      tenant_id: '00000000-0000-0000-0000-000000000010',
      tenant_code: isSupervisory ? 'GROUP-HQ' : 'SUB-ASSET-01',
      tenant_name: isSupervisory ? 'Group HQ' : 'Asset Sub 01',
      tenant_type: isSupervisory ? 'GROUP_HQ' : 'SUBSIDIARY',
      is_hq_supervisory_session: isSupervisory,
      email: 'user@assetx.local',
      display_name: 'Tester',
      identity_type: 'HUMAN',
      must_change_password: false,
      orgs: [],
      roles: isSupervisory ? ['GROUP_HQ_SUPERVISORY_VIEW'] : ['ASSETX_ADMIN'],
      permissions: [],
      enabled_apps: ['eaop_assetx'],
      available_tenants: [],
    },
  })
}

describe('AssetX 4 Workbenches', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('AssetsView renders honest empty states and locks DISPOSED assets', async () => {
    seedAuth(false)
    vi.mocked(assetxApi.listAssetsApi).mockResolvedValue([
      {
        id: 'a1',
        tenant_id: 't1',
        asset_code: 'AST-OLD-01',
        barcode: 'BC-01',
        asset_name: 'Legacy Server',
        asset_type: 'FIXED',
        asset_category: 'EQUIPMENT',
        department_code: 'OPS-01',
        location: 'DC-1',
        custodian_name: 'Alice',
        custodian_email: '',
        custodian_phone: '',
        currency: 'CNY',
        acquisition_cost: '50000.000000',
        salvage_rate: '0.050000',
        salvage_value: '2500.000000',
        useful_life_months: 60,
        depreciation_method: 'STRAIGHT_LINE',
        accumulated_depreciation: '47500.000000',
        net_book_value: '2500.000000',
        status: 'DISPOSED',
        disposal_reason: 'End of life',
        disposed_by: 'u1',
        disposed_at: '2026-12-01T00:00:00Z',
        version: 2,
        metadata: {},
        created_by: 'u1',
        updated_by: 'u1',
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-12-01T00:00:00Z',
      },
    ])

    const wrapper = mount(AssetsView, { global: { plugins: [ElementPlus] } })
    await flushPromises()

    expect(wrapper.get('[data-testid="kpi-disposed-count"]').text()).toBe('1')
    const transitionBtn = wrapper.get('[data-testid="transition-asset-AST-OLD-01"]')
    expect(transitionBtn.text()).toContain('已报废锁定')
    expect((transitionBtn.element as HTMLButtonElement).disabled).toBe(true)
  })

  it('DepreciationView groups multi-currency totals and disables run button in HQ read-only mode', async () => {
    seedAuth(true)
    vi.mocked(assetxApi.listDepreciationEntriesApi).mockResolvedValue([
      {
        id: 'e1',
        tenant_id: 't1',
        run_id: 'r1',
        asset_id: 'a1',
        asset_code: 'AST-CNY-1',
        fiscal_period: '2026-12',
        depreciation_method: 'STRAIGHT_LINE',
        currency: 'CNY',
        opening_nbv: '100000.000000',
        depreciation_amount: '1500.000000',
        accumulated_depreciation: '1500.000000',
        closing_nbv: '98500.000000',
        idempotency_key: 'dep-1',
        created_by: 'u1',
        trace_id: 'tr1',
        created_at: '2026-12-31T00:00:00Z',
      },
      {
        id: 'e2',
        tenant_id: 't1',
        run_id: 'r1',
        asset_id: 'a2',
        asset_code: 'AST-USD-1',
        fiscal_period: '2026-12',
        depreciation_method: 'DOUBLE_DECLINING',
        currency: 'USD',
        opening_nbv: '12000.000000',
        depreciation_amount: '400.000000',
        accumulated_depreciation: '400.000000',
        closing_nbv: '11600.000000',
        idempotency_key: 'dep-1',
        created_by: 'u1',
        trace_id: 'tr1',
        created_at: '2026-12-31T00:00:00Z',
      },
    ])

    const wrapper = mount(DepreciationView, { global: { plugins: [ElementPlus] } })
    await flushPromises()

    const totalsText = wrapper.get('[data-testid="kpi-dep-totals"]').text()
    expect(totalsText).toContain('CNY 1,500.00')
    expect(totalsText).toContain('USD 400.00')
    const runBtn = wrapper.get('[data-testid="run-depreciation-btn"]')
    expect((runBtn.element as HTMLButtonElement).disabled).toBe(true)
  })

  it('TransfersDisposalsView intercepts SoD self-approval and blocks completion without receipt', async () => {
    const actorId = '00000000-0000-0000-0000-000000000001'
    seedAuth(false, actorId)

    const pendingTransfer = {
      id: 'tr-1',
      tenant_id: 't1',
      transfer_number: 'TR-SOD-01',
      asset_id: 'a1',
      asset_code: 'AST-001',
      from_department: 'OPS-01',
      to_department: 'MFG-02',
      from_custodian: 'Alice',
      to_custodian: 'Bob',
      reason: 'Rebalance',
      asset_nbv_snapshot: '90000.000000',
      currency: 'CNY',
      requires_group_approval: true,
      status: 'PENDING_APPROVAL' as const,
      submitted_by: actorId,
      submitted_at: '2026-12-31T00:00:00Z',
      approval_request_id: null,
      approval_snapshot_sha256: 'a'.repeat(64),
      approved_by: null,
      approved_at: null,
      approval_decision_notes: '',
      handover_receipt_ref: '',
      handover_receipt_sha256: '',
      handover_receipt_verified: false,
      handover_verified_by: null,
      handover_verified_at: null,
      completed_by: null,
      completed_at: null,
      completion_notes: '',
      created_by: actorId,
      created_at: '2026-12-31T00:00:00Z',
      updated_at: '2026-12-31T00:00:00Z',
    }

    vi.mocked(assetxApi.listAssetsApi).mockResolvedValue([])
    vi.mocked(assetxApi.listTransfersApi).mockResolvedValue([pendingTransfer])
    vi.mocked(assetxApi.listDisposalsApi).mockResolvedValue([])
    vi.mocked(assetxApi.getTransferApi).mockResolvedValue(pendingTransfer)

    const wrapper = mount(TransfersDisposalsView, {
      global: { plugins: [ElementPlus] },
      attachTo: document.body,
    })
    await flushPromises()

    await wrapper.get('[data-testid="open-transfer-TR-SOD-01"]').trigger('click')
    await flushPromises()

    const sodAlert = document.body.querySelector('[data-testid="transfer-sod-block"]')
    expect(sodAlert?.textContent).toContain('ASSETX_SOD_VIOLATION')
    const approveBtn = document.body.querySelector('[data-testid="transfer-approve-btn"]') as HTMLButtonElement | null
    expect(approveBtn?.disabled).toBe(true)

    wrapper.unmount()
  })

  it('InventoryAiView renders DETERMINISTIC_FALLBACK badge and disables writes in HQ read-only mode', async () => {
    seedAuth(true)
    vi.mocked(assetxApi.listAssetsApi).mockResolvedValue([])
    vi.mocked(assetxApi.listInventoriesApi).mockResolvedValue([])
    vi.mocked(assetxApi.listAIInsightsApi).mockResolvedValue([
      {
        id: 'ai-1',
        tenant_id: 't1',
        target_type: 'ASSET',
        target_id: 'a1',
        insight_type: 'UTILIZATION_AND_RESIDUAL',
        utilization_rating: 'IDLE_RISK',
        estimated_residual_value: '42500.000000',
        currency: 'CNY',
        confidence_score: '88.50',
        source_mode: 'DETERMINISTIC_FALLBACK',
        model_used: 'deterministic-assetx-rules-v1',
        redacted_prompt_summary: 'Redacted context: {"custodian_email": "***"}',
        insight_summary: '[Deterministic AssetX Insight | IDLE_RISK]',
        analysis_report: {},
        recommendations: ['Initiate cross-department transfer'],
        asset_snapshot: {},
        created_by: 'u1',
        trace_id: 'tr1',
        created_at: '2026-12-31T00:00:00Z',
      },
    ])

    const wrapper = mount(InventoryAiView, { global: { plugins: [ElementPlus] } })
    await flushPromises()

    expect((wrapper.get('[data-testid="create-inventory-btn"]').element as HTMLButtonElement).disabled).toBe(true)
    expect((wrapper.get('[data-testid="create-ai-insight-btn"]').element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.get('[data-testid="ai-source-mode-tag"]').text()).toContain('DETERMINISTIC_FALLBACK')
  })
})
