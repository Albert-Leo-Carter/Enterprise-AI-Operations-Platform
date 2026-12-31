import type { ApiContractDescriptor, BusinessApplicationItem, OrchestrationGraphContract } from '@/types/console'

function resolvePortalOrigin(port: number): string {
  if (typeof window !== 'undefined' && window.location?.hostname) {
    return `${window.location.protocol}//${window.location.hostname}:${port}`
  }
  return `http://localhost:${port}`
}

export const EXTERNAL_PORTALS = {
  reconcilexUrl: import.meta.env.VITE_RECONCILEX_URL || resolvePortalOrigin(8088),
  supplychainxUrl: import.meta.env.VITE_SUPPLYCHAINX_URL || resolvePortalOrigin(8101),
  financexUrl: import.meta.env.VITE_FINANCEX_URL || resolvePortalOrigin(8102),
  industrialxUrl: import.meta.env.VITE_INDUSTRIALX_URL || resolvePortalOrigin(8103),
  assetxUrl: import.meta.env.VITE_ASSETX_URL || resolvePortalOrigin(8104),
  modelgateProxyUrl: import.meta.env.VITE_MODELGATE_PROXY_URL || resolvePortalOrigin(8112),
  iamAdminUrl: import.meta.env.VITE_IAM_ADMIN_URL || resolvePortalOrigin(8091),
} as const

/**
 * Third-layer independent business applications catalog (v4.2.0-ga full-stack).
 * All 5 group business applications are delivered in v4.2.0-ga with real /health/ready probing.
 */
export const BUSINESS_APPLICATIONS_CATALOG: readonly BusinessApplicationItem[] = [
  {
    app_code: 'reconcilex',
    name: 'ReconcileX 跨系统智能对账平台',
    english_name: 'ReconcileX',
    domain: '业财对账与风控闭环',
    description:
      '面向电商 OMS、第三方支付渠道与 ERP 的确定性业财核对平台，支持 1:1 / 1:N / N:1 / 三方联合对账、跨期挂账、异常聚类、LangGraph 只读归因与 ZSTD 冷归档。',
    status: 'LIVE',
    version_label: 'v4.2.0-ga · :8088',
    port: 8088,
    health_probe_key: 'reconcilex',
    entry_url: EXTERNAL_PORTALS.reconcilexUrl,
    required_permissions: [
      'reconcilex:datasource:read',
      'reconcilex:import:read',
      'reconcilex:exception:read',
      'reconcilex:audit_log:read',
    ],
    capabilities: ['Decimal 银行家舍入', 'PG16 29表 FORCE RLS', 'SFTP/API/Webhook 连接器', 'DuckDB 确定性引擎'],
    owner_layer: 'apps/reconcilex/',
    runtime_stack: 'FastAPI + Vue 3 + PG16',
  },
  {
    app_code: 'supplychainx',
    name: 'SupplyChainX 供应链智能运营平台',
    english_name: 'SupplyChainX',
    domain: '供应链计划与履约协同',
    description:
      '面向多仓补货预测、供应商履约协同、库存周转优化与异常预警的集团级供应链智能运营系统，内置 RS256 零信任认证与 FORCE RLS 租户隔离。',
    status: 'LIVE',
    version_label: 'v4.2.0-ga · :8101',
    port: 8101,
    health_probe_key: 'supplychainx',
    entry_url: EXTERNAL_PORTALS.supplychainxUrl,
    required_permissions: ['supplychainx:workspace:read'],
    capabilities: ['多仓补货预测', '供应商履约风控', '库存周转优化', 'PG16 FORCE RLS'],
    owner_layer: 'apps/supplychainx/',
    runtime_stack: 'FastAPI + Vue 3 + PG16',
  },
  {
    app_code: 'financex',
    name: 'FinanceX 金融业务与风险管理平台',
    english_name: 'FinanceX',
    domain: '资金风控与合规反欺诈',
    description:
      '面向集团司库资金头寸、交易反欺诈监测、信用评级与金融监管合规报送的智能风险管理平台，支持 Decimal(18,6) 精确核算与 SoD 双人异人审批。',
    status: 'LIVE',
    version_label: 'v4.2.0-ga · :8102',
    port: 8102,
    health_probe_key: 'financex',
    entry_url: EXTERNAL_PORTALS.financexUrl,
    required_permissions: ['financex:workspace:read'],
    capabilities: ['实时交易反欺诈', '司库流动性监测', 'Decimal(18,6) 核算', 'SoD 双人审批'],
    owner_layer: 'apps/financex/',
    runtime_stack: 'FastAPI + Vue 3 + PG16',
  },
  {
    app_code: 'industrialx',
    name: 'IndustrialX 工业智能运维平台',
    english_name: 'IndustrialX',
    domain: '设备预测性维护与工业质检',
    description:
      '面向制造产线 IoT 传感遥测监控、预测性维护、工艺异常诊断与工单闭环的工业智能运维系统，打通设备健康孪生与维护工单全链路。',
    status: 'LIVE',
    version_label: 'v4.2.0-ga · :8103',
    port: 8103,
    health_probe_key: 'industrialx',
    entry_url: EXTERNAL_PORTALS.industrialxUrl,
    required_permissions: ['industrialx:workspace:read'],
    capabilities: ['设备健康孪生', '预测性维护', '工艺质检归因', '工单闭环联动'],
    owner_layer: 'apps/industrialx/',
    runtime_stack: 'FastAPI + Vue 3 + PG16',
  },
  {
    app_code: 'assetx',
    name: 'AssetX 企业资产管理平台',
    english_name: 'AssetX',
    domain: '固定资产与数字化资产全生命周期',
    description:
      '面向集团固定资产、IT 基础设施与软件许可证的采购、折旧、盘点与效能分析管理系统，内置全生命周期不可变台账与自动折旧引擎。',
    status: 'LIVE',
    version_label: 'v4.2.0-ga · :8104',
    port: 8104,
    health_probe_key: 'assetx',
    entry_url: EXTERNAL_PORTALS.assetxUrl,
    required_permissions: ['assetx:workspace:read'],
    capabilities: ['全生命周期台账', 'Decimal 自动折旧', '智能盘点核销', '资产效能分析'],
    owner_layer: 'apps/assetx/',
    runtime_stack: 'FastAPI + Vue 3 + PG16',
  },
] as const

export const MODELGATE_PROXY_CATALOG_ITEM: BusinessApplicationItem = {
  app_code: 'modelgate_proxy',
  name: 'Go ModelGate Proxy 高并发 SSE 数据面代理',
  english_name: 'ModelGate Proxy',
  domain: '第二层 AI 数据面加速与零缓冲 SSE 转发',
  description:
    '基于 Go 1.23 构建的高并发大模型推理数据面反向代理，提供 RS256 JWKS 本地验签、Redis 7 原子 Lua RPM/并发限流、三态熔断器与零缓冲 SSE 流式转发。',
  status: 'LIVE',
  version_label: 'v4.2.0-ga · Go 1.23 · :8112',
  port: 8112,
  health_probe_key: 'modelgate',
  entry_url: EXTERNAL_PORTALS.modelgateProxyUrl,
  required_permissions: ['ai:model:read'],
  capabilities: ['Go 1.23 零缓冲 SSE', 'Redis 7 原子 Lua 限流', '三态熔断降级', 'RS256 JWKS Fail-Closed'],
  owner_layer: 'ai/modelgate-proxy/',
  runtime_stack: 'Go 1.23 + Redis 7',
  is_data_plane: true,
}

export const MODEL_GATEWAY_CONTRACTS: readonly ApiContractDescriptor[] = [
  {
    id: 'mg-providers',
    method: 'GET',
    endpoint: '/ai-api/api/v1/ai/providers',
    summary: '查询多厂商模型供应商与加密密钥脱敏摘要（OpenAI / Qwen / DeepSeek / Gemini / Claude / vLLM / Ollama）',
    stage: 'NOT_CONNECTED_M3',
    required_permission: 'ai:model:read',
  },
  {
    id: 'mg-models',
    method: 'GET',
    endpoint: '/ai-api/api/v1/ai/models',
    summary: '查询租户已授权模型列表、健康状态、RPM/TPM 限流配额与 Decimal(18,6) 计费单价',
    stage: 'NOT_CONNECTED_M3',
    required_permission: 'ai:model:read',
  },
  {
    id: 'mg-routing',
    method: 'GET',
    endpoint: '/ai-api/api/v1/ai/routing-policies',
    summary: '查询模型优先级路由、权重分配、熔断阈值与自动降级策略',
    stage: 'NOT_CONNECTED_M3',
    required_permission: 'ai:model:read',
  },
  {
    id: 'mg-chat',
    method: 'POST',
    endpoint: '/ai-api/api/v1/ai/chat/completions',
    summary: '统一大模型推理入口（IAM 验签、Redis 限流、Token 与成本计量、Append-Only 审计）',
    stage: 'NOT_CONNECTED_M3',
    required_permission: 'ai:model:invoke',
  },
] as const

export const AGENT_ENGINE_CONTRACTS: readonly ApiContractDescriptor[] = [
  {
    id: 'ag-list',
    method: 'GET',
    endpoint: '/ai-api/api/v1/ai/agents',
    summary: '查询本租户已注册的单 Agent 与多 Agent 定义、绑定工具和知识库配置',
    stage: 'NOT_CONNECTED_M4',
    required_permission: 'ai:agent:read',
  },
  {
    id: 'ag-run',
    method: 'POST',
    endpoint: '/ai-api/api/v1/ai/runs',
    summary: '发起 Agent 任务执行（强制继承当前用户 IAM 身份上下文，支持超时与取消）',
    stage: 'NOT_CONNECTED_M4',
    required_permission: 'ai:agent:run',
  },
  {
    id: 'ag-graph',
    method: 'GET',
    endpoint: '/ai-api/api/v1/ai/runs/{run_id}/graph',
    summary: '读取 LangGraph 真实节点拓扑、输入输出快照、检查点 ID 与错误堆栈',
    stage: 'NOT_CONNECTED_M5',
    required_permission: 'ai:agent:read',
  },
  {
    id: 'ag-stream',
    method: 'SSE',
    endpoint: '/ai-api/api/v1/ai/runs/{run_id}/stream',
    summary: '实时订阅多 Agent 节点状态跃迁与 HITL 审批挂起事件',
    stage: 'NOT_CONNECTED_M5',
    required_permission: 'ai:agent:read',
  },
  {
    id: 'ag-approval',
    method: 'POST',
    endpoint: '/ai-api/api/v1/ai/approvals/{approval_id}/review',
    summary: '高风险多 Agent 动作人工审批（强制 SoD 禁自批，批准后从 PG 检查点恢复执行）',
    stage: 'NOT_CONNECTED_M5',
    required_permission: 'ai:approval:review',
  },
] as const

export const RAG_MEMORY_CONTRACTS: readonly ApiContractDescriptor[] = [
  {
    id: 'kb-list',
    method: 'GET',
    endpoint: '/rag-api/api/v1/ai/knowledge-bases',
    summary: '查询租户隔离知识库列表、ACL 范围、向量后端与切片参数',
    stage: 'LIVE_IAM',
    required_permission: 'ai:kb:read',
  },
  {
    id: 'kb-upload',
    method: 'POST',
    endpoint: '/rag-api/api/v1/ai/knowledge-bases/{kb_id}/documents',
    summary: '文档入库（SHA-256 防重、MD/TXT/PDF/DOCX/XLSX 解析、结构化切分与 M3 Embedding）',
    stage: 'LIVE_IAM',
    required_permission: 'ai:kb:manage',
  },
  {
    id: 'rag-query',
    method: 'POST',
    endpoint: '/rag-api/api/v1/ai/rag/query',
    summary: '执行 BM25 + 向量混合检索、RRF 融合、M3 Reranker 精排与结构化引用溯源（租户前置过滤）',
    stage: 'LIVE_IAM',
    required_permission: 'ai:rag:query',
  },
  {
    id: 'mem-list',
    method: 'GET',
    endpoint: '/rag-api/api/v1/ai/memories',
    summary: '查看五层受控记忆（短期会话 / 长期用户 / Agent 运行 / 业务任务 / 企业知识）与 TTL 治理',
    stage: 'LIVE_IAM',
    required_permission: 'ai:memory:read',
  },
  {
    id: 'mem-erase',
    method: 'POST',
    endpoint: '/rag-api/api/v1/ai/memories/erase',
    summary: '隐私一键遗忘（同步擦除 PG16 与 Redis 短期会话记忆并写入 Append-Only 合规审计）',
    stage: 'LIVE_IAM',
    required_permission: 'ai:memory:write',
  },
  {
    id: 'tool-list',
    method: 'GET',
    endpoint: '/rag-api/api/v1/ai/tool-registry/tools',
    summary: '统一工具目录管理（OpenAPI / MCP / REST / Function 登记、SSRF 阻断、租户授权与限流调用）',
    stage: 'LIVE_IAM',
    required_permission: 'ai:tool:read',
  },
] as const

export const OBSERVABILITY_CONTRACTS: readonly ApiContractDescriptor[] = [
  {
    id: 'obs-overview',
    method: 'GET',
    endpoint: '/obs-api/api/v1/ai/observability/overview',
    summary: '跨 M3/M4/M5/M6 请求量、错误率、P50/P95/P99 延迟、多币种 Decimal(18,6) 成本与告警/Eval 汇总（支持 HQ 跨子公司只读下钻）',
    stage: 'LIVE_IAM',
    required_permission: 'ai:obs:read',
  },
  {
    id: 'obs-cost-ledger',
    method: 'GET',
    endpoint: '/obs-api/api/v1/ai/observability/cost-ledger',
    summary: '多币种 Decimal(18,6) (ROUND_HALF_EVEN) Token 与成本不可变总账聚合，支持 export_format=csv 脱敏导出',
    stage: 'LIVE_IAM',
    required_permission: 'ai:obs:cost:read',
  },
  {
    id: 'obs-traces',
    method: 'GET',
    endpoint: '/obs-api/api/v1/ai/observability/traces',
    summary: '按 trace_id / 模块 / 状态 / 模型 / 延迟检索跨服务调用链，下钻查看 Span 时间线与 eaop_ai 源表关联',
    stage: 'LIVE_IAM',
    required_permission: 'ai:obs:trace:read',
  },
  {
    id: 'obs-alert-rules',
    method: 'GET',
    endpoint: '/obs-api/api/v1/ai/observability/alerts/rules',
    summary: '延迟/错误率/成本/幻觉阈值告警规则管理（Webhook SSRF 强拦截）与实时评估试触发（Redis 冷却去重）',
    stage: 'LIVE_IAM',
    required_permission: 'ai:obs:alert:read',
  },
  {
    id: 'obs-alert-events',
    method: 'GET',
    endpoint: '/obs-api/api/v1/ai/observability/alerts',
    summary: 'PG16 Append-Only 不可变告警触发审计流水查询',
    stage: 'LIVE_IAM',
    required_permission: 'ai:obs:alert:read',
  },
  {
    id: 'obs-evaluations',
    method: 'GET',
    endpoint: '/obs-api/api/v1/ai/observability/evaluations',
    summary: 'Golden Dataset 脱敏评测数据集与确定性 Eval Run（准确率、忠实度、幻觉率、P95 延迟与 Decimal 成本）',
    stage: 'LIVE_IAM',
    required_permission: 'ai:obs:eval:read',
  },
] as const

export const WORKFLOW_APPROVAL_CONTRACTS: readonly ApiContractDescriptor[] = [
  {
    id: 'wf-defs-list',
    method: 'GET',
    endpoint: '/wf-api/api/v1/workflows/definitions',
    summary: '查询版本化 FSM / DAG 流程定义列表（支持 workflow_code 过滤与多租户 FORCE RLS 隔离）',
    stage: 'LIVE_IAM',
    required_permission: 'wf:definition:read',
  },
  {
    id: 'wf-defs-create',
    method: 'POST',
    endpoint: '/wf-api/api/v1/workflows/definitions',
    summary: '新建版本化流程定义（DAG 模式静态 Kahn 环路检测，同编码自动递增版本号）',
    stage: 'LIVE_IAM',
    required_permission: 'wf:definition:manage',
  },
  {
    id: 'wf-inst-start',
    method: 'POST',
    endpoint: '/wf-api/api/v1/workflows/instances',
    summary: '发起流程实例（自动携带 Idempotency-Key 防重回放，支持 8 态生命周期与 APPROVAL 节点自动挂起联动）',
    stage: 'LIVE_IAM',
    required_permission: 'wf:instance:execute',
  },
  {
    id: 'wf-inst-detail',
    method: 'GET',
    endpoint: '/wf-api/api/v1/workflows/instances/{instance_id}',
    summary: '查询实例详情、PG16 Checkpoint 断点快照与 Append-Only 状态迁移事件流水',
    stage: 'LIVE_IAM',
    required_permission: 'wf:instance:read',
  },
  {
    id: 'wf-inst-cancel',
    method: 'POST',
    endpoint: '/wf-api/api/v1/workflows/instances/{instance_id}/cancel',
    summary: '终止非终态流程实例并向协调器写入取消信号（终态返回 409 Conflict）',
    stage: 'LIVE_IAM',
    required_permission: 'wf:instance:execute',
  },
  {
    id: 'appr-req-list',
    method: 'GET',
    endpoint: '/wf-api/api/v1/approvals/requests',
    summary: '查询集团多级审批单列表（含 Decimal(18,6) 金额与币种、SHA-256 快照摘要、串联/会签级次）',
    stage: 'LIVE_IAM',
    required_permission: 'appr:request:read',
  },
  {
    id: 'appr-req-decide',
    method: 'POST',
    endpoint: '/wf-api/api/v1/approvals/requests/{request_id}/decisions',
    summary: '执行审批批准/驳回（强制 SoD 双人异人复核 403 + SHA-256 业务快照防篡改校验 409）',
    stage: 'LIVE_IAM',
    required_permission: 'appr:request:decide',
  },
  {
    id: 'appr-req-delegate',
    method: 'POST',
    endpoint: '/wf-api/api/v1/approvals/requests/{request_id}/delegate',
    summary: '合规转审/委托当前待办任务（防自审 SoD 绕过与防越权角色提升校验）',
    stage: 'LIVE_IAM',
    required_permission: 'appr:request:delegate',
  },
] as const

/**
 * Architectural topology schema preview ONLY for visualizing the LangGraph Monitor UI layout
 * before M5 backend execution streams exist. Explicitly marked `is_schema_preview: true` and
 * NEVER mixed with live business metrics.
 */
export const LANGGRAPH_ARCHITECTURE_SCHEMA_PREVIEW: OrchestrationGraphContract = {
  run_id: 'SCHEMA_PREVIEW_ONLY',
  orchestration_mode: 'SUPERVISOR',
  is_schema_preview: true,
  status: 'WAITING_APPROVAL',
  nodes: [
    {
      id: 'supervisor_router',
      label: 'Supervisor 意图调度节点',
      node_type: 'AGENT',
      status: 'COMPLETED',
      order: 1,
      x: 70,
      y: 145,
      checkpoint_id: 'schema-chk-01',
      latency_ms: null,
      tokens: null,
      input_preview: { note: '契约结构示例：接收已通过 IAM 验签的不可变身份上下文与任务指令' },
      output_preview: { route: 'knowledge_researcher', risk_assessment: 'REQUIRES_EVIDENCE' },
      error_message: null,
      log_lines: ['[SCHEMA] 继承 VerifiedIdentity (tenant_id 只读锁定)', '[SCHEMA] 分配子任务至知识检索 Agent'],
    },
    {
      id: 'model_gateway_node',
      label: 'Model Gateway 推理节点',
      node_type: 'MODEL',
      status: 'COMPLETED',
      order: 2,
      x: 300,
      y: 65,
      checkpoint_id: 'schema-chk-02',
      latency_ms: null,
      tokens: null,
      input_preview: { routing_policy: 'PRIORITY_FALLBACK', provider: 'M3 统一模型网关契约' },
      output_preview: { finish_reason: 'tool_calls', cost_precision: 'Decimal(18,6)' },
      error_message: null,
      log_lines: ['[SCHEMA] 走统一模型路由、Redis 限流与加密 API Key 代理'],
    },
    {
      id: 'rag_tool_node',
      label: 'RAG / MCP 工具执行节点',
      node_type: 'TOOL',
      status: 'COMPLETED',
      order: 3,
      x: 300,
      y: 225,
      checkpoint_id: 'schema-chk-03',
      latency_ms: null,
      tokens: null,
      input_preview: { tool_protocol: 'FUNCTION_CALLING / MCP', iam_recheck: true },
      output_preview: { tenant_filter_enforced: true, citations_required: true },
      error_message: null,
      log_lines: ['[SCHEMA] 执行用户权限 ∩ Agent 工具集二次校验', '[SCHEMA] 写入 Append-Only 工具审计流水'],
    },
    {
      id: 'risk_branch_node',
      label: '确定性护栏与风险分支',
      node_type: 'CONDITION',
      status: 'COMPLETED',
      order: 4,
      x: 540,
      y: 145,
      checkpoint_id: 'schema-chk-04',
      latency_ms: null,
      tokens: null,
      input_preview: { guardrail_rules: ['NO_LLM_ARITHMETIC', 'TENANT_ISOLATION', 'HIGH_RISK_HITL'] },
      output_preview: { branch: 'HIGH_RISK_WRITE_APPROVAL' },
      error_message: null,
      log_lines: ['[SCHEMA] 命中高风险写操作策略，路由至人工审批门控'],
    },
    {
      id: 'hitl_approval_node',
      label: 'HITL 人工审批门控 (SoD)',
      node_type: 'APPROVAL',
      status: 'WAITING_APPROVAL',
      order: 5,
      x: 770,
      y: 145,
      checkpoint_id: 'schema-chk-05',
      latency_ms: null,
      tokens: null,
      input_preview: { sod_policy: 'requested_by != reviewed_by', interrupt_state: 'PG16_CHECKPOINT_PERSISTED' },
      output_preview: { awaiting: '待 M5 后端接入真实人工审批恢复接口' },
      error_message: null,
      log_lines: ['[SCHEMA] LangGraph interrupt() 持久化检查点，等待异人审批恢复'],
    },
  ],
  edges: [
    { source: 'supervisor_router', target: 'model_gateway_node', label: '推理规划' },
    { source: 'supervisor_router', target: 'rag_tool_node', label: '取证调用' },
    { source: 'model_gateway_node', target: 'risk_branch_node', label: '草案输出' },
    { source: 'rag_tool_node', target: 'risk_branch_node', label: '证据链' },
    { source: 'risk_branch_node', target: 'hitl_approval_node', label: 'risk=HIGH', conditional: true, active: true },
  ],
}

export const DATA_PLATFORM_CONTRACTS: readonly ApiContractDescriptor[] = [
  {
    id: 'data-health',
    method: 'GET',
    endpoint: '/data-api/health/ready',
    summary: '探查企业统一数据平台 PG16 (eaop_data) 与 Redis (eaop:data:) 就绪状态',
    stage: 'LIVE_IAM',
    required_permission: '公开探针（Nginx 拦截 /metrics 与 /internal）',
  },
  {
    id: 'data-connectors',
    method: 'POST',
    endpoint: '/data-api/api/v1/data/integrations/connectors',
    summary: '登记 SFTP/HTTP/DB 连接器（SSRF 阻断 + SFTP Host Key 指纹强校验 + MultiFernet 凭证加密）',
    stage: 'LIVE_IAM',
    required_permission: 'data:integration:manage',
  },
  {
    id: 'data-sync',
    method: 'POST',
    endpoint: '/data-api/api/v1/data/integrations/connectors/{id}/sync',
    summary: '触发确定性幂等数据同步任务（SHA-256 校验和 + 短事务外呼隔离）',
    stage: 'LIVE_IAM',
    required_permission: 'data:integration:execute',
  },
  {
    id: 'data-metadata',
    method: 'GET',
    endpoint: '/data-api/api/v1/data/metadata/assets',
    summary: '检索库/Schema/表/字段目录、PII 敏感分级标签与版本变更快照',
    stage: 'LIVE_IAM',
    required_permission: 'data:metadata:read',
  },
  {
    id: 'data-governance',
    method: 'POST',
    endpoint: '/data-api/api/v1/data/governance/share-policies/evaluate',
    summary: '跨租户共享访问评估（ALLOW/DENY + 字段白名单 + 有效期）与不可变治理审计流水',
    stage: 'LIVE_IAM',
    required_permission: 'data:governance:read',
  },
  {
    id: 'data-quality',
    method: 'POST',
    endpoint: '/data-api/api/v1/data/quality/evaluate',
    summary: '执行 5 类数据质量规则（含 Decimal(18,6) 精度校验）与 DuckDB 实时探查评分',
    stage: 'LIVE_IAM',
    required_permission: 'data:quality:execute',
  },
  {
    id: 'data-lineage',
    method: 'POST',
    endpoint: '/data-api/api/v1/data/lineage/edges',
    summary: '登记表/字段级血缘 DAG（严格防环 409 DATA_LINEAGE_CYCLE_DETECTED）与上下游溯源/影响面分析',
    stage: 'LIVE_IAM',
    required_permission: 'data:lineage:manage',
  },
] as const

const LAST_VISIT_STORAGE_KEY = 'eaop_console_app_last_visit'

export function recordLocalAppVisit(tenantCode: string, appCode: string): string {
  const now = new Date().toISOString()
  try {
    const raw = localStorage.getItem(LAST_VISIT_STORAGE_KEY)
    const map: Record<string, string> = raw ? (JSON.parse(raw) as Record<string, string>) : {}
    map[`${tenantCode}:${appCode}`] = now
    localStorage.setItem(LAST_VISIT_STORAGE_KEY, JSON.stringify(map))
  } catch {
    // Ignore storage quota errors
  }
  return now
}

export function getLocalAppLastVisit(tenantCode: string, appCode: string): string | null {
  try {
    const raw = localStorage.getItem(LAST_VISIT_STORAGE_KEY)
    if (!raw) return null
    const map = JSON.parse(raw) as Record<string, string>
    return map[`${tenantCode}:${appCode}`] ?? null
  } catch {
    return null
  }
}
