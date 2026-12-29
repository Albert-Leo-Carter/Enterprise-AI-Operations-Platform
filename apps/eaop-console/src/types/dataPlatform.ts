export interface DataHealthReady {
  status: string
  service?: string
  database?: string
  redis?: string
  details?: Record<string, unknown>
}

// ---------- 1. Data Integration (/api/v1/data/integrations) ----------
export type ConnectorType = 'SFTP' | 'HTTP' | 'DB'

export interface ConnectorCreatePayload {
  connector_code: string
  name: string
  connector_type: ConnectorType
  endpoint_url: string
  sftp_host_key_fingerprint?: string | null
  db_driver?: string | null
  config?: Record<string, unknown>
  credentials?: Record<string, unknown> | null
}

export interface ConnectorRecord {
  id: string
  tenant_id: string
  connector_code: string
  name: string
  connector_type: ConnectorType | string
  endpoint_url: string
  sftp_host_key_fingerprint: string | null
  db_driver: string | null
  config: Record<string, unknown>
  has_credentials: boolean
  enabled: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface SyncExecutePayload {
  idempotency_key: string
  presented_sftp_fingerprint?: string | null
  http_method?: 'GET' | 'POST'
  request_params?: Record<string, unknown>
  sample_records?: Record<string, unknown>[] | null
}

export interface SyncJobRunRecord {
  id: string
  tenant_id: string
  connector_id: string
  idempotency_key: string
  status: string
  records_fetched: number
  records_loaded: number
  checksum_sha256: string
  http_status_code: number | null
  error_message: string | null
  trace_id: string
  triggered_by: string
  started_at: string
  completed_at: string | null
  created_at: string
  idempotent_replay: boolean
}

// ---------- 2. Unified Metadata (/api/v1/data/metadata) ----------
export type PIILevel = 'PUBLIC' | 'INTERNAL' | 'CONFIDENTIAL' | 'RESTRICTED_PII'
export type PIITag = 'NONE' | 'PHONE' | 'EMAIL' | 'ID_CARD' | 'BANK_CARD' | 'NAME' | 'ADDRESS' | 'CREDENTIAL'
export type MetadataAssetType = 'TABLE' | 'VIEW' | 'DATASET'

export interface AssetFieldInput {
  field_name: string
  data_type: string
  nullable?: boolean
  is_primary_key?: boolean
  pii_tag?: PIITag
  sensitivity_level?: PIILevel
  description?: string
}

export interface AssetFieldRecord {
  id: string
  field_name: string
  data_type: string
  nullable: boolean
  is_primary_key: boolean
  pii_tag: PIITag | string
  sensitivity_level: PIILevel | string
  description: string
}

export interface AssetCreatePayload {
  database_name: string
  schema_name?: string
  table_name: string
  asset_type?: MetadataAssetType
  domain?: string
  business_owner: string
  pii_level?: PIILevel
  description?: string
  tags?: string[]
  fields?: AssetFieldInput[]
}

export interface AssetUpdatePayload {
  business_owner?: string
  domain?: string
  pii_level?: PIILevel
  description?: string
  tags?: string[]
  fields?: AssetFieldInput[]
  change_summary: string
}

export interface AssetVersionRecord {
  id: string
  asset_id: string
  version_number: number
  change_summary: string
  schema_snapshot: Record<string, unknown>
  changed_by: string
  created_at: string
}

export interface MetadataAssetRecord {
  id: string
  tenant_id: string
  asset_qualified_name: string
  database_name: string
  schema_name: string
  table_name: string
  asset_type: MetadataAssetType | string
  domain: string
  business_owner: string
  pii_level: PIILevel | string
  description: string
  tags: string[]
  current_version: number
  fields: AssetFieldRecord[]
  created_by: string
  created_at: string
  updated_at: string
}

// ---------- 3. Data Governance (/api/v1/data/governance) ----------
export type MaskStrategy = 'REDACT_PII' | 'FULL_MASK' | 'PARTIAL_MASK' | 'HASH_SHA256'

export interface ClassificationPolicyCreatePayload {
  policy_code: string
  name: string
  field_pattern: string
  sensitivity_level: PIILevel
  pii_tag?: string
  default_masking_strategy?: MaskStrategy
}

export interface ClassificationPolicyRecord {
  id: string
  tenant_id: string
  policy_code: string
  name: string
  field_pattern: string
  sensitivity_level: PIILevel | string
  pii_tag: string
  default_masking_strategy: MaskStrategy | string
  enabled: boolean
  created_by: string
  created_at: string
}

export interface MaskingRuleCreatePayload {
  rule_code: string
  name: string
  target_field: string
  strategy?: MaskStrategy
  exempt_roles?: string[]
}

export interface MaskingRuleRecord {
  id: string
  tenant_id: string
  rule_code: string
  name: string
  target_field: string
  strategy: MaskStrategy | string
  exempt_roles: string[]
  enabled: boolean
  created_by: string
  created_at: string
}

export interface MaskingPreviewPayload {
  records: Record<string, unknown>[]
}

export interface MaskingPreviewResult {
  records: Record<string, unknown>[]
}

export interface CrossTenantSharePolicyCreatePayload {
  policy_code: string
  asset_qualified_name: string
  target_tenant_id: string
  allowed_fields: string[]
  require_masking?: boolean
  purpose?: string
  expires_at?: string | null
}

export interface CrossTenantSharePolicyRecord {
  id: string
  tenant_id: string
  policy_code: string
  asset_qualified_name: string
  target_tenant_id: string
  allowed_fields: string[]
  require_masking: boolean
  purpose: string
  status: string
  expires_at: string | null
  created_by: string
  created_at: string
}

export interface ShareEvaluatePayload {
  asset_qualified_name: string
  target_tenant_id: string
  requested_fields: string[]
}

export interface ShareEvaluateResult {
  allowed: boolean
  decision: 'ALLOW' | 'DENY'
  reason: string
  matched_policy_code: string | null
  approved_fields: string[]
  denied_fields: string[]
  require_masking: boolean
}

export interface GovernanceAuditEventRecord {
  id: string
  tenant_id: string
  event_type: string
  resource_type: string
  resource_id: string
  actor_id: string
  decision: string
  details: Record<string, unknown>
  trace_id: string
  created_at: string
}

// ---------- 4. Data Quality (/api/v1/data/quality) ----------
export type QualityRuleType = 'COMPLETENESS' | 'UNIQUENESS' | 'RANGE' | 'REGEX' | 'DECIMAL_PRECISION'
export type QualitySeverity = 'WARN' | 'ERROR' | 'CRITICAL'

export interface QualityRuleCreatePayload {
  rule_code: string
  name: string
  asset_qualified_name: string
  field_name: string
  rule_type: QualityRuleType
  params?: Record<string, unknown>
  threshold?: string | number
  severity?: QualitySeverity
}

export interface QualityRuleRecord {
  id: string
  tenant_id: string
  rule_code: string
  name: string
  asset_qualified_name: string
  field_name: string
  rule_type: QualityRuleType | string
  params: Record<string, unknown>
  threshold: string
  severity: QualitySeverity | string
  enabled: boolean
  created_by: string
  created_at: string
}

export interface QualityProfileExecutePayload {
  asset_qualified_name: string
  records: Record<string, unknown>[]
  rule_codes?: string[] | null
}

export interface QualityRuleEvalItem {
  rule_code: string
  rule_type: string
  field_name: string
  severity: string
  passed: boolean
  pass_rate: string
  threshold: string
  failed_rows?: number
  total_rows?: number
  message?: string
}

export interface QualityRunLogRecord {
  id: string
  tenant_id: string
  asset_qualified_name: string
  engine_name: string
  total_rows: number
  rules_evaluated: number
  rules_passed: number
  overall_score: string
  status: string
  rule_results: QualityRuleEvalItem[]
  triggered_by: string
  trace_id: string
  created_at: string
}

// ---------- 5. Data Lineage (/api/v1/data/lineage) ----------
export type LineageNodeType = 'TABLE' | 'FIELD'
export type LineageTransformType = 'DIRECT' | 'AGGREGATE' | 'JOIN' | 'FILTER' | 'MASKED' | 'DERIVED'

export interface LineageNodeCreatePayload {
  node_type: LineageNodeType
  asset_qualified_name: string
  field_name?: string | null
  metadata?: Record<string, unknown>
}

export interface LineageNodeRecord {
  id: string
  tenant_id: string
  node_key: string
  node_type: LineageNodeType | string
  asset_qualified_name: string
  field_name: string | null
  metadata: Record<string, unknown>
  created_by: string
  created_at: string
}

export interface LineageEdgeCreatePayload {
  upstream_node_id: string
  downstream_node_id: string
  transformation_type?: LineageTransformType
  transformation_expr?: string
}

export interface LineageEdgeRecord {
  id: string
  tenant_id: string
  upstream_node_id: string
  downstream_node_id: string
  transformation_type: LineageTransformType | string
  transformation_expr: string
  created_by: string
  created_at: string
}

export interface LineageTraversalNode {
  node_id: string
  node_key: string
  node_type: LineageNodeType | string
  asset_qualified_name: string
  field_name: string | null
  hop_distance: number
}

export interface LineageTraversalEdge {
  upstream_node_id: string
  downstream_node_id: string
}

export interface LineageAnalysisResult {
  root_node: LineageNodeRecord
  direction: 'downstream' | 'upstream'
  max_depth: number
  total_related_nodes: number
  nodes: LineageTraversalNode[]
  edges: LineageTraversalEdge[]
}
