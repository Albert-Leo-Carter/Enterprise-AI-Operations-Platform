import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import CreditLimitsView from '@/views/CreditLimitsView.vue'
import CasesView from '@/views/CasesView.vue'
import AIAssessmentsView from '@/views/AIAssessmentsView.vue'
import { useAuthStore } from '@/stores/auth'
import * as finxApi from '@/api/finx'
import type { IAMUserProfile } from '@/types/iam'

function buildProfile(overrides: Partial<IAMUserProfile> = {}): IAMUserProfile {
  return {
    user_id: '00000000-0000-0000-0000-000000000111',
    tenant_id: '00000000-0000-0000-0000-000000000001',
    tenant_code: 'SUB-SH-01',
    tenant_name: '上海子公司',
    tenant_type: 'SUBSIDIARY',
    is_hq_supervisory_session: false,
    email: 'admin@example.com',
    display_name: '风控主管',
    identity_type: 'LOCAL',
    must_change_password: false,
    orgs: [],
    roles: ['FINX_ADMIN'],
    permissions: [],
    enabled_apps: ['eaop_financex'],
    available_tenants: [],
    ...overrides,
  }
}

describe('FinanceX 4-Domain Workbenches', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.restoreAllMocks()
  })

  it('CreditLimitsView displays separate per-currency totals and disables writes in HQ supervisory mode', async () => {
    vi.spyOn(finxApi, 'listCreditLimitsApi').mockResolvedValue({
      items: [
        {
          id: 'lim-1',
          tenant_id: 't-1',
          customer_code: 'CUST-CN-01',
          customer_name: '华东电子',
          currency: 'CNY',
          credit_limit: '1000000.000000',
          utilized_amount: '250000.000000',
          reserved_amount: '0.000000',
          available_amount: '750000.000000',
          status: 'ACTIVE',
          risk_rating: 'LOW',
          version: 1,
          created_by: 'u-1',
          created_at: '2026-12-30T01:00:00Z',
          updated_at: '2026-12-30T01:00:00Z',
        },
        {
          id: 'lim-2',
          tenant_id: 't-1',
          customer_code: 'CUST-US-01',
          customer_name: '北美贸易',
          currency: 'USD',
          credit_limit: '200000.000000',
          utilized_amount: '50000.000000',
          reserved_amount: '0.000000',
          available_amount: '150000.000000',
          status: 'PENDING_UNFREEZE',
          risk_rating: 'MEDIUM',
          unfreeze_requested_by: '00000000-0000-0000-0000-000000000111',
          approval_snapshot_sha256: 'a'.repeat(64),
          version: 2,
          created_by: 'u-1',
          created_at: '2026-12-30T01:00:00Z',
          updated_at: '2026-12-30T01:00:00Z',
        },
      ],
      totals_by_currency: {
        CNY: {
          credit_limit: '1000000.000000',
          utilized_amount: '250000.000000',
          available_amount: '750000.000000',
        },
        USD: {
          credit_limit: '200000.000000',
          utilized_amount: '50000.000000',
          available_amount: '150000.000000',
        },
      },
    })

    const auth = useAuthStore()
    auth.profile = buildProfile({
      is_hq_supervisory_session: true,
      roles: ['GROUP_HQ_SUPERVISORY_VIEW'],
    })

    const wrapper = mount(CreditLimitsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="currency-total-CNY"]').text()).toContain('CNY 1,000,000.00')
    expect(wrapper.find('[data-testid="currency-total-USD"]').text()).toContain('USD 200,000.00')
    const createBtn = wrapper.find('[data-testid="create-credit-limit-btn"]')
    expect(createBtn.attributes('disabled')).toBeDefined()
  })

  it('CasesView blocks closing without verified receipt and blocks SoD self-approval', async () => {
    vi.spyOn(finxApi, 'listRiskCasesApi').mockResolvedValue([
      {
        id: 'case-1',
        tenant_id: 't-1',
        case_number: 'CASE-2026-001',
        customer_code: 'CUST-01',
        currency: 'CNY',
        amount: '500000.000000',
        risk_score: '88.00',
        severity: 'CRITICAL',
        status: 'PENDING_APPROVAL',
        receipt_verified: false,
        requires_approval: true,
        approval_snapshot_sha256: 'b'.repeat(64),
        submitted_by: '00000000-0000-0000-0000-000000000111',
        resolution_notes: '高风险复核',
        created_by: '00000000-0000-0000-0000-000000000111',
        created_at: '2026-12-30T01:00:00Z',
        updated_at: '2026-12-30T01:00:00Z',
      },
    ])
    vi.spyOn(finxApi, 'listRiskAlertsApi').mockResolvedValue([])

    const auth = useAuthStore()
    auth.profile = buildProfile()

    const wrapper = mount(CasesView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    // Click close button on case without verified receipt
    await wrapper.find('[data-testid="close-case-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.html()).toContain('FINX_RECEIPT_REQUIRED')
    expect(wrapper.find('[data-testid="submit-close-case-btn"]').attributes('disabled')).toBeDefined()

    // Click approval button as the same user who submitted the release request -> SoD intercepted
    await wrapper.find('[data-testid="case-approval-btn"]').trigger('click')
    await flushPromises()
    expect(wrapper.html()).toContain('FINX_SOD_VIOLATION')
    expect(wrapper.find('[data-testid="submit-case-approval-btn"]').attributes('disabled')).toBeDefined()
  })

  it('AIAssessmentsView displays DETERMINISTIC_FALLBACK badge and disables trigger in HQ mode', async () => {
    vi.spyOn(finxApi, 'listAIAssessmentsApi').mockResolvedValue([
      {
        id: 'ai-1',
        tenant_id: 't-1',
        target_type: 'CUSTOMER',
        target_id: 'CUST-01',
        assessment_type: 'ANTI_FRAUD',
        severity: 'HIGH',
        risk_score: '72.00',
        compliance_status: 'REVIEW_REQUIRED',
        source_mode: 'DETERMINISTIC_FALLBACK',
        model_used: 'finx-deterministic-v1',
        redacted_prompt_summary: 'customer=CUST-01 phone=138****8000',
        assessment_summary: '[Deterministic FinX Assessment | HIGH (72.00) | REVIEW_REQUIRED]',
        compliance_report: {
          findings: ['High risk alert present'],
          controls_checked: ['REALTIME_FRAUD_RULES'],
        },
        recommendations: ['Verify beneficiary ownership'],
        metrics_snapshot: {},
        created_by: 'u-1',
        trace_id: 'tr-1',
        created_at: '2026-12-30T01:00:00Z',
      },
    ])

    const auth = useAuthStore()
    auth.profile = buildProfile({
      is_hq_supervisory_session: true,
      roles: ['GROUP_HQ_SUPERVISORY_VIEW'],
    })

    const wrapper = mount(AIAssessmentsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="source-mode-DETERMINISTIC_FALLBACK"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="trigger-ai-assessment-btn"]').attributes('disabled')).toBeDefined()
  })
})
