import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'

const mockHealth = vi.fn()
const mockListWorkflows = vi.fn()
const mockListRuns = vi.fn()
const mockGetGraph = vi.fn()
const mockGetSubtasks = vi.fn()
const mockGetMessages = vi.fn()
const mockGetCheckpoints = vi.fn()
const mockGetEvents = vi.fn()
const mockReviewPlan = vi.fn()
const mockCancelRun = vi.fn()

vi.mock('@/api/orchestration', () => ({
  checkOrchestrationHealthApi: (...a: unknown[]) => mockHealth(...a),
  listOrchWorkflowsApi: (...a: unknown[]) => mockListWorkflows(...a),
  listOrchRunsApi: (...a: unknown[]) => mockListRuns(...a),
  getOrchRunGraphApi: (...a: unknown[]) => mockGetGraph(...a),
  getOrchRunSubtasksApi: (...a: unknown[]) => mockGetSubtasks(...a),
  getOrchRunMessagesApi: (...a: unknown[]) => mockGetMessages(...a),
  getOrchRunCheckpointsApi: (...a: unknown[]) => mockGetCheckpoints(...a),
  getOrchRunEventsApi: (...a: unknown[]) => mockGetEvents(...a),
  reviewOrchPlanApprovalApi: (...a: unknown[]) => mockReviewPlan(...a),
  cancelOrchRunApi: (...a: unknown[]) => mockCancelRun(...a),
  createOrchWorkflowApi: vi.fn(),
  createOrchRunApi: vi.fn(),
  resumeOrchRunApi: vi.fn(),
  recoverStaleOrchRunsApi: vi.fn(),
}))

import OrchestrationView from '@/views/orchestration/OrchestrationView.vue'
import { useAuthStore } from '@/stores/auth'

describe('EAOP Console M5 Multi-Agent Orchestration Workbench', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()

    mockHealth.mockResolvedValue({ status: 'ready', service: 'EAOP-Multi-Agent-Orchestration', database: 'ok', redis: 'ok' })
    mockListWorkflows.mockResolvedValue([
      {
        id: 'wf-1',
        tenant_id: 't1',
        application_id: 'eaop_console',
        workflow_code: 'fin_close_planner',
        workflow_name: '财务关账规划执行',
        description: '',
        pattern: 'PLANNER_EXECUTOR',
        version: 1,
        graph_spec: { nodes: [] },
        model_policy: {},
        policy_permissions: [],
        budget_limit_decimal: '1.000000',
        budget_currency: 'USD',
        max_handoffs: 8,
        max_replans: 2,
        max_wall_seconds: 300,
        require_plan_approval: true,
        status: 'ACTIVE',
        created_by: 'u1',
        created_at: '2026-12-29T00:00:00Z',
        updated_at: '2026-12-29T00:00:00Z',
      },
    ])
    mockListRuns.mockResolvedValue({
      items: [
        {
          id: 'run-orch-001',
          tenant_id: 't1',
          workflow_id: 'wf-1',
          workflow_code: 'fin_close_planner',
          workflow_version: 1,
          pattern: 'PLANNER_EXECUTOR',
          user_id: 'u1',
          application_id: 'eaop_console',
          trace_id: 'agtr-123',
          idempotency_key: null,
          status: 'WAITING',
          waiting_reason: 'PLAN_APPROVAL',
          waiting_approval_id: 'plan-run-orch-001',
          goal: '月末关账并行核验',
          input_payload: {},
          plan_steps: [{ step_id: 'step_1', target_agent_code: 'reconcile_analyst' }],
          completed_node_ids: [],
          node_outputs: {},
          final_output: null,
          error_code: null,
          error_message: null,
          current_node_id: 'planner',
          current_checkpoint_id: 'chk-1',
          handoff_count: 0,
          max_handoffs: 8,
          replan_count: 0,
          max_replans: 2,
          worker_id: 'orch-1',
          fencing_token: 3,
          lease_expires_at: null,
          budget_limit_decimal: '1.000000',
          budget_currency: 'USD',
          planner_cost_decimal: '0.000100',
          subtask_cost_decimal: '0.000200',
          total_cost_decimal: '0.000300',
          cost_by_currency: { USD: '0.000300' },
          total_tokens: 130,
          is_readonly_session: false,
          plan_approval_status: 'PENDING',
          plan_requested_by: 'u1',
          plan_reviewed_by: null,
          plan_review_comment: null,
          plan_reviewed_at: null,
          started_at: '2026-12-29T00:00:00Z',
          completed_at: null,
          created_at: '2026-12-29T00:00:00Z',
          updated_at: '2026-12-29T00:00:00Z',
        },
      ],
      total: 1,
      page: 1,
      page_size: 20,
    })
    mockGetGraph.mockResolvedValue({
      run_id: 'run-orch-001',
      workflow_code: 'fin_close_planner',
      orchestration_mode: 'PLANNER_EXECUTOR',
      is_schema_preview: false,
      status: 'WAITING_APPROVAL',
      waiting_reason: 'PLAN_APPROVAL',
      plan_approval_status: 'PENDING',
      cost_by_currency: { USD: '0.000300' },
      total_tokens: 130,
      fencing_token: 3,
      nodes: [
        {
          id: 'step_1',
          label: '对账专家节点',
          node_type: 'AGENT',
          status: 'COMPLETED',
          order: 1,
          x: 20,
          y: 120,
          checkpoint_id: 'chk-1',
          latency_ms: 120,
          tokens: 80,
          m4_run_id: 'm4run-abc123',
          input_preview: { goal: '月末关账' },
          output_preview: { summary: '[REDACTED_PHONE]' },
          error_message: null,
          log_lines: [],
        },
      ],
      edges: [],
    })
    mockGetSubtasks.mockResolvedValue([
      {
        id: 'st-1',
        orch_run_id: 'run-orch-001',
        node_id: 'step_1',
        node_label: '对账专家节点',
        target_agent_id: 'ag-1',
        target_agent_code: 'reconcile_analyst',
        target_agent_version: 1,
        m4_run_id: 'm4run-abc123',
        idempotency_key: 'orch:run-orch-001:step_1:attempt1',
        attempt: 1,
        status: 'SUCCEEDED',
        effective_permissions: ['ai:agent:run'],
        input_summary: {},
        output_summary: {},
        m4_approval_id: null,
        cost_decimal: '0.000200',
        currency: 'USD',
        tokens: 80,
        latency_ms: 120,
        error_code: null,
        error_message: null,
        started_at: null,
        completed_at: null,
        created_at: '2026-12-29T00:00:00Z',
      },
    ])
    mockGetMessages.mockResolvedValue([
      {
        message_id: 'm-1',
        orch_run_id: 'run-orch-001',
        trace_id: 'agtr-123',
        tenant_id: 't1',
        from_node_id: 'planner',
        to_node_id: 'step_1',
        to_agent_run_id: 'm4run-abc123',
        message_type: 'TASK_DISPATCH',
        payload_schema_version: '1.0',
        payload: { phone: '[REDACTED_PHONE]' },
        artifact_refs: ['chk-1'],
        created_at: '2026-12-29T00:00:00Z',
      },
    ])
    mockGetCheckpoints.mockResolvedValue([
      {
        id: 'c-1',
        orch_run_id: 'run-orch-001',
        thread_id: 'run-orch-001',
        checkpoint_id: 'chk-1',
        parent_checkpoint_id: null,
        node_name: 'planner',
        step_number: 1,
        state_summary: { status: 'WAITING' },
        created_at: '2026-12-29T00:00:00Z',
      },
    ])
    mockGetEvents.mockResolvedValue([])
    mockReviewPlan.mockResolvedValue({
      id: 'run-orch-001',
      status: 'SUCCEEDED',
      waiting_reason: null,
      plan_approval_status: 'APPROVED',
      cost_by_currency: { USD: '0.000300' },
      total_tokens: 130,
      fencing_token: 4,
    })
  })

  it('renders live M5 topology, M4 sub-agent cross-link, A2A redacted messages, and invokes plan approval', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/orchestration', component: OrchestrationView },
        { path: '/agents', component: { template: '<div>Agents</div>' } },
      ],
    })
    await router.push('/orchestration')
    await router.isReady()

    const auth = useAuthStore()
    auth.applyTokenPair({
      access_token: 'tok',
      refresh_token: 'ref',
      token_type: 'bearer',
      expires_in: 900,
      refresh_expires_in: 604800,
      session_id: 's1',
      profile: {
        user_id: 'u2',
        tenant_id: 't1',
        tenant_code: 'sub_a',
        tenant_name: 'Sub A',
        tenant_type: 'SUBSIDIARY',
        is_hq_supervisory_session: false,
        email: 'approver@eaop.internal',
        display_name: 'Approver',
        identity_type: 'HUMAN',
        must_change_password: false,
        orgs: [],
        roles: ['APPROVER'],
        permissions: ['ai:orch:approve'],
        enabled_apps: ['eaop_iam'],
        available_tenants: [],
      },
    })

    const wrapper = mount(OrchestrationView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('M5 编排引擎在线')
    expect(wrapper.find('svg.graph-svg').exists()).toBe(true)
    expect(wrapper.text()).toContain('m4run-abc123')
    expect(wrapper.text()).toContain('0.000300 USD')
    expect(wrapper.text()).toContain('批准计划并续跑')

    const approveBtn = wrapper.findAll('button').find((b) => b.text().includes('批准计划并续跑'))
    expect(approveBtn).toBeTruthy()
    await approveBtn!.trigger('click')
    await flushPromises()
    expect(mockReviewPlan).toHaveBeenCalledWith(
      'run-orch-001',
      expect.objectContaining({ decision: 'APPROVED', auto_resume: true })
    )
  })
})
