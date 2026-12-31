import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const mockProbeAllPortalServices = vi.fn()
const mockCheckTaskFlowHealth = vi.fn()
const mockListTaskFlowJobs = vi.fn()
const mockListTaskFlowRuns = vi.fn()
const mockListTaskFlowDLQ = vi.fn()
const mockGetTaskFlowRunDetail = vi.fn()
const mockTriggerTaskFlowRun = vi.fn()
const mockPatchTaskFlowJobEnabled = vi.fn()
const mockCancelTaskFlowRun = vi.fn()
const mockRedriveTaskFlowDLQ = vi.fn()

const mockCheckDataSyncHealth = vi.fn()
const mockListDataSyncConnectors = vi.fn()
const mockListDataSyncPipelines = vi.fn()
const mockListDataSyncRuns = vi.fn()
const mockGetDataSyncRunDetail = vi.fn()
const mockTestDataSyncConnector = vi.fn()
const mockTriggerDataSyncPipelineRun = vi.fn()

vi.mock('@/api/portalHealth', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/portalHealth')>()
  return {
    ...actual,
    probeAllPortalServicesHealthApi: (...a: unknown[]) => mockProbeAllPortalServices(...a),
  }
})

vi.mock('@/api/taskflow', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/taskflow')>()
  return {
    ...actual,
    checkTaskFlowHealthApi: (...a: unknown[]) => mockCheckTaskFlowHealth(...a),
    listTaskFlowJobsApi: (...a: unknown[]) => mockListTaskFlowJobs(...a),
    listTaskFlowRunsApi: (...a: unknown[]) => mockListTaskFlowRuns(...a),
    listTaskFlowDLQApi: (...a: unknown[]) => mockListTaskFlowDLQ(...a),
    getTaskFlowRunDetailApi: (...a: unknown[]) => mockGetTaskFlowRunDetail(...a),
    triggerTaskFlowRunApi: (...a: unknown[]) => mockTriggerTaskFlowRun(...a),
    patchTaskFlowJobEnabledApi: (...a: unknown[]) => mockPatchTaskFlowJobEnabled(...a),
    cancelTaskFlowRunApi: (...a: unknown[]) => mockCancelTaskFlowRun(...a),
    redriveTaskFlowDLQApi: (...a: unknown[]) => mockRedriveTaskFlowDLQ(...a),
  }
})

vi.mock('@/api/datasync', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/datasync')>()
  return {
    ...actual,
    checkDataSyncHealthApi: (...a: unknown[]) => mockCheckDataSyncHealth(...a),
    listDataSyncConnectorsApi: (...a: unknown[]) => mockListDataSyncConnectors(...a),
    listDataSyncPipelinesApi: (...a: unknown[]) => mockListDataSyncPipelines(...a),
    listDataSyncRunsApi: (...a: unknown[]) => mockListDataSyncRuns(...a),
    getDataSyncRunDetailApi: (...a: unknown[]) => mockGetDataSyncRunDetail(...a),
    testDataSyncConnectorApi: (...a: unknown[]) => mockTestDataSyncConnector(...a),
    triggerDataSyncPipelineRunApi: (...a: unknown[]) => mockTriggerDataSyncPipelineRun(...a),
  }
})

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRouter: () => ({ push: vi.fn() }),
  }
})

import ApplicationsView from '@/views/applications/ApplicationsView.vue'
import TasksView from '@/views/tasks/TasksView.vue'
import { datasyncClient, taskflowClient } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type { PortalHealthProbeResult, PortalServiceKey } from '@/api/portalHealth'
import type { TaskFlowDeadLetter, TaskFlowJob, TaskFlowRun, TaskFlowRunDetailResponse } from '@/types/taskflow'
import type {
  DataSyncConnector,
  DataSyncPipeline,
  DataSyncRun,
  DataSyncRunDetailResponse,
} from '@/types/datasync'

const TENANT_ID = '11111111-1111-1111-1111-111111111111'
const USER_ID = '22222222-2222-2222-2222-222222222222'

function applyUser(opts: { isSupervisory?: boolean; enabledApps?: string[] } = {}) {
  const auth = useAuthStore()
  auth.applyTokenPair({
    access_token: 'tok-ga',
    refresh_token: 'ref-ga',
    token_type: 'bearer',
    expires_in: 900,
    refresh_expires_in: 604800,
    session_id: 'sid-ga',
    profile: {
      user_id: USER_ID,
      tenant_id: TENANT_ID,
      tenant_code: opts.isSupervisory ? 'group_hq' : 'sub_alpha',
      tenant_name: opts.isSupervisory ? 'EAOP 集团总部' : 'Alpha 子公司',
      tenant_type: opts.isSupervisory ? 'GROUP_HQ' : 'SUBSIDIARY',
      is_hq_supervisory_session: opts.isSupervisory ?? false,
      email: 'ops@eaop.internal',
      display_name: opts.isSupervisory ? 'HQ Supervisor' : 'Sub Ops Admin',
      identity_type: 'HUMAN',
      must_change_password: false,
      orgs: [],
      roles: opts.isSupervisory ? ['GROUP_HQ_SUPERVISORY_VIEW'] : ['TENANT_ADMIN'],
      permissions: [
        'reconcilex:datasource:read',
        'supplychainx:workspace:read',
        'financex:workspace:read',
        'industrialx:workspace:read',
        'assetx:workspace:read',
        'ai:model:read',
      ],
      enabled_apps: opts.enabledApps ?? [
        'eaop_iam',
        'reconcilex',
        'supplychainx',
        'financex',
        'industrialx',
        'assetx',
      ],
      available_tenants: [],
    },
  })
}

function makeProbeMap(status: 'ONLINE' | 'OFFLINE'): Record<PortalServiceKey, PortalHealthProbeResult> {
  const keys: PortalServiceKey[] = [
    'reconcilex',
    'supplychainx',
    'financex',
    'industrialx',
    'assetx',
    'modelgate',
  ]
  const out = {} as Record<PortalServiceKey, PortalHealthProbeResult>
  for (const key of keys) {
    out[key] = {
      key,
      status,
      http_status: status === 'ONLINE' ? 200 : null,
      latency_ms: status === 'ONLINE' ? 14 : null,
      service_name: `eaop-${key}`,
      detail: status === 'ONLINE' ? 'postgres=ok · redis=ok' : '服务暂未启动或 /health/ready 探针不可达',
      checked_at: '2026-12-31T04:00:00Z',
    }
  }
  return out
}

function makeTaskFlowJob(id: string, name: string): TaskFlowJob {
  return {
    id,
    tenant_id: TENANT_ID,
    name,
    description: 'Nightly settlement job',
    schedule_type: 'CRON',
    cron_expr: '0 2 * * *',
    executor_type: 'HTTP_WEBHOOK',
    target_url: 'https://internal.eaop.local/hook',
    http_method: 'POST',
    max_retries: 3,
    retry_backoff_seconds: 10,
    timeout_seconds: 30,
    max_concurrency: 5,
    enabled: true,
    next_run_at: '2026-12-31T02:00:00Z',
    created_by: USER_ID,
    created_at: '2026-12-30T10:00:00Z',
    updated_at: '2026-12-30T10:00:00Z',
  }
}

function makeTaskFlowRun(id: string, status: TaskFlowRun['status'] = 'RUNNING'): TaskFlowRun {
  return {
    id,
    tenant_id: TENANT_ID,
    job_id: 'job-1',
    trigger_type: 'MANUAL',
    status,
    idempotency_key: `idem-${id}`,
    attempt: 1,
    max_retries: 3,
    fencing_token: 42,
    scheduled_for: '2026-12-31T03:00:00Z',
    started_at: '2026-12-31T03:00:01Z',
    trace_id: `tr-${id}`,
    created_by: USER_ID,
    created_at: '2026-12-31T03:00:00Z',
    updated_at: '2026-12-31T03:00:01Z',
  }
}

function makeTaskFlowDLQ(id: string): TaskFlowDeadLetter {
  return {
    id,
    tenant_id: TENANT_ID,
    job_id: 'job-1',
    run_id: 'run-failed-1',
    error_message: 'Upstream 504 timeout after 3 attempts',
    attempts: 3,
    status: 'PENDING_REDRIVE',
    created_at: '2026-12-31T02:30:00Z',
    updated_at: '2026-12-31T02:30:00Z',
  }
}

function makeDataSyncConnector(id: string, name: string): DataSyncConnector {
  return {
    id,
    tenant_id: TENANT_ID,
    name,
    protocol: 'HTTP_REST',
    endpoint: 'https://erp.partner.example.com/api/orders',
    has_credentials: true,
    config: {},
    enabled: true,
    created_by: USER_ID,
    created_at: '2026-12-30T09:00:00Z',
    updated_at: '2026-12-30T09:00:00Z',
  }
}

function makeDataSyncPipeline(id: string, name: string): DataSyncPipeline {
  return {
    id,
    tenant_id: TENANT_ID,
    name,
    source_connector_id: 'conn-1',
    max_concurrency: 8,
    channel_buffer_size: 32,
    batch_size: 500,
    max_payload_bytes: 10485760,
    timeout_seconds: 60,
    checkpoint_field: 'cursor',
    checkpoint_cursor: 'cur-0099',
    decimal_fields: ['amount'],
    enabled: true,
    created_by: USER_ID,
    created_at: '2026-12-30T09:10:00Z',
    updated_at: '2026-12-30T09:10:00Z',
  }
}

function makeDataSyncRun(id: string): DataSyncRun {
  return {
    id,
    tenant_id: TENANT_ID,
    pipeline_id: 'pipe-1',
    idempotency_key: `ds-idem-${id}`,
    payload_hash: 'sha256-abc',
    status: 'SUCCEEDED',
    start_cursor: 'cur-0001',
    end_cursor: 'cur-0099',
    records_processed: 1200,
    bytes_processed: 524288,
    batches_completed: 3,
    decimal_checksum: '987654.321000',
    triggered_by: USER_ID,
    trace_id: `ds-tr-${id}`,
    started_at: '2026-12-31T03:15:00Z',
    finished_at: '2026-12-31T03:15:12Z',
  }
}

describe('EAOP Console GA Portal — Nginx CON-01, /applications & /tasks', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()

    mockProbeAllPortalServices.mockResolvedValue(makeProbeMap('ONLINE'))
    mockCheckTaskFlowHealth.mockResolvedValue({ status: 'ready', service: 'eaop-taskflow-api' })
    mockListTaskFlowJobs.mockResolvedValue([makeTaskFlowJob('job-1', 'T+1 资金清算调度')])
    mockListTaskFlowRuns.mockResolvedValue([
      makeTaskFlowRun('run-slow', 'RUNNING'),
      makeTaskFlowRun('run-fast', 'SUCCEEDED'),
    ])
    mockListTaskFlowDLQ.mockResolvedValue([makeTaskFlowDLQ('dlq-1')])
    mockTriggerTaskFlowRun.mockResolvedValue({ run: makeTaskFlowRun('run-new'), idempotency_replayed: false })
    mockRedriveTaskFlowDLQ.mockResolvedValue({ dead_letter: makeTaskFlowDLQ('dlq-1'), run: makeTaskFlowRun('run-redriven') })

    mockCheckDataSyncHealth.mockResolvedValue({ status: 'ready', service: 'eaop-datasync-api' })
    mockListDataSyncConnectors.mockResolvedValue([makeDataSyncConnector('conn-1', 'ERP 订单流连接器')])
    mockListDataSyncPipelines.mockResolvedValue([makeDataSyncPipeline('pipe-1', '订单增量流式同步')])
    mockListDataSyncRuns.mockResolvedValue([
      makeDataSyncRun('ds-run-slow'),
      makeDataSyncRun('ds-run-fast'),
    ])
    mockTriggerDataSyncPipelineRun.mockResolvedValue(makeDataSyncRun('ds-run-new'))
  })

  it('verifies taskflowClient/datasyncClient config and nginx.conf proxies + CON-01 403 regex', () => {
    expect(taskflowClient.defaults.baseURL).toBe('/taskflow-api')
    expect(taskflowClient.defaults.headers['X-EAOP-App-Id']).toBe('eaop_console')
    expect(datasyncClient.defaults.baseURL).toBe('/datasync-api')
    expect(datasyncClient.defaults.headers['X-EAOP-App-Id']).toBe('eaop_console')

    const nginxConf = readFileSync(resolve(__dirname, '../nginx.conf'), 'utf-8')
    expect(nginxConf).toContain('location /taskflow-api/ {')
    expect(nginxConf).toContain('http://eaop-taskflow-api:8110;')
    expect(nginxConf).toContain('location /datasync-api/ {')
    expect(nginxConf).toContain('http://eaop-datasync-api:8111;')
    expect(nginxConf).toContain('location = /portal-health/modelgate {')

    const match = nginxConf.match(/location\s+~\s+([^\s{]+)\s*\{\s*return 403;/)
    expect(match).toBeTruthy()
    const regex = new RegExp(match![1])

    for (const blocked of [
      '/taskflow-api/metrics',
      '/taskflow-api/metrics/',
      '/taskflow-api/internal',
      '/taskflow-api/internal/',
      '/taskflow-api/api/v1/internal',
      '/taskflow-api/api/v1/internal/probe',
      '/datasync-api/metrics',
      '/datasync-api/metrics/',
      '/datasync-api/internal',
      '/datasync-api/internal/',
      '/datasync-api/api/v1/internal',
      '/datasync-api/api/v1/internal/probe',
    ]) {
      expect(regex.test(blocked), `Expected 403 match for ${blocked}`).toBe(true)
    }

    for (const allowed of [
      '/taskflow-api/health/ready',
      '/taskflow-api/api/v1/taskflow/jobs',
      '/taskflow-api/api/v1/taskflow/runs',
      '/taskflow-api/api/v1/taskflow/dlq',
      '/datasync-api/health/ready',
      '/datasync-api/api/v1/datasync/connectors',
      '/datasync-api/api/v1/datasync/pipelines',
      '/datasync-api/api/v1/datasync/sync-runs',
    ]) {
      expect(regex.test(allowed), `Expected allow for ${allowed}`).toBe(false)
    }
  })

  it('ApplicationsView lights up 5 GA business apps + ModelGate Proxy online and shows honest offline state when unreachable', async () => {
    applyUser()
    const onlineWrapper = mount(ApplicationsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const onlineText = onlineWrapper.text()
    expect(onlineText).toContain('ReconcileX')
    expect(onlineText).toContain(':8088')
    expect(onlineText).toContain('SupplyChainX')
    expect(onlineText).toContain(':8101')
    expect(onlineText).toContain('FinanceX')
    expect(onlineText).toContain(':8102')
    expect(onlineText).toContain('IndustrialX')
    expect(onlineText).toContain(':8103')
    expect(onlineText).toContain('AssetX')
    expect(onlineText).toContain(':8104')
    expect(onlineText).toContain('ModelGate Proxy')
    expect(onlineText).toContain(':8112')
    expect(onlineText).toContain('5 / 5')
    expect(onlineText).not.toContain('PLANNED')
    expect(onlineWrapper.find('.offline-honest-banner').exists()).toBe(false)
    onlineWrapper.unmount()

    // Now test honest offline empty state
    mockProbeAllPortalServices.mockResolvedValueOnce(makeProbeMap('OFFLINE'))
    const offlineWrapper = mount(ApplicationsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(offlineWrapper.find('.offline-honest-banner').exists()).toBe(true)
    expect(offlineWrapper.text()).toContain('0 / 5')
    expect(offlineWrapper.text()).toContain('OFFLINE · 离线')
    offlineWrapper.unmount()
  })

  it('TasksView displays honest offline empty states when TaskFlow & DataSync are unreachable', async () => {
    mockCheckTaskFlowHealth.mockRejectedValueOnce(new Error('ECONNREFUSED'))
    mockCheckDataSyncHealth.mockRejectedValueOnce(new Error('ECONNREFUSED'))
    applyUser()

    const wrapper = mount(TasksView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('TaskFlow :8110 OFFLINE')
    expect(wrapper.text()).toContain('DataSync :8111 OFFLINE')
    expect(wrapper.text()).toContain('Go TaskFlow 引擎暂未连接')
    expect(wrapper.text()).toContain('Go DataSync 引擎暂未连接')
    expect(wrapper.text()).not.toContain('T+1 资金清算调度')
    expect(wrapper.text()).not.toContain('ERP 订单流连接器')
    wrapper.unmount()
  })

  it('TasksView enforces HQ GROUP_HQ_SUPERVISORY_VIEW read-only banner and disables all write buttons', async () => {
    applyUser({ isSupervisory: true })

    const wrapper = mount(TasksView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.find('.hq-supervisory-banner').exists()).toBe(true)
    expect(wrapper.text()).toContain('GROUP_HQ_SUPERVISORY_VIEW')

    const writeLabels = ['幂等触发', '停用', '取消运行', '死信重投', '测试连通', '幂等触发同步']
    for (const label of writeLabels) {
      const btn = wrapper.findAll('button').find((b) => b.text().trim() === label)
      expect(btn, `Write button "${label}" should be present`).toBeTruthy()
      expect(btn!.attributes('disabled'), `Write button "${label}" must be disabled in HQ read-only mode`).toBeDefined()
    }
    wrapper.unmount()
  })

  it('TasksView discards stale out-of-order TaskFlow & DataSync drawer responses (race anti-bleed guard)', async () => {
    applyUser()

    let resolveSlowTf!: (v: TaskFlowRunDetailResponse) => void
    mockGetTaskFlowRunDetail.mockImplementation((id: string) => {
      if (id === 'run-slow') {
        return new Promise<TaskFlowRunDetailResponse>((r) => {
          resolveSlowTf = r
        })
      }
      return Promise.resolve({
        run: makeTaskFlowRun('run-fast', 'SUCCEEDED'),
        execution_logs: [
          {
            id: 'log-fast',
            tenant_id: TENANT_ID,
            job_id: 'job-1',
            run_id: 'run-fast',
            attempt: 1,
            fencing_token: 42,
            event_type: 'RUN_SUCCEEDED',
            message: '最新选中 TaskFlow 执行日志',
            created_at: '2026-12-31T03:00:05Z',
          },
        ],
      })
    })

    let resolveSlowDs!: (v: DataSyncRunDetailResponse) => void
    mockGetDataSyncRunDetail.mockImplementation((id: string) => {
      if (id === 'ds-run-slow') {
        return new Promise<DataSyncRunDetailResponse>((r) => {
          resolveSlowDs = r
        })
      }
      return Promise.resolve({
        run: { ...makeDataSyncRun('ds-run-fast'), decimal_checksum: '777777.888888' },
        batches: [
          {
            id: 'batch-fast',
            tenant_id: TENANT_ID,
            run_id: 'ds-run-fast',
            pipeline_id: 'pipe-1',
            batch_seq: 1,
            records_in_batch: 500,
            bytes_in_batch: 120000,
            checkpoint_cursor: 'cur-fast-latest',
            decimal_sum: '777777.888888',
            status: 'COMMITTED',
            trace_id: 'ds-tr-fast',
            created_at: '2026-12-31T03:15:10Z',
          },
        ],
      })
    })

    const wrapper = mount(TasksView, {
      attachTo: document.body,
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    // 1. Race test on TaskFlow Run Detail Drawer
    const detailBtns = wrapper.findAll('button').filter((b) => b.text().trim() === '详情抽屉')
    expect(detailBtns.length).toBeGreaterThanOrEqual(4) // 2 TaskFlow + 2 DataSync
    await detailBtns[0].trigger('click')
    await detailBtns[1].trigger('click')
    await flushPromises()

    expect(document.body.textContent).toContain('最新选中 TaskFlow 执行日志')

    resolveSlowTf({
      run: makeTaskFlowRun('run-slow', 'FAILED'),
      execution_logs: [
        {
          id: 'log-stale',
          tenant_id: TENANT_ID,
          job_id: 'job-1',
          run_id: 'run-slow',
          attempt: 1,
          fencing_token: 41,
          event_type: 'RUN_FAILED',
          message: '过期串显 TaskFlow 日志',
          created_at: '2026-12-31T03:00:02Z',
        },
      ],
    })
    await flushPromises()

    expect(document.body.textContent).toContain('最新选中 TaskFlow 执行日志')
    expect(document.body.textContent).not.toContain('过期串显 TaskFlow 日志')

    // 2. Race test on DataSync Run Detail Drawer
    await detailBtns[2].trigger('click')
    await detailBtns[3].trigger('click')
    await flushPromises()

    expect(document.body.textContent).toContain('cur-fast-latest')

    resolveSlowDs({
      run: { ...makeDataSyncRun('ds-run-slow'), decimal_checksum: '111111.000000' },
      batches: [
        {
          id: 'batch-stale',
          tenant_id: TENANT_ID,
          run_id: 'ds-run-slow',
          pipeline_id: 'pipe-1',
          batch_seq: 1,
          records_in_batch: 10,
          bytes_in_batch: 1000,
          checkpoint_cursor: 'cur-stale-bleed',
          decimal_sum: '111111.000000',
          status: 'COMMITTED',
          trace_id: 'ds-tr-slow',
          created_at: '2026-12-31T03:15:02Z',
        },
      ],
    })
    await flushPromises()

    expect(document.body.textContent).toContain('cur-fast-latest')
    expect(document.body.textContent).not.toContain('cur-stale-bleed')

    wrapper.unmount()
  })
})
