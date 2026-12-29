import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ElementPlus from 'element-plus'
import { AxiosError, AxiosHeaders } from 'axios'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const mockCheckDataHealth = vi.fn()
const mockListConnectors = vi.fn()
const mockGetConnector = vi.fn()
const mockCreateConnector = vi.fn()
const mockTriggerSync = vi.fn()
const mockListSyncRuns = vi.fn()
const mockSearchAssets = vi.fn()
const mockGetAsset = vi.fn()
const mockListAssetVersions = vi.fn()
const mockListPolicies = vi.fn()
const mockListAuditEvents = vi.fn()
const mockListQualityRules = vi.fn()
const mockListQualityRuns = vi.fn()
const mockRegisterNode = vi.fn()
const mockRegisterEdge = vi.fn()
const mockQueryImpact = vi.fn()
const mockQueryProvenance = vi.fn()

vi.mock('@/api/dataPlatform', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/dataPlatform')>()
  return {
    ...actual,
    checkDataPlatformHealthApi: (...a: unknown[]) => mockCheckDataHealth(...a),
    listConnectorsApi: (...a: unknown[]) => mockListConnectors(...a),
    getConnectorApi: (...a: unknown[]) => mockGetConnector(...a),
    createConnectorApi: (...a: unknown[]) => mockCreateConnector(...a),
    triggerConnectorSyncApi: (...a: unknown[]) => mockTriggerSync(...a),
    listSyncRunsApi: (...a: unknown[]) => mockListSyncRuns(...a),
    searchMetadataAssetsApi: (...a: unknown[]) => mockSearchAssets(...a),
    getMetadataAssetApi: (...a: unknown[]) => mockGetAsset(...a),
    listMetadataAssetVersionsApi: (...a: unknown[]) => mockListAssetVersions(...a),
    listClassificationPoliciesApi: (...a: unknown[]) => mockListPolicies(...a),
    listGovernanceAuditEventsApi: (...a: unknown[]) => mockListAuditEvents(...a),
    listQualityRulesApi: (...a: unknown[]) => mockListQualityRules(...a),
    listQualityRunsApi: (...a: unknown[]) => mockListQualityRuns(...a),
    registerLineageNodeApi: (...a: unknown[]) => mockRegisterNode(...a),
    registerLineageEdgeApi: (...a: unknown[]) => mockRegisterEdge(...a),
    queryLineageImpactApi: (...a: unknown[]) => mockQueryImpact(...a),
    queryLineageProvenanceApi: (...a: unknown[]) => mockQueryProvenance(...a),
  }
})

vi.mock('@/api/ragMemory', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/ragMemory')>()
  return {
    ...actual,
    checkRagEngineHealthApi: vi.fn().mockResolvedValue({ status: 'ready' }),
    listKnowledgeBasesApi: vi.fn().mockResolvedValue([{ id: 'kb-1' }, { id: 'kb-2' }]),
    listToolsApi: vi.fn().mockResolvedValue([{ id: 'tool-1' }]),
  }
})

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRouter: () => ({ push: vi.fn() }),
  }
})

import DataAssetsView from '@/views/data-assets/DataAssetsView.vue'
import DataIntegrationPanel from '@/views/data-assets/components/DataIntegrationPanel.vue'
import DataMetadataPanel from '@/views/data-assets/components/DataMetadataPanel.vue'
import DataQualityPanel from '@/views/data-assets/components/DataQualityPanel.vue'
import DataLineagePanel from '@/views/data-assets/components/DataLineagePanel.vue'
import { dataClient } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type {
  AssetVersionRecord,
  ConnectorRecord,
  LineageAnalysisResult,
  MetadataAssetRecord,
  QualityRunLogRecord,
} from '@/types/dataPlatform'

const TENANT_ID = '11111111-1111-1111-1111-111111111111'
const USER_ID = '22222222-2222-2222-2222-222222222222'

function applyUser(opts: {
  isSupervisory?: boolean
  roles?: string[]
  permissions?: string[]
  tenantType?: 'GROUP_HQ' | 'SUBSIDIARY'
} = {}) {
  const auth = useAuthStore()
  auth.applyTokenPair({
    access_token: 'tok-data',
    refresh_token: 'ref-data',
    token_type: 'bearer',
    expires_in: 900,
    refresh_expires_in: 604800,
    session_id: 'sid-data',
    profile: {
      user_id: USER_ID,
      tenant_id: TENANT_ID,
      tenant_code: 'sub_alpha',
      tenant_name: 'Alpha 子公司',
      tenant_type: opts.tenantType ?? 'SUBSIDIARY',
      is_hq_supervisory_session: opts.isSupervisory ?? false,
      email: 'data.admin@alpha.internal',
      display_name: 'Data Admin',
      identity_type: 'HUMAN',
      must_change_password: false,
      orgs: [],
      roles: opts.roles ?? ['TENANT_ADMIN', 'DATA_PLATFORM_ADMIN'],
      permissions: opts.permissions ?? [
        'ai:kb:read',
        'ai:tool:read',
        'data:integration:read',
        'data:integration:manage',
        'data:integration:execute',
        'data:metadata:read',
        'data:metadata:manage',
        'data:governance:read',
        'data:governance:manage',
        'data:quality:read',
        'data:quality:manage',
        'data:quality:execute',
        'data:lineage:read',
        'data:lineage:manage',
      ],
      enabled_apps: ['eaop_iam', 'reconcilex'],
      available_tenants: [],
    },
  })
}

function makeConnector(id: string, code: string): ConnectorRecord {
  return {
    id,
    tenant_id: TENANT_ID,
    connector_code: code,
    name: `连接器 ${code}`,
    connector_type: 'SFTP',
    endpoint_url: 'sftp://sftp.partner.example.com:22/orders',
    sftp_host_key_fingerprint: 'SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',
    db_driver: null,
    config: {},
    has_credentials: true,
    enabled: true,
    created_by: USER_ID,
    created_at: '2026-12-29T08:00:00Z',
    updated_at: '2026-12-29T08:00:00Z',
  }
}

function makeAsset(id: string, tableName: string): MetadataAssetRecord {
  return {
    id,
    tenant_id: TENANT_ID,
    asset_qualified_name: `eaop_erp.public.${tableName}`,
    database_name: 'eaop_erp',
    schema_name: 'public',
    table_name: tableName,
    asset_type: 'TABLE',
    domain: 'finance',
    business_owner: '财务数据管家',
    pii_level: 'RESTRICTED_PII',
    description: `业务表 ${tableName}`,
    tags: ['core'],
    current_version: 2,
    fields: [
      {
        id: `fld-${id}`,
        field_name: 'phone',
        data_type: 'varchar',
        nullable: false,
        is_primary_key: false,
        pii_tag: 'PHONE',
        sensitivity_level: 'RESTRICTED_PII',
        description: '客户手机号',
      },
    ],
    created_by: USER_ID,
    created_at: '2026-12-29T08:00:00Z',
    updated_at: '2026-12-29T09:00:00Z',
  }
}

function makeQualityRun(id: string, score: string): QualityRunLogRecord {
  return {
    id,
    tenant_id: TENANT_ID,
    asset_qualified_name: 'eaop_erp.public.orders',
    engine_name: 'duckdb',
    total_rows: 100,
    rules_evaluated: 2,
    rules_passed: 2,
    overall_score: score,
    status: 'PASSED',
    rule_results: [
      {
        rule_code: 'qr_amount_dec',
        rule_type: 'DECIMAL_PRECISION',
        field_name: 'amount',
        severity: 'ERROR',
        passed: true,
        pass_rate: '1.000000',
        threshold: '1.000000',
      },
    ],
    triggered_by: USER_ID,
    trace_id: `tr-${id}`,
    created_at: '2026-12-29T10:00:00Z',
  }
}

describe('EAOP Console /data-assets Phase 4 Unified Data Platform Workbench', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()

    mockCheckDataHealth.mockResolvedValue({
      status: 'ready',
      service: 'eaop-data-platform-api',
      database: 'ok',
      redis: 'ok',
    })
    mockListConnectors.mockResolvedValue([makeConnector('conn-1', 'erp_sftp_01')])
    mockGetConnector.mockImplementation(async (id: string) => makeConnector(id, `code_${id}`))
    mockListSyncRuns.mockResolvedValue([])
    mockSearchAssets.mockResolvedValue([makeAsset('asset-1', 'orders_ledger')])
    mockGetAsset.mockImplementation(async (id: string) => makeAsset(id, `tbl_${id}`))
    mockListAssetVersions.mockImplementation(async (id: string): Promise<AssetVersionRecord[]> => [
      {
        id: `ver-${id}`,
        asset_id: id,
        version_number: 2,
        change_summary: `变更版本 ${id}`,
        schema_snapshot: { fields: ['phone'] },
        changed_by: USER_ID,
        created_at: '2026-12-29T09:00:00Z',
      },
    ])
    mockListPolicies.mockResolvedValue([])
    mockListAuditEvents.mockResolvedValue([])
    mockListQualityRules.mockResolvedValue([])
    mockListQualityRuns.mockResolvedValue([makeQualityRun('run-1', '0.985000')])
  })

  it('verifies dataClient baseURL and nginx.conf /data-api/ proxy + CON-01 403 block rules', () => {
    expect(dataClient.defaults.baseURL).toBe('/data-api')
    expect(dataClient.defaults.headers['X-EAOP-App-Id']).toBe('eaop_console')

    const nginxConf = readFileSync(resolve(__dirname, '../nginx.conf'), 'utf-8')
    expect(nginxConf).toContain('location /data-api/ {')
    expect(nginxConf).toContain('http://eaop-data-platform-api:8093;')

    const match = nginxConf.match(/location\s+~\s+([^\s{]+)\s*\{\s*return 403;/)
    expect(match).toBeTruthy()
    const regex = new RegExp(match![1])

    for (const blocked of [
      '/data-api/metrics',
      '/data-api/metrics/',
      '/data-api/internal',
      '/data-api/internal/',
      '/data-api/api/v1/internal',
      '/data-api/api/v1/internal/probe',
    ]) {
      expect(regex.test(blocked), `Expected 403 match for ${blocked}`).toBe(true)
    }

    for (const allowed of [
      '/data-api/health/ready',
      '/data-api/api/v1/data/integrations/connectors',
      '/data-api/api/v1/data/metadata/assets',
      '/data-api/api/v1/data/governance/audit-events',
      '/data-api/api/v1/data/quality/runs',
      '/data-api/api/v1/data/lineage/nodes',
    ]) {
      expect(regex.test(allowed), `Expected allow for ${allowed}`).toBe(false)
    }
  })

  it('shows honest offline empty state with zero fake data when /data-api is unreachable while preserving M6 stats', async () => {
    mockCheckDataHealth.mockRejectedValueOnce(new Error('ECONNREFUSED'))
    applyUser()

    const wrapper = mount(DataAssetsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('数据平台引擎暂未连接')
    expect(wrapper.text()).toContain('严禁伪造假数据')
    expect(wrapper.text()).not.toContain('erp_sftp_01')
    expect(wrapper.text()).not.toContain('orders_ledger')
    // M6 Knowledge & Tool Registry stats entry preserved
    expect(wrapper.text()).toContain('M6 企业知识库、五层记忆与统一工具目录')
    expect(wrapper.text()).toContain('已授权知识库 2 个')
    expect(wrapper.text()).toContain('已登记工具 1 个')
    wrapper.unmount()
  })

  it('enforces HQ GROUP_HQ_SUPERVISORY_VIEW read-only banner and disables all write buttons across 5 subdomains', async () => {
    applyUser({
      isSupervisory: true,
      roles: ['GROUP_HQ_SUPERVISORY_VIEW'],
      tenantType: 'GROUP_HQ',
    })

    const wrapper = mount(DataAssetsView, {
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.find('.hq-supervisory-banner').exists()).toBe(true)
    expect(wrapper.text()).toContain('GROUP_HQ_SUPERVISORY_VIEW')

    const writeButtonLabels = [
      '登记连接器',
      '触发同步',
      '登记数据资产',
      '编辑变更',
      '新建分类策略',
      '新建脱敏规则',
      '新建共享策略',
      '新建质量规则',
      '执行 DuckDB 探查',
      '登记血缘节点',
      '登记血缘边',
    ]

    for (const label of writeButtonLabels) {
      const btn = wrapper.findAll('button').find((b) => b.text().trim() === label)
      expect(btn, `Write button "${label}" should be rendered`).toBeTruthy()
      expect(btn!.attributes('disabled'), `Write button "${label}" must be disabled in HQ read-only mode`).toBeDefined()
    }

    wrapper.unmount()
  })

  it('DataMetadataPanel supports pagination and discards stale out-of-order version drawer responses (race protection)', async () => {
    const manyAssets = Array.from({ length: 14 }, (_, i) => makeAsset(`asset-${i + 1}`, `orders_${i + 1}`))
    mockSearchAssets.mockResolvedValueOnce(manyAssets)

    let resolveSlowAsset!: (v: MetadataAssetRecord) => void
    mockGetAsset.mockImplementation((id: string) => {
      if (id === 'asset-1') {
        return new Promise<MetadataAssetRecord>((r) => {
          resolveSlowAsset = r
        })
      }
      return Promise.resolve(makeAsset('asset-2', 'latest_selected_orders_2'))
    })
    mockListAssetVersions.mockImplementation(async (id: string) => [
      {
        id: `ver-${id}`,
        asset_id: id,
        version_number: id === 'asset-1' ? 1 : 3,
        change_summary: id === 'asset-1' ? '过期串显版本 #1' : '最新选中版本 #2',
        schema_snapshot: {},
        changed_by: USER_ID,
        created_at: '2026-12-29T09:00:00Z',
      },
    ])

    const wrapper = mount(DataMetadataPanel, {
      attachTo: document.body,
      props: { isReadonly: false, canManage: true },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.find('.el-pagination').exists()).toBe(true)
    const rows = wrapper.findAll('.el-table__body tbody tr')
    expect(rows.length).toBe(10)

    const drawerBtn1 = rows[0].findAll('button').find((b) => b.text().includes('字段与版本'))
    const drawerBtn2 = rows[1].findAll('button').find((b) => b.text().includes('字段与版本'))
    await drawerBtn1!.trigger('click')
    await drawerBtn2!.trigger('click')
    await flushPromises()

    expect(document.body.textContent).toContain('最新选中版本 #2')

    // Late resolution of asset-1 MUST be discarded
    resolveSlowAsset(makeAsset('asset-1', 'stale_orders_1'))
    await flushPromises()
    expect(document.body.textContent).toContain('最新选中版本 #2')
    expect(document.body.textContent).not.toContain('过期串显版本 #1')

    wrapper.unmount()
  })

  it('DataIntegrationPanel protects connector detail drawer from out-of-order race', async () => {
    const c1 = makeConnector('conn-slow', 'slow_sftp')
    const c2 = makeConnector('conn-fast', 'fast_http')
    mockListConnectors.mockResolvedValueOnce([c1, c2])

    let resolveSlowConn!: (v: ConnectorRecord) => void
    mockGetConnector.mockImplementation((id: string) => {
      if (id === 'conn-slow') {
        return new Promise<ConnectorRecord>((r) => {
          resolveSlowConn = r
        })
      }
      return Promise.resolve({ ...c2, name: '最新快速连接器详情' })
    })

    const wrapper = mount(DataIntegrationPanel, {
      attachTo: document.body,
      props: { isReadonly: false, canManage: true, canExecute: true },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    const detailBtns = wrapper.findAll('button').filter((b) => b.text().includes('详情抽屉'))
    await detailBtns[0].trigger('click')
    await detailBtns[1].trigger('click')
    await flushPromises()

    expect(document.body.textContent).toContain('最新快速连接器详情')

    resolveSlowConn({ ...c1, name: '过期串显连接器详情' })
    await flushPromises()
    expect(document.body.textContent).toContain('最新快速连接器详情')
    expect(document.body.textContent).not.toContain('过期串显连接器详情')

    wrapper.unmount()
  })

  it('DataLineagePanel renders 409 DATA_LINEAGE_CYCLE_DETECTED error banner and guards analysis against race', async () => {
    const cycleErr = new AxiosError(
      'Request failed with status code 409',
      'ERR_BAD_REQUEST',
      undefined,
      undefined,
      {
        status: 409,
        statusText: 'Conflict',
        headers: {},
        config: { headers: new AxiosHeaders() },
        data: {
          code: 'DATA_LINEAGE_CYCLE_DETECTED',
          message: 'Adding this lineage edge would create a cycle in the DAG (strictly forbidden)',
        },
      }
    )
    mockRegisterEdge.mockRejectedValueOnce(cycleErr)

    let resolveSlowImpact!: (v: LineageAnalysisResult) => void
    mockQueryImpact.mockImplementationOnce(
      () =>
        new Promise<LineageAnalysisResult>((r) => {
          resolveSlowImpact = r
        })
    )
    mockQueryProvenance.mockResolvedValueOnce({
      root_node: {
        id: 'node-2',
        tenant_id: TENANT_ID,
        node_key: 'eaop_erp.public.fast_prov_target',
        node_type: 'TABLE',
        asset_qualified_name: 'eaop_erp.public.fast_prov_target',
        field_name: null,
        metadata: {},
        created_by: USER_ID,
        created_at: '2026-12-29T08:00:00Z',
      },
      direction: 'upstream',
      max_depth: 10,
      total_related_nodes: 1,
      nodes: [
        {
          node_id: 'node-src',
          node_key: 'eaop_erp.public.raw_source',
          node_type: 'TABLE',
          asset_qualified_name: 'eaop_erp.public.raw_source',
          field_name: null,
          hop_distance: 1,
        },
      ],
      edges: [{ upstream_node_id: 'node-src', downstream_node_id: 'node-2' }],
    })

    const wrapper = mount(DataLineagePanel, {
      attachTo: document.body,
      props: { isReadonly: false, canManage: true },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    // Trigger Edge dialog and submit cyclic edge -> 409 banner shown
    const addEdgeBtn = wrapper.findAll('button').find((b) => b.text().trim() === '登记血缘边')
    await addEdgeBtn!.trigger('click')
    await flushPromises()

    const dialog = document.body.querySelector('.el-dialog') as HTMLElement
    const inputs = dialog.querySelectorAll('input')
    inputs[0].value = 'aaaa1111-1111-1111-1111-111111111111'
    inputs[0].dispatchEvent(new Event('input'))
    inputs[1].value = 'aaaa1111-1111-1111-1111-111111111111'
    inputs[1].dispatchEvent(new Event('input'))
    await flushPromises()

    const submitBtn = dialog.querySelector('.el-button--warning') as HTMLButtonElement
    submitBtn.click()
    await flushPromises()

    expect(wrapper.find('.lineage-cycle-alert').exists()).toBe(true)
    expect(wrapper.text()).toContain('DATA_LINEAGE_CYCLE_DETECTED')

    // Race test: slow impact then fast provenance
    const nodeInput = wrapper.find('input[placeholder*="UUID"]')
    await nodeInput.setValue('node-2')
    const impactBtn = wrapper.findAll('button').find((b) => b.text().includes('下游影响面'))
    const provBtn = wrapper.findAll('button').find((b) => b.text().includes('上游溯源'))
    await impactBtn!.trigger('click')
    await provBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('eaop_erp.public.fast_prov_target')

    resolveSlowImpact({
      root_node: {
        id: 'node-1',
        tenant_id: TENANT_ID,
        node_key: 'eaop_erp.public.stale_impact_node',
        node_type: 'TABLE',
        asset_qualified_name: 'eaop_erp.public.stale_impact_node',
        field_name: null,
        metadata: {},
        created_by: USER_ID,
        created_at: '2026-12-29T08:00:00Z',
      },
      direction: 'downstream',
      max_depth: 10,
      total_related_nodes: 0,
      nodes: [],
      edges: [],
    })
    await flushPromises()
    expect(wrapper.text()).toContain('eaop_erp.public.fast_prov_target')
    expect(wrapper.text()).not.toContain('stale_impact_node')

    wrapper.unmount()
  })

  it('DataQualityPanel renders DuckDB score cards and honest empty trend state when no runs exist', async () => {
    mockListQualityRuns.mockResolvedValueOnce([])
    const wrapper = mount(DataQualityPanel, {
      props: { isReadonly: false, canManage: true, canExecute: true },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('暂无质量探查历史趋势')
    expect(wrapper.text()).toContain('严禁虚构趋势数据')
    wrapper.unmount()
  })
})
