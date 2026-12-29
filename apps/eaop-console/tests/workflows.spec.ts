import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const mockCheckWfHealth = vi.fn()
const mockListDefinitions = vi.fn()
const mockCreateDefinition = vi.fn()
const mockListInstances = vi.fn()
const mockGetInstanceDetail = vi.fn()
const mockStartInstance = vi.fn()
const mockRecoverInstance = vi.fn()
const mockCancelInstance = vi.fn()
const mockListApprovals = vi.fn()
const mockGetApprovalDetail = vi.fn()
const mockDecideApproval = vi.fn()
const mockDelegateApproval = vi.fn()

vi.mock('@/api/workflow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/workflow')>()
  return {
    ...actual,
    checkWfHealthApi: (...a: unknown[]) => mockCheckWfHealth(...a),
    listWorkflowDefinitionsApi: (...a: unknown[]) => mockListDefinitions(...a),
    createWorkflowDefinitionApi: (...a: unknown[]) => mockCreateDefinition(...a),
    listWorkflowInstancesApi: (...a: unknown[]) => mockListInstances(...a),
    getWorkflowInstanceDetailApi: (...a: unknown[]) => mockGetInstanceDetail(...a),
    startWorkflowInstanceApi: (...a: unknown[]) => mockStartInstance(...a),
    recoverWorkflowInstanceApi: (...a: unknown[]) => mockRecoverInstance(...a),
    cancelWorkflowInstanceApi: (...a: unknown[]) => mockCancelInstance(...a),
    listApprovalRequestsApi: (...a: unknown[]) => mockListApprovals(...a),
    getApprovalRequestDetailApi: (...a: unknown[]) => mockGetApprovalDetail(...a),
    decideApprovalRequestApi: (...a: unknown[]) => mockDecideApproval(...a),
    delegateApprovalRequestApi: (...a: unknown[]) => mockDelegateApproval(...a),
  }
})

vi.mock('@/api/iam', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/iam')>()
  return {
    ...actual,
    listPersonnelChangesApi: vi.fn().mockResolvedValue([]),
  }
})

import WorkflowsView from '@/views/workflows/WorkflowsView.vue'
import WorkflowDefinitionsInstancesPanel from '@/views/workflows/components/WorkflowDefinitionsInstancesPanel.vue'
import ApprovalCenterPanel from '@/views/workflows/components/ApprovalCenterPanel.vue'
import { wfClient } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type { ApprRequestRecord, WFDefinitionRecord, WFInstanceDetailRecord, WFInstanceRecord } from '@/types/workflow'

const USER_REVIEWER = '22222222-2222-2222-2222-222222222222'
const USER_REQUESTER = '33333333-3333-3333-3333-333333333333'
const USER_DELEGATE = '44444444-4444-4444-4444-444444444444'
const SAMPLE_SHA = 'a'.repeat(64)

function applyUser(opts: {
  userId?: string
  isSupervisory?: boolean
  roles?: string[]
  permissions?: string[]
  tenantType?: 'GROUP_HQ' | 'SUBSIDIARY'
} = {}) {
  const auth = useAuthStore()
  auth.applyTokenPair({
    access_token: 'tok-wf',
    refresh_token: 'ref-wf',
    token_type: 'bearer',
    expires_in: 900,
    refresh_expires_in: 604800,
    session_id: 'sid-wf',
    profile: {
      user_id: opts.userId ?? USER_REVIEWER,
      tenant_id: '11111111-1111-1111-1111-111111111111',
      tenant_code: 'sub_alpha',
      tenant_name: 'Alpha 子公司',
      tenant_type: opts.tenantType ?? 'SUBSIDIARY',
      is_hq_supervisory_session: opts.isSupervisory ?? false,
      email: 'reviewer@alpha.internal',
      display_name: 'Workflow Reviewer',
      identity_type: 'HUMAN',
      must_change_password: false,
      orgs: [],
      roles: opts.roles ?? ['TENANT_ADMIN', 'FINANCE_APPROVER'],
      permissions: opts.permissions ?? [
        'wf:definition:read',
        'wf:definition:manage',
        'wf:instance:read',
        'wf:instance:execute',
        'wf:instance:recover',
        'appr:request:read',
        'appr:request:decide',
        'appr:request:delegate',
      ],
      enabled_apps: ['eaop_iam', 'reconcilex'],
      available_tenants: [],
    },
  })
}

const SAMPLE_DEF: WFDefinitionRecord = {
  id: 'def-1',
  tenant_id: '11111111-1111-1111-1111-111111111111',
  workflow_code: 'finance_payment_dag',
  version: 2,
  name: '集团大额付款审批流',
  description: 'DAG 多级审批',
  engine_mode: 'DAG',
  source_app: 'reconcilex',
  status: 'PUBLISHED',
  nodes: [
    { node_id: 'start', node_type: 'START', name: '开始' },
    { node_id: 'appr_1', node_type: 'APPROVAL', name: '财务多级审批', approval_template_code: 'fin_pay_tpl' },
    { node_id: 'end', node_type: 'END', name: '结束' },
  ],
  edges: [
    { from_node: 'start', to_node: 'appr_1' },
    { from_node: 'appr_1', to_node: 'end' },
  ],
  default_timeout_seconds: 3600,
  max_concurrency: 20,
  created_by: USER_REQUESTER,
  created_at: '2026-12-29T08:00:00Z',
  updated_at: '2026-12-29T08:00:00Z',
}

function makeInstance(id: string, businessKey: string, status: WFInstanceRecord['status'] = 'WAITING_APPROVAL'): WFInstanceRecord {
  return {
    id,
    tenant_id: '11111111-1111-1111-1111-111111111111',
    definition_id: 'def-1',
    workflow_code: 'finance_payment_dag',
    workflow_version: 2,
    idempotency_key: `wf-key-${id}`,
    source_app: 'reconcilex',
    business_key: businessKey,
    status,
    current_node_id: 'appr_1',
    completed_nodes: ['start'],
    context: { amount: '125000.000000', currency: 'CNY' },
    output: {},
    waiting_approval_id: 'appr-req-1',
    fencing_token: 3,
    trace_id: `tr-${id}`,
    started_by: USER_REQUESTER,
    error_code: null,
    error_message: null,
    timeout_at: '2026-12-30T08:00:00Z',
    created_at: '2026-12-29T08:10:00Z',
    updated_at: '2026-12-29T08:10:05Z',
    completed_at: null,
  }
}

function makeApproval(
  id: string,
  opts: Partial<ApprRequestRecord> = {}
): ApprRequestRecord {
  return {
    id,
    tenant_id: '11111111-1111-1111-1111-111111111111',
    template_id: 'tpl-1',
    template_code: 'fin_pay_tpl',
    source_app: 'reconcilex',
    business_key: `PAY-${id}`,
    idempotency_key: `idemp-${id}`,
    workflow_instance_id: 'inst-1',
    title: `跨系统大额付款审批 ${id}`,
    amount: '125000.500000',
    currency: 'CNY',
    matched_tier_code: 'TIER_HIGH',
    snapshot_payload: { order_no: `ORD-${id}`, amount: '125000.500000' },
    snapshot_sha256: SAMPLE_SHA,
    status: 'PENDING',
    current_stage_order: 1,
    total_stages: 2,
    requested_by: USER_REQUESTER,
    requested_by_email: 'initiator@alpha.internal',
    callback_url: null,
    callback_status: 'NONE',
    trace_id: `tr-${id}`,
    expires_at: '2026-12-30T08:10:00Z',
    created_at: '2026-12-29T08:10:05Z',
    updated_at: '2026-12-29T08:10:05Z',
    completed_at: null,
    tasks: [
      {
        id: `task-${id}-1`,
        request_id: id,
        stage_order: 1,
        stage_name: '财务经理会签',
        stage_mode: 'COUNTERSIGN',
        required_approvals: 2,
        approved_count: 1,
        approver_roles: ['FINANCE_APPROVER', 'TENANT_ADMIN'],
        assignee_user_id: null,
        delegated_from_user_id: null,
        delegation_reason: null,
        status: 'PENDING',
        created_at: '2026-12-29T08:10:05Z',
        updated_at: '2026-12-29T08:10:05Z',
        completed_at: null,
      },
    ],
    decisions: [
      {
        id: `dec-${id}-1`,
        request_id: id,
        task_id: `task-${id}-1`,
        stage_order: 1,
        action: 'APPROVE',
        requested_by: USER_REQUESTER,
        reviewed_by: '55555555-5555-5555-5555-555555555555',
        reviewed_by_roles: ['FINANCE_APPROVER'],
        snapshot_sha256_verified: SAMPLE_SHA,
        comment: '初审金额核对无误',
        delegate_to_user_id: null,
        trace_id: `tr-dec-${id}`,
        created_at: '2026-12-29T08:15:00Z',
      },
    ],
    ...opts,
  }
}

describe('EAOP Console /workflows Workbench & Multi-Level Approval Center', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()

    mockCheckWfHealth.mockResolvedValue({
      status: 'ready',
      service: 'eaop-workflow-approval-api',
      database: 'ok',
      redis: 'ok',
    })
    mockListDefinitions.mockResolvedValue([SAMPLE_DEF])
    mockListInstances.mockResolvedValue([makeInstance('inst-1', 'PAY-2026-001', 'WAITING_APPROVAL')])
    mockGetInstanceDetail.mockImplementation(async (id: string): Promise<WFInstanceDetailRecord> => ({
      ...makeInstance(id, `PAY-${id}`, 'WAITING_APPROVAL'),
      checkpoints: [
        {
          id: `chk-${id}`,
          instance_id: id,
          step_index: 1,
          node_id: 'appr_1',
          status_at_checkpoint: 'WAITING_APPROVAL',
          fencing_token: 3,
          state_snapshot: { current_node_id: 'appr_1', completed_nodes: ['start'] },
          created_at: '2026-12-29T08:10:05Z',
        },
      ],
      events: [
        {
          id: `ev-${id}`,
          instance_id: id,
          from_status: 'RUNNING',
          to_status: 'WAITING_APPROVAL',
          node_id: 'appr_1',
          event_type: 'APPROVAL_REQUESTED',
          fencing_token: 3,
          actor_id: USER_REQUESTER,
          trace_id: `tr-${id}`,
          payload_redacted: {},
          created_at: '2026-12-29T08:10:05Z',
        },
      ],
    }))
    mockListApprovals.mockResolvedValue([makeApproval('appr-1')])
    mockGetApprovalDetail.mockImplementation(async (id: string) => makeApproval(id))
    mockDecideApproval.mockResolvedValue(makeApproval('appr-1', { status: 'APPROVED' }))
    mockDelegateApproval.mockResolvedValue(makeApproval('appr-1'))
    mockCancelInstance.mockResolvedValue(makeInstance('inst-1', 'PAY-2026-001', 'CANCELLED'))
  })

  it('verifies wfClient baseURL and nginx.conf /wf-api/ proxy + CON-01 403 block rules', () => {
    expect(wfClient.defaults.baseURL).toBe('/wf-api')
    expect(wfClient.defaults.headers['X-EAOP-App-Id']).toBe('eaop_console')

    const nginxConf = readFileSync(resolve(__dirname, '../nginx.conf'), 'utf-8')
    expect(nginxConf).toContain('location /wf-api/ {')
    expect(nginxConf).toContain('http://eaop-workflow-approval-api:8094;')

    const match = nginxConf.match(/location\s+~\s+([^\s{]+)\s*\{\s*return 403;/)
    expect(match).toBeTruthy()
    const regex = new RegExp(match![1])

    for (const blocked of [
      '/wf-api/metrics',
      '/wf-api/metrics/',
      '/wf-api/internal',
      '/wf-api/internal/',
      '/wf-api/api/v1/internal',
      '/wf-api/api/v1/internal/probe',
    ]) {
      expect(regex.test(blocked), `Expected 403 match for ${blocked}`).toBe(true)
    }

    for (const allowed of [
      '/wf-api/health/ready',
      '/wf-api/api/v1/workflows/definitions',
      '/wf-api/api/v1/workflows/instances',
      '/wf-api/api/v1/approvals/requests',
    ]) {
      expect(regex.test(allowed), `Expected allow for ${allowed}`).toBe(false)
    }
  })

  it('WorkflowsView shows honest offline empty state with zero fake data when /wf-api is unreachable', async () => {
    mockCheckWfHealth.mockRejectedValueOnce(new Error('ECONNREFUSED'))
    applyUser()

    const wrapper = mount(WorkflowsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('工作流引擎暂未连接')
    expect(wrapper.text()).toContain('严禁伪造假数据')
    expect(wrapper.text()).not.toContain('finance_payment_dag')
    expect(wrapper.text()).not.toContain('125000.500000')
    wrapper.unmount()
  })

  it('enforces HQ GROUP_HQ_SUPERVISORY_VIEW read-only banner and disables all write buttons', async () => {
    applyUser({
      isSupervisory: true,
      roles: ['GROUP_HQ_SUPERVISORY_VIEW'],
      tenantType: 'GROUP_HQ',
    })

    const wrapper = mount(WorkflowsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.find('.hq-supervisory-banner').exists()).toBe(true)
    expect(wrapper.text()).toContain('GROUP_HQ_SUPERVISORY_VIEW')

    const createDefBtn = wrapper.findAll('button').find((b) => b.text().includes('新建流程定义'))
    const startInstBtn = wrapper.findAll('button').find((b) => b.text().includes('发起实例'))
    const cancelBtn = wrapper.findAll('button').find((b) => b.text().trim() === '取消')
    expect(createDefBtn!.attributes('disabled')).toBeDefined()
    expect(startInstBtn!.attributes('disabled')).toBeDefined()
    expect(cancelBtn!.attributes('disabled')).toBeDefined()

    const approveBtn = wrapper.findAll('button').find((b) => b.text().trim() === '批准')
    const rejectBtn = wrapper.findAll('button').find((b) => b.text().trim() === '驳回')
    const delegateBtn = wrapper.findAll('button').find((b) => b.text().trim() === '转审')
    expect(approveBtn!.attributes('disabled')).toBeDefined()
    expect(rejectBtn!.attributes('disabled')).toBeDefined()
    expect(delegateBtn!.attributes('disabled')).toBeDefined()

    wrapper.unmount()
  })

  it('ApprovalCenterPanel enforces SoD self-approval frontend block and allows non-self approval with SHA-256 verification', async () => {
    const selfReq = makeApproval('appr-self', {
      title: '本人发起的审批单',
      requested_by: USER_REVIEWER,
      requested_by_email: 'reviewer@alpha.internal',
    })
    const otherReq = makeApproval('appr-other', {
      title: '他人发起的审批单',
      requested_by: USER_REQUESTER,
      requested_by_email: 'initiator@alpha.internal',
    })
    mockListApprovals.mockResolvedValueOnce([selfReq, otherReq])

    const wrapper = mount(ApprovalCenterPanel, {
      attachTo: document.body,
      props: {
        isReadonly: false,
        canDecideApprovals: true,
        canDelegateApprovals: true,
        currentUserId: USER_REVIEWER,
        currentUserRoles: ['FINANCE_APPROVER'],
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('SoD 禁自审')
    expect(wrapper.text()).toContain('125000.500000 CNY')
    expect(wrapper.text()).toContain(SAMPLE_SHA.slice(0, 16))
    expect(wrapper.text()).toContain('会签 1/2')

    const rows = wrapper.findAll('.el-table__body tbody tr')
    expect(rows.length).toBe(2)

    // Row 0 is self-requested -> approve & reject buttons must be disabled
    const selfApproveBtn = rows[0].findAll('button').find((b) => b.text().trim() === '批准')
    const selfRejectBtn = rows[0].findAll('button').find((b) => b.text().trim() === '驳回')
    expect(selfApproveBtn!.attributes('disabled')).toBeDefined()
    expect(selfRejectBtn!.attributes('disabled')).toBeDefined()

    // Row 1 is other-requested -> approve button is enabled
    const otherApproveBtn = rows[1].findAll('button').find((b) => b.text().trim() === '批准')
    expect(otherApproveBtn!.attributes('disabled')).toBeUndefined()
    await otherApproveBtn!.trigger('click')
    await flushPromises()

    // Confirmation dialog renders SHA-256 and submits decision with snapshot_sha256
    const confirmBtn = document.body.querySelector('.el-dialog .el-button--success') as HTMLButtonElement | null
    expect(confirmBtn).toBeTruthy()
    confirmBtn!.click()
    await flushPromises()

    expect(mockDecideApproval).toHaveBeenCalledWith(
      'appr-other',
      expect.objectContaining({
        action: 'APPROVE',
        snapshot_sha256: SAMPLE_SHA,
      })
    )

    wrapper.unmount()
  })

  it('ApprovalCenterPanel supports pagination and discards stale out-of-order decision drawer responses (race protection)', async () => {
    const manyApprovals = Array.from({ length: 14 }, (_, i) =>
      makeApproval(`appr-${i + 1}`, {
        title: `审批单 #${i + 1}`,
        business_key: `PAY-${i + 1}`,
      })
    )
    mockListApprovals.mockResolvedValueOnce(manyApprovals)

    let resolveSlowFirst!: (v: ApprRequestRecord) => void
    mockGetApprovalDetail.mockImplementation((id: string) => {
      if (id === 'appr-1') {
        return new Promise<ApprRequestRecord>((r) => {
          resolveSlowFirst = r
        })
      }
      return Promise.resolve(
        makeApproval('appr-2', {
          title: '最新选中的审批单 #2',
          business_key: 'PAY-2',
        })
      )
    })

    const wrapper = mount(ApprovalCenterPanel, {
      attachTo: document.body,
      props: {
        isReadonly: false,
        canDecideApprovals: true,
        canDelegateApprovals: true,
        currentUserId: USER_REVIEWER,
        currentUserRoles: ['FINANCE_APPROVER'],
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    // Pagination rendered and page 1 shows 10 rows out of 14
    expect(wrapper.find('.el-pagination').exists()).toBe(true)
    const rows = wrapper.findAll('.el-table__body tbody tr')
    expect(rows.length).toBe(10)

    // Trigger drawer for appr-1 (slow), then immediately appr-2 (fast)
    const drawerBtn1 = rows[0].findAll('button').find((b) => b.text().includes('决策流水'))
    const drawerBtn2 = rows[1].findAll('button').find((b) => b.text().includes('决策流水'))
    await drawerBtn1!.trigger('click')
    await drawerBtn2!.trigger('click')
    await flushPromises()

    expect(document.body.textContent).toContain('最新选中的审批单 #2')

    // Late resolution of appr-1 MUST be discarded
    resolveSlowFirst(makeApproval('appr-1', { title: '过期串显审批单 #1' }))
    await flushPromises()
    expect(document.body.textContent).toContain('最新选中的审批单 #2')
    expect(document.body.textContent).not.toContain('过期串显审批单 #1')

    wrapper.unmount()
  })

  it('WorkflowDefinitionsInstancesPanel guards Checkpoint drawer against out-of-order race and cancels non-terminal instance', async () => {
    const inst1 = makeInstance('inst-slow', 'BIZ-SLOW-1', 'RUNNING')
    const inst2 = makeInstance('inst-fast', 'BIZ-FAST-2', 'WAITING_APPROVAL')
    mockListInstances.mockResolvedValueOnce([inst1, inst2])

    let resolveSlowDetail!: (v: WFInstanceDetailRecord) => void
    mockGetInstanceDetail.mockImplementation((id: string) => {
      if (id === 'inst-slow') {
        return new Promise<WFInstanceDetailRecord>((r) => {
          resolveSlowDetail = r
        })
      }
      return Promise.resolve({
        ...inst2,
        checkpoints: [
          {
            id: 'chk-fast',
            instance_id: 'inst-fast',
            step_index: 2,
            node_id: 'fast_node_chk',
            status_at_checkpoint: 'WAITING_APPROVAL',
            fencing_token: 9,
            state_snapshot: { marker: 'FAST_OK' },
            created_at: '2026-12-29T08:11:00Z',
          },
        ],
        events: [],
      })
    })

    const wrapper = mount(WorkflowDefinitionsInstancesPanel, {
      attachTo: document.body,
      props: {
        isReadonly: false,
        canManageDefinitions: true,
        canExecuteInstances: true,
        canRecoverInstances: true,
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const chkBtns = wrapper.findAll('button').filter((b) => b.text().includes('检查点抽屉'))
    expect(chkBtns.length).toBe(2)

    await chkBtns[0].trigger('click')
    await chkBtns[1].trigger('click')
    await flushPromises()
    expect(document.body.textContent).toContain('fast_node_chk')

    resolveSlowDetail({
      ...inst1,
      checkpoints: [
        {
          id: 'chk-slow',
          instance_id: 'inst-slow',
          step_index: 1,
          node_id: 'stale_slow_node',
          status_at_checkpoint: 'RUNNING',
          fencing_token: 1,
          state_snapshot: {},
          created_at: '2026-12-29T08:10:00Z',
        },
      ],
      events: [],
    })
    await flushPromises()
    expect(document.body.textContent).toContain('fast_node_chk')
    expect(document.body.textContent).not.toContain('stale_slow_node')

    // Cancel instance flow
    vi.spyOn(ElMessageBox, 'prompt').mockResolvedValueOnce({ value: '单据撤销', action: 'confirm' } as never)
    const cancelBtns = wrapper.findAll('button').filter((b) => b.text().trim() === '取消')
    await cancelBtns[0].trigger('click')
    await flushPromises()
    expect(mockCancelInstance).toHaveBeenCalledWith('inst-slow', { reason: '单据撤销' })

    wrapper.unmount()
  })

  it('ApprovalCenterPanel delegation modal rejects delegating back to requester (SoD) and submits valid delegation', async () => {
    const req = makeApproval('appr-del', {
      requested_by: USER_REQUESTER,
    })
    mockListApprovals.mockResolvedValueOnce([req])

    const wrapper = mount(ApprovalCenterPanel, {
      attachTo: document.body,
      props: {
        isReadonly: false,
        canDecideApprovals: true,
        canDelegateApprovals: true,
        currentUserId: USER_REVIEWER,
        currentUserRoles: ['FINANCE_APPROVER'],
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const delegateBtn = wrapper.findAll('button').find((b) => b.text().trim() === '转审')
    await delegateBtn!.trigger('click')
    await flushPromises()

    const dialog = document.body.querySelector('.el-dialog') as HTMLElement
    expect(dialog).toBeTruthy()
    const inputs = dialog.querySelectorAll('input')
    const textarea = dialog.querySelector('textarea') as HTMLTextAreaElement
    const submitBtn = dialog.querySelector('.el-button--warning') as HTMLButtonElement

    // Attempt delegating back to original requester -> blocked client-side
    inputs[0].value = USER_REQUESTER
    inputs[0].dispatchEvent(new Event('input'))
    textarea.value = '尝试转回发起人'
    textarea.dispatchEvent(new Event('input'))
    await flushPromises()
    submitBtn.click()
    await flushPromises()
    expect(mockDelegateApproval).not.toHaveBeenCalled()

    // Valid delegation to another eligible approver
    inputs[0].value = USER_DELEGATE
    inputs[0].dispatchEvent(new Event('input'))
    textarea.value = '出差期间合规委托同级财务审批人'
    textarea.dispatchEvent(new Event('input'))
    await flushPromises()
    submitBtn.click()
    await flushPromises()
    expect(mockDelegateApproval).toHaveBeenCalledWith(
      'appr-del',
      expect.objectContaining({
        delegate_to_user_id: USER_DELEGATE,
        delegate_to_roles: ['FINANCE_APPROVER'],
        reason: '出差期间合规委托同级财务审批人',
      })
    )

    wrapper.unmount()
  })
})
