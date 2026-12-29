/**
 * TypeScript contracts for EAOP Phase 3 M6:
 * Knowledge Base, Hybrid RAG, 5-Layer Controlled Memory & Unified Tool Registry.
 * Strictly aligned 1:1 with `ai/rag-engine/app/schemas/m6.py`.
 */

export interface RagEngineHealthReady {
  status: string
  service?: string
  database?: string
  redis?: string
  checks?: Record<string, unknown>
}

// --- Knowledge Base & Documents ---

export type KbVisibilityScope = 'TENANT_ALL' | 'ORG_SCOPED' | 'ROLE_SCOPED'

export interface KnowledgeBaseRecord {
  id: string
  tenant_id: string
  code: string
  name: string
  description: string
  visibility_scope: KbVisibilityScope | string
  allowed_org_ids: string[]
  allowed_role_codes: string[]
  embedding_model_code: string
  vector_backend: string
  chunk_size: number
  chunk_overlap: number
  status: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface KnowledgeBaseCreatePayload {
  code: string
  name: string
  description?: string
  visibility_scope?: KbVisibilityScope
  allowed_org_ids?: string[]
  allowed_role_codes?: string[]
  embedding_model_code?: string
  vector_backend?: string
  chunk_size?: number
  chunk_overlap?: number
}

export interface KnowledgeBaseUpdatePayload {
  name?: string
  description?: string
  visibility_scope?: KbVisibilityScope
  allowed_org_ids?: string[]
  allowed_role_codes?: string[]
  status?: string
}

export interface DocumentIngestPayload {
  filename: string
  file_type?: string | null
  content?: string | null
  content_base64?: string | null
  visibility_override?: Record<string, unknown> | null
}

export interface KnowledgeDocumentRecord {
  id: string
  tenant_id: string
  kb_id: string
  filename: string
  file_type: string
  file_size_bytes: number
  sha256_hash: string
  status: string
  chunk_count: number
  error_message: string | null
  visibility_override: Record<string, unknown> | null
  uploaded_by: string
  created_at: string
  updated_at: string
}

export interface DocumentChunkRecord {
  id: string
  document_id: string
  chunk_index: number
  section_title: string
  page_anchor: string
  content: string
  token_count: number
  metadata_json: Record<string, unknown>
  created_at: string
}

// --- Hybrid RAG Query & Audits ---

export interface RagQueryPayload {
  query: string
  kb_ids?: string[] | null
  top_k?: number
  bm25_weight?: number
  vector_weight?: number
  use_rerank?: boolean
  rerank_model?: string | null
}

export interface RagCitationRecord {
  citation_id: string
  kb_id: string
  kb_name: string
  document_id: string
  filename: string
  chunk_id: string
  chunk_index: number
  section_title: string
  page_anchor: string
  score: number
  bm25_rank: number | null
  vector_rank: number | null
  rrf_score: number
  rerank_score: number | null
  snippet: string
}

export interface RagQueryResult {
  query: string
  authorized_kb_ids: string[]
  vector_backend: string
  rerank_used: boolean
  latency_ms: number
  citations: RagCitationRecord[]
}

export interface RagAuditRecord {
  id: string
  tenant_id: string
  user_id: string
  trace_id: string
  query_hash: string
  query_redacted: string
  authorized_kb_count: number
  result_count: number
  vector_backend: string
  rerank_used: boolean
  latency_ms: number
  created_at: string
}

// --- 5-Layer Controlled Memory ---

export type MemoryLayerType =
  | 'SHORT_TERM_SESSION'
  | 'LONG_TERM_USER'
  | 'AGENT_RUN'
  | 'BUSINESS_TASK'
  | 'ENTERPRISE_KNOWLEDGE'

export interface MemoryWritePayload {
  memory_type: MemoryLayerType
  category?: string
  content: string
  session_id?: string | null
  agent_id?: string | null
  run_id?: string | null
  app_code?: string | null
  business_key?: string | null
  entity_key?: string | null
  source_type?: string
  source_run_id?: string | null
  confidence?: number
  importance_score?: number
  ttl_seconds?: number | null
  metadata?: Record<string, unknown>
}

export interface MemoryRecord {
  id: string
  tenant_id: string
  memory_type: MemoryLayerType | string
  category: string
  owner_user_id: string
  agent_id: string | null
  run_id: string | null
  app_code: string | null
  business_key: string | null
  entity_key: string | null
  content_redacted: string
  source_type: string
  confidence: number
  importance_score: number
  metadata_redacted: Record<string, unknown>
  approved_by: string | null
  expires_at: string | null
  created_at: string
}

export interface MemoryRetrievePayload {
  query: string
  memory_types?: MemoryLayerType[] | null
  agent_id?: string | null
  app_code?: string | null
  business_key?: string | null
  session_id?: string | null
  limit?: number
}

export interface MemoryCleanupResult {
  purged_count: number
  memory_type: string
}

export interface MemoryErasePayload {
  target_user_id?: string | null
  memory_types?: MemoryLayerType[] | null
  reason?: string
}

export interface MemoryEraseResult {
  erased_pg_count: number
  erased_redis_keys: number
  target_user_id: string | null
}

export interface MemoryAuditRecord {
  id: string
  tenant_id: string
  actor_user_id: string
  target_user_id: string | null
  trace_id: string
  action: string
  memory_type: string
  affected_count: number
  details_redacted: Record<string, unknown> | string | null
  created_at: string
}

// --- Unified Tool Registry ---

export type ToolProtocol = 'OPENAPI' | 'MCP' | 'REST' | 'FUNCTION'
export type ToolRiskLevel = 'LOW' | 'MEDIUM' | 'HIGH'
export type ToolGranteeType = 'ROLE' | 'USER' | 'ORG' | 'APP'

export interface ToolRegisterPayload {
  tool_code: string
  name: string
  description?: string
  protocol?: ToolProtocol
  endpoint_url: string
  http_method?: string
  contract_schema?: Record<string, unknown>
  input_schema?: Record<string, unknown>
  output_schema?: Record<string, unknown>
  required_permissions?: string[]
  allowed_roles?: string[]
  allowed_app_codes?: string[]
  risk_level?: ToolRiskLevel
  rate_limit_rpm?: number
  timeout_seconds?: number
  enabled?: boolean
}

export interface ToolUpdatePayload {
  name?: string
  description?: string
  endpoint_url?: string
  http_method?: string
  contract_schema?: Record<string, unknown>
  required_permissions?: string[]
  allowed_roles?: string[]
  allowed_app_codes?: string[]
  risk_level?: ToolRiskLevel
  rate_limit_rpm?: number
  timeout_seconds?: number
  enabled?: boolean
}

export interface ToolRecord {
  id: string
  tenant_id: string
  tool_code: string
  name: string
  description: string
  protocol: ToolProtocol | string
  endpoint_url: string
  http_method: string
  contract_schema: Record<string, unknown>
  input_schema: Record<string, unknown>
  output_schema: Record<string, unknown>
  required_permissions: string[]
  allowed_roles: string[]
  allowed_app_codes: string[]
  risk_level: ToolRiskLevel | string
  rate_limit_rpm: number
  timeout_seconds: number
  enabled: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface ToolGrantCreatePayload {
  grantee_type: ToolGranteeType
  grantee_id: string
  max_rpm_override?: number | null
  enabled?: boolean
}

export interface ToolGrantRecord {
  id: string
  tenant_id: string
  tool_id: string
  grantee_type: ToolGranteeType | string
  grantee_id: string
  max_rpm_override: number | null
  enabled: boolean
  granted_by: string
  created_at: string
}

export interface ToolInvokePayload {
  arguments?: Record<string, unknown>
  headers?: Record<string, string>
}

export interface ToolInvokeResult {
  tool_id: string
  tool_code: string
  protocol: string
  status: string
  http_status: number | null
  latency_ms: number
  result: unknown
}

export interface ToolAuditRecord {
  id: string
  tenant_id: string
  tool_id: string | null
  tool_code: string
  user_id: string
  trace_id: string
  protocol: string
  status: string
  http_status: number | null
  latency_ms: number
  request_summary_redacted: Record<string, unknown> | string | null
  error_message_redacted: string | null
  created_at: string
}
