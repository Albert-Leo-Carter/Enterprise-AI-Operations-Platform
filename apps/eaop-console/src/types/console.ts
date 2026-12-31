export type BusinessAppLifecycle = 'LIVE' | 'PLANNED'

export type BackendContractStage =
  | 'LIVE_IAM'
  | 'NOT_CONNECTED_M3'
  | 'NOT_CONNECTED_M4'
  | 'NOT_CONNECTED_M5'
  | 'NOT_CONNECTED_M6'
  | 'NOT_CONNECTED_M7'
  | 'PLANNED_PHASE4'

export interface BusinessApplicationItem {
  app_code: string
  name: string
  english_name: string
  domain: string
  description: string
  status: BusinessAppLifecycle
  version_label: string
  port: number
  health_probe_key: 'reconcilex' | 'supplychainx' | 'financex' | 'industrialx' | 'assetx' | 'modelgate'
  entry_url: string | null
  required_permissions: string[]
  capabilities: string[]
  owner_layer: string
  runtime_stack?: string
  is_data_plane?: boolean
}

export interface ApiContractDescriptor {
  id: string
  method: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE' | 'SSE'
  endpoint: string
  summary: string
  stage: BackendContractStage
  required_permission: string
}

// --- M3 Model Gateway Contracts (TypeScript Schema Ready; Backend Planned M3) ---
export type ModelProviderType =
  | 'openai_compatible'
  | 'qwen'
  | 'deepseek'
  | 'gemini'
  | 'claude'
  | 'vllm'
  | 'ollama'
  | 'mock'

export interface ModelProviderContract {
  id: string
  code: string
  name: string
  provider_type: ModelProviderType
  base_url: string
  api_key_masked: string
  health_status: 'HEALTHY' | 'DEGRADED' | 'UNHEALTHY' | 'UNKNOWN'
  status: 'ACTIVE' | 'DISABLED'
  last_health_check_at: string | null
}

export interface RegisteredModelContract {
  id: string
  provider_id: string
  model_code: string
  display_name: string
  model_type: 'CHAT' | 'EMBEDDING' | 'RERANK'
  context_window: number
  input_cost_per_1m_usd: string
  output_cost_per_1m_usd: string
  rpm_limit: number
  tpm_limit: number
  health_status: 'HEALTHY' | 'DEGRADED' | 'UNHEALTHY' | 'UNKNOWN'
  avg_latency_ms: number | null
  today_calls: number | null
  today_tokens: number | null
  today_cost_usd: string | null
}

export interface ModelRoutingPolicyContract {
  id: string
  policy_code: string
  name: string
  strategy: 'PRIORITY_FALLBACK' | 'WEIGHTED' | 'LOWEST_COST' | 'LOWEST_LATENCY'
  primary_model_code: string
  fallback_model_codes: string[]
  max_retries: number
  is_active: boolean
}

// --- M4 & M5 Agent Engine & Multi-Agent Orchestration Contracts ---
export type AgentOrchestrationMode = 'SINGLE_REACT' | 'DAG_PIPELINE' | 'SUPERVISOR' | 'PLANNER_EXECUTOR'

export interface AgentDefinitionContract {
  id: string
  code: string
  name: string
  description: string
  orchestration_mode: AgentOrchestrationMode
  model_policy_code: string
  status: 'DRAFT' | 'ACTIVE' | 'DISABLED'
  risk_level: 'LOW' | 'MEDIUM' | 'HIGH'
  tool_codes: string[]
  kb_codes: string[]
  required_permission: string
  max_steps: number
  timeout_seconds: number
}

export type OrchestrationNodeType = 'AGENT' | 'MODEL' | 'TOOL' | 'CONDITION' | 'APPROVAL' | 'CHECKPOINT'
export type OrchestrationNodeStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'COMPLETED'
  | 'WAITING_APPROVAL'
  | 'FAILED'
  | 'SKIPPED'

export interface OrchestrationNodeSpec {
  id: string
  label: string
  node_type: OrchestrationNodeType
  status: OrchestrationNodeStatus
  order: number
  x: number
  y: number
  checkpoint_id: string | null
  latency_ms: number | null
  tokens: number | null
  input_preview: Record<string, unknown>
  output_preview: Record<string, unknown>
  error_message: string | null
  log_lines: string[]
}

export interface OrchestrationEdgeSpec {
  source: string
  target: string
  label?: string
  conditional?: boolean
  active?: boolean
}

export interface OrchestrationGraphContract {
  run_id: string
  orchestration_mode: AgentOrchestrationMode
  is_schema_preview: boolean
  status: 'QUEUED' | 'RUNNING' | 'WAITING_APPROVAL' | 'COMPLETED' | 'FAILED' | 'CANCELLED'
  nodes: OrchestrationNodeSpec[]
  edges: OrchestrationEdgeSpec[]
}

// --- M6 RAG & Knowledge Base Contracts ---
export type RagRetrievalMode = 'BM25' | 'VECTOR' | 'HYBRID_RRF'
export type VectorBackendType = 'PG_HYBRID' | 'MILVUS_ADAPTER'

export interface KnowledgeBaseContract {
  id: string
  code: string
  name: string
  visibility_scope: 'TENANT_ALL' | 'ORG_SCOPED' | 'ROLE_SCOPED'
  vector_backend: VectorBackendType
  embedding_model_code: string
  document_count: number
  chunk_count: number
  status: 'READY' | 'INDEXING' | 'ERROR'
}

export interface RagQueryConfigContract {
  kb_ids: string[]
  query: string
  retrieval_mode: RagRetrievalMode
  top_k: number
  bm25_weight: number
  vector_weight: number
  enable_rrf: boolean
  enable_reranker: boolean
  vector_backend: VectorBackendType
}

// --- Navigation & Global Search ---
export interface ConsoleNavItem {
  path: string
  name: string
  label: string
  group: 'COMMAND' | 'AI_HUB' | 'DATA_OPS' | 'GOVERNANCE'
  icon: string
  anyPerms?: string[]
  keywords: string[]
  badge?: string
}

export interface SystemServiceHealth {
  key: 'iam' | 'ai_platform' | 'observability' | 'reconcilex' | 'iam_admin'
  name: string
  layer: 'L2_IAM' | 'L2_AI' | 'L3_APP' | 'L1_ADMIN'
  status: 'HEALTHY' | 'DEGRADED' | 'NOT_CONNECTED' | 'EXTERNAL_LINK'
  detail: string
  checked_at: string
}
