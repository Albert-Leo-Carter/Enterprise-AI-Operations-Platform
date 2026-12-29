import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const mockCheckHealth = vi.fn()
const mockListKbs = vi.fn()
const mockListDocs = vi.fn()
const mockListChunks = vi.fn()
const mockExecuteRagQuery = vi.fn()
const mockListMemories = vi.fn()
const mockCleanupMemories = vi.fn()
const mockEraseMemories = vi.fn()
const mockListTools = vi.fn()
const mockListToolGrants = vi.fn()

vi.mock('@/api/ragMemory', () => ({
  checkRagEngineHealthApi: (...a: unknown[]) => mockCheckHealth(...a),
  listKnowledgeBasesApi: (...a: unknown[]) => mockListKbs(...a),
  getKnowledgeBaseApi: vi.fn(),
  createKnowledgeBaseApi: vi.fn(),
  updateKnowledgeBaseApi: vi.fn(),
  deleteKnowledgeBaseApi: vi.fn(),
  listDocumentsApi: (...a: unknown[]) => mockListDocs(...a),
  ingestDocumentApi: vi.fn(),
  listDocumentChunksApi: (...a: unknown[]) => mockListChunks(...a),
  deleteDocumentApi: vi.fn(),
  executeRagQueryApi: (...a: unknown[]) => mockExecuteRagQuery(...a),
  listRagAuditsApi: vi.fn().mockResolvedValue([]),
  listMemoriesApi: (...a: unknown[]) => mockListMemories(...a),
  writeMemoryApi: vi.fn(),
  retrieveMemoriesApi: vi.fn().mockResolvedValue([]),
  cleanupMemoriesApi: (...a: unknown[]) => mockCleanupMemories(...a),
  eraseMemoriesApi: (...a: unknown[]) => mockEraseMemories(...a),
  deleteMemoryApi: vi.fn(),
  listMemoryAuditsApi: vi.fn().mockResolvedValue([]),
  listToolsApi: (...a: unknown[]) => mockListTools(...a),
  getToolApi: vi.fn(),
  registerToolApi: vi.fn(),
  updateToolApi: vi.fn(),
  deleteToolApi: vi.fn(),
  listToolGrantsApi: (...a: unknown[]) => mockListToolGrants(...a),
  createToolGrantApi: vi.fn(),
  invokeToolApi: vi.fn(),
  listToolAuditsApi: vi.fn().mockResolvedValue([]),
}))

import KnowledgeView from '@/views/knowledge/KnowledgeView.vue'
import HybridRagPanel from '@/views/knowledge/components/HybridRagPanel.vue'
import FiveLayerMemoryPanel from '@/views/knowledge/components/FiveLayerMemoryPanel.vue'
import ToolRegistryPanel from '@/views/knowledge/components/ToolRegistryPanel.vue'
import DataAssetsView from '@/views/data-assets/DataAssetsView.vue'
import { useAuthStore } from '@/stores/auth'

function applyTestUser(overrides: {
  permissions?: string[]
  isSupervisory?: boolean
  tenantType?: 'GROUP_HQ' | 'SUBSIDIARY'
} = {}) {
  const auth = useAuthStore()
  auth.applyTokenPair({
    access_token: 'tok-m6',
    refresh_token: 'ref-m6',
    token_type: 'bearer',
    expires_in: 900,
    refresh_expires_in: 604800,
    session_id: 'sid-m6',
    profile: {
      user_id: 'u-m6',
      tenant_id: 't-m6',
      tenant_code: 'sub_alpha',
      tenant_name: 'Alpha 子公司',
      tenant_type: overrides.tenantType ?? 'SUBSIDIARY',
      is_hq_supervisory_session: overrides.isSupervisory ?? false,
      email: 'ops@alpha.internal',
      display_name: 'M6 Ops',
      identity_type: 'HUMAN',
      must_change_password: false,
      orgs: [],
      roles: ['TENANT_ADMIN'],
      permissions: overrides.permissions ?? [
        'ai:kb:read',
        'ai:kb:manage',
        'ai:rag:query',
        'ai:memory:read',
        'ai:memory:write',
        'ai:memory:manage',
        'ai:tool:read',
        'ai:tool:manage',
        'ai:tool:invoke',
        'ai:audit:read',
      ],
      enabled_apps: ['eaop_iam', 'reconcilex'],
      available_tenants: [],
    },
  })
}

describe('EAOP Console M6 Knowledge Base, Hybrid RAG, 5-Layer Memory & Tool Registry', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
    vi.clearAllMocks()

    mockCheckHealth.mockResolvedValue({ status: 'ready', service: 'eaop-rag-memory-api', database: 'ok', redis: 'ok' })
    mockListKbs.mockResolvedValue([
      {
        id: 'kb-1',
        tenant_id: 't-m6',
        code: 'finance_sop',
        name: '财务对账制度库',
        description: '覆盖业财对账审批规则',
        visibility_scope: 'TENANT_ALL',
        allowed_org_ids: [],
        allowed_role_codes: [],
        embedding_model_code: 'text-embedding-3-small',
        vector_backend: 'pg_hybrid',
        chunk_size: 600,
        chunk_overlap: 80,
        status: 'ACTIVE',
        created_by: 'u-m6',
        created_at: '2026-12-29T01:00:00Z',
        updated_at: '2026-12-29T01:00:00Z',
      },
    ])
    mockListDocs.mockResolvedValue([
      {
        id: 'doc-1',
        tenant_id: 't-m6',
        kb_id: 'kb-1',
        filename: 'approval_policy.md',
        file_type: 'md',
        file_size_bytes: 2048,
        sha256_hash: 'abcdef1234567890abcdef1234567890',
        status: 'INDEXED',
        chunk_count: 3,
        error_message: null,
        visibility_override: null,
        uploaded_by: 'u-m6',
        created_at: '2026-12-29T01:10:00Z',
        updated_at: '2026-12-29T01:10:00Z',
      },
    ])
    mockListChunks.mockResolvedValue([
      {
        id: 'chk-1',
        document_id: 'doc-1',
        chunk_index: 0,
        section_title: '大额异常审批',
        page_anchor: 'sec-1',
        content: '超过 5 万元的跨期挂账差异必须经过财务总监双人复核（SoD）。',
        token_count: 28,
        metadata_json: {},
        created_at: '2026-12-29T01:10:00Z',
      },
    ])
    mockExecuteRagQuery.mockResolvedValue({
      query: '5万元 审批',
      authorized_kb_ids: ['kb-1'],
      vector_backend: 'pg_hybrid',
      rerank_used: true,
      latency_ms: 42,
      citations: [
        {
          citation_id: 'C1',
          kb_id: 'kb-1',
          kb_name: '财务对账制度库',
          document_id: 'doc-1',
          filename: 'approval_policy.md',
          chunk_id: 'chk-1',
          chunk_index: 0,
          section_title: '大额异常审批',
          page_anchor: 'sec-1',
          score: 0.9123,
          bm25_rank: 1,
          vector_rank: 1,
          rrf_score: 0.0328,
          rerank_score: 0.9123,
          snippet: '超过 5万元 的跨期挂账差异必须经过二级 审批 复核。',
        },
      ],
    })
    mockListMemories.mockResolvedValue([
      {
        id: 'mem-1',
        tenant_id: 't-m6',
        memory_type: 'LONG_TERM_USER',
        category: 'PREFERENCE',
        owner_user_id: 'u-m6',
        agent_id: null,
        run_id: null,
        app_code: 'reconcilex',
        business_key: null,
        entity_key: null,
        content_redacted: '偏好按天导出差异汇总，手机号 [REDACTED_PHONE]',
        source_type: 'USER_EXPLICIT',
        confidence: 1.0,
        importance_score: 0.8,
        metadata_redacted: {},
        approved_by: null,
        expires_at: '2027-01-10T00:00:00Z',
        created_at: '2026-12-29T01:00:00Z',
      },
    ])
    mockCleanupMemories.mockResolvedValue({ purged_count: 2, memory_type: 'ALL' })
    mockEraseMemories.mockResolvedValue({ erased_pg_count: 1, erased_redis_keys: 2, target_user_id: 'u-m6' })
    mockListTools.mockResolvedValue([
      {
        id: 'tool-1',
        tenant_id: 't-m6',
        tool_code: 'reconcilex.summary.read',
        name: '对账汇总查询',
        description: '只读查询对账汇总',
        protocol: 'REST',
        endpoint_url: 'https://api.example.com/v1/reconcile/summary',
        http_method: 'POST',
        contract_schema: {},
        input_schema: {},
        output_schema: {},
        required_permissions: ['reconcilex:exception:read'],
        allowed_roles: ['TENANT_ADMIN'],
        allowed_app_codes: ['reconcilex'],
        risk_level: 'LOW',
        rate_limit_rpm: 60,
        timeout_seconds: 10,
        enabled: true,
        created_by: 'u-m6',
        created_at: '2026-12-29T01:00:00Z',
        updated_at: '2026-12-29T01:00:00Z',
      },
    ])
    mockListToolGrants.mockResolvedValue([
      {
        id: 'grant-1',
        tenant_id: 't-m6',
        tool_id: 'tool-1',
        grantee_type: 'ROLE',
        grantee_id: 'TENANT_ADMIN',
        max_rpm_override: 120,
        enabled: true,
        granted_by: 'u-m6',
        created_at: '2026-12-29T01:05:00Z',
      },
    ])
  })

  it('renders live KnowledgeBase & Document pipeline and shows honest offline state when M6 is unreachable', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/knowledge', component: KnowledgeView }],
    })
    await router.push('/knowledge')
    await router.isReady()
    applyTestUser()

    const wrapper = mount(KnowledgeView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('M6 知识与记忆引擎在线')
    expect(wrapper.text()).toContain('财务对账制度库')
    expect(wrapper.text()).toContain('approval_policy.md')
    wrapper.unmount()

    // Now test offline honest state
    mockCheckHealth.mockRejectedValueOnce(new Error('ECONNREFUSED'))
    const offlineWrapper = mount(KnowledgeView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()
    expect(offlineWrapper.text()).toContain('M6 RAG Engine 暂未连接')
    expect(offlineWrapper.text()).toContain('严禁伪造假数据')
    expect(offlineWrapper.text()).not.toContain('财务对账制度库')
    offlineWrapper.unmount()
  })

  it('enforces Group HQ read-only supervisory banner and disables write buttons in KnowledgeView', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/knowledge', component: KnowledgeView }],
    })
    await router.push('/knowledge')
    await router.isReady()
    applyTestUser({ isSupervisory: true })

    const wrapper = mount(KnowledgeView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('当前处于集团总部只读监管视角')
    const createBtn = wrapper.findAll('button').find((b) => b.text().includes('新建知识库'))
    expect(createBtn).toBeTruthy()
    expect(createBtn!.attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('executes Hybrid RAG query and highlights structured citation provenance snippets safely', async () => {
    const wrapper = mount(HybridRagPanel, {
      props: {
        knowledgeBases: [],
        canQueryRag: true,
        canReadAudits: true,
      },
      global: { plugins: [ElementPlus] },
    })

    const textarea = wrapper.find('textarea')
    await textarea.setValue('5万元 审批')
    const runBtn = wrapper.findAll('button').find((b) => b.text().includes('执行 Hybrid RAG 检索'))
    expect(runBtn).toBeTruthy()
    await runBtn!.trigger('click')
    await flushPromises()

    expect(mockExecuteRagQuery).toHaveBeenCalledWith(expect.objectContaining({ query: '5万元 审批', top_k: 5 }))
    expect(wrapper.text()).toContain('approval_policy.md')
    expect(wrapper.text()).toContain('大额异常审批')
    expect(wrapper.text()).toContain('42 ms')
    expect(wrapper.findAll('mark.rag-highlight').length).toBeGreaterThanOrEqual(1)
    wrapper.unmount()
  })

  it('renders 5-layer memories with redacted content, TTL status, and invokes TTL cleanup', async () => {
    const wrapper = mount(FiveLayerMemoryPanel, {
      props: {
        canReadMemory: true,
        canWriteMemory: true,
        canManageMemory: true,
        canReadAudits: true,
        isReadonly: false,
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('LONG_TERM_USER')
    expect(wrapper.text()).toContain('[REDACTED_PHONE]')

    const cleanupBtn = wrapper.findAll('button').find((b) => b.text().includes('清理过期 TTL'))
    expect(cleanupBtn).toBeTruthy()
    await cleanupBtn!.trigger('click')
    await flushPromises()
    expect(mockCleanupMemories).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('renders Unified Tool Registry entries and loads tenant grants drawer', async () => {
    const wrapper = mount(ToolRegistryPanel, {
      props: {
        canReadTools: true,
        canManageTools: true,
        canInvokeTools: true,
        canReadAudits: true,
        isReadonly: false,
      },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('reconcilex.summary.read')
    expect(wrapper.text()).toContain('对账汇总查询')
    expect(wrapper.text()).toContain('60 RPM')

    const grantsBtn = wrapper.findAll('button').find((b) => b.text().includes('租户授权'))
    expect(grantsBtn).toBeTruthy()
    await grantsBtn!.trigger('click')
    await flushPromises()
    expect(mockListToolGrants).toHaveBeenCalledWith('tool-1')
    wrapper.unmount()
  })

  it('renders live M6 asset counts in DataAssetsView with quick jumps', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/data-assets', component: DataAssetsView },
        { path: '/knowledge', component: { template: '<div>KB</div>' } },
      ],
    })
    await router.push('/data-assets')
    await router.isReady()
    applyTestUser()

    const wrapper = mount(DataAssetsView, {
      global: { plugins: [ElementPlus, router] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('M6 知识与工具资产在线')
    expect(wrapper.text()).toContain('统一工具目录')
    wrapper.unmount()
  })

  it('verifies nginx.conf /rag-api/ proxy and v3.5.0-qsr 403 block rules (with & without trailing slash)', () => {
    const nginxConf = readFileSync(resolve(__dirname, '../nginx.conf'), 'utf-8')
    expect(nginxConf).toContain('include /etc/nginx/security_headers.conf;')
    expect(nginxConf).toContain('location /rag-api/ {')
    expect(nginxConf).toContain('http://eaop-rag-memory-api:8098;')

    const match = nginxConf.match(/location\s+~\s+([^\s{]+)\s*\{\s*return 403;/)
    expect(match).toBeTruthy()
    const regex = new RegExp(match![1])

    // Must block all /rag-api/ internal and metrics paths with or without trailing slash
    for (const blocked of [
      '/rag-api/metrics',
      '/rag-api/metrics/',
      '/rag-api/internal',
      '/rag-api/internal/',
      '/rag-api/api/v1/internal',
      '/rag-api/api/v1/internal/sync',
    ]) {
      expect(regex.test(blocked), `Expected 403 match for ${blocked}`).toBe(true)
    }

    // Must allow normal M6 public APIs
    for (const allowed of [
      '/rag-api/health/ready',
      '/rag-api/api/v1/ai/knowledge-bases',
      '/rag-api/api/v1/ai/rag/query',
      '/rag-api/api/v1/ai/memories',
      '/rag-api/api/v1/ai/tool-registry/tools',
    ]) {
      expect(regex.test(allowed), `Expected allow for ${allowed}`).toBe(false)
    }
  })
})
