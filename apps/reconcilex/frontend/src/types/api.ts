// All monetary fields are strictly typed as string to prevent IEEE-754 float precision loss.
export type MoneyString = string

export interface ApiResponse<T> {
  code: string
  message: string
  data: T
  trace_id: string
}

export interface PaginatedData<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface UserProfile {
  user_id: string
  tenant_id: string
  tenant_code: string
  tenant_name: string
  email: string
  full_name: string
  roles: string[]
  permissions: string[]
  approval_policy: {
    low_risk_threshold?: MoneyString
    high_risk_threshold?: MoneyString
  }
}

export interface TokenResponse {
  access_token: string
  token_type: string
  profile: UserProfile
}

export interface TenantUserSummary {
  id: string
  email: string
  full_name: string
  is_active: boolean
  roles: string[]
  created_at: string
}

export interface DataSource {
  id: string
  tenant_id: string
  code: string
  name: string
  system_type: 'ORDER' | 'PAYMENT' | 'ERP'
  ingest_mode: 'FILE' | 'API' | 'SFTP'
  timezone: string
  default_currency: string
  is_active: boolean
  created_at: string
}

export interface MappingTemplate {
  id: string
  tenant_id: string
  data_source_id: string
  name: string
  version: number
  file_format: 'CSV' | 'XLSX' | 'JSON'
  header_row_index: number
  column_mappings: Record<string, string>
  status_mappings: Record<string, string>
  sign_rules: Record<string, unknown>
  is_active: boolean
  created_at: string
}

export interface StandardizedRowPreview {
  raw_row_number: number
  business_key: string
  parent_business_key: string | null
  external_ref_key: string | null
  trans_type: string
  currency: string
  gross_amount: MoneyString
  fee_amount: MoneyString
  net_amount: MoneyString
  standard_status: string
  raw_status: string
  biz_time: string
  biz_date: string
  duplicate_flag: string
}

export interface MappingPreviewResponse {
  total_rows: number
  valid_rows: number
  duplicate_rows: number
  error_rows: number
  total_amount: MoneyString
  sample_rows: StandardizedRowPreview[]
  sample_errors: Array<{ row_number: number; error: string }>
}

export interface ImportBatch {
  id: string
  tenant_id: string
  data_source_id: string
  mapping_template_id: string | null
  business_date_start: string
  business_date_end: string
  file_name: string
  file_sha256: string
  idempotency_key: string
  status: string
  total_rows: number
  valid_rows: number
  duplicate_rows: number
  error_rows: number
  total_amount: MoneyString
  error_summary: Record<string, unknown> | null
  parquet_path: string | null
  created_by: string
  created_at: string
}

export interface StandardizedTransaction {
  id: string
  batch_id: string
  data_source_id: string
  system_type: string
  business_key: string
  parent_business_key: string | null
  external_ref_key: string | null
  trans_type: string
  currency: string
  gross_amount: MoneyString
  fee_amount: MoneyString
  net_amount: MoneyString
  standard_status: string
  raw_status: string
  biz_time: string
  biz_date: string
  counterparty_id: string | null
  dedup_hash: string
  duplicate_flag: string
  raw_row_number: number
}

export interface ReconciliationRule {
  id: string
  tenant_id: string
  name: string
  recon_scope: 'ORDER_PAYMENT' | 'ORDER_ERP' | 'PAYMENT_ERP' | 'THREE_WAY'
  left_source_id: string
  right_source_id: string
  third_source_id: string | null
  amount_field: 'gross_amount' | 'net_amount'
  amount_tolerance: MoneyString
  enable_1_to_n: boolean
  enable_n_to_1: boolean
  enable_subset_match: boolean
  cross_period_days: number
  carryover_window_days?: number
  match_key_config: Record<string, unknown>
  status_compatibility_matrix: Record<string, string[]>
  version: number
  is_active: boolean
  created_at: string
}

export interface ReconciliationJob {
  id: string
  tenant_id: string
  rule_id: string
  rule_snapshot: Record<string, unknown>
  input_batch_ids: Record<string, string[]>
  biz_date_start: string
  biz_date_end: string
  idempotency_key: string
  status: string
  current_stage: string
  left_total_count: number
  right_total_count: number
  left_total_amount: MoneyString
  right_total_amount: MoneyString
  matched_count: number
  matched_amount: MoneyString
  exception_count: number
  unresolved_exception_count: number
  net_diff_amount: MoneyString
  carryover_settled_count?: number
  carryover_settled_amount?: MoneyString
  started_at: string | null
  finished_at: string | null
  created_by: string
  created_at: string
}

export interface MatchItem {
  id: string
  transaction_id: string
  side: string
  allocated_amount: MoneyString
}

export interface ReconciliationMatch {
  id: string
  job_id: string
  match_relation: string
  match_stage: string
  match_status: string
  match_key_value: string
  left_amount: MoneyString
  right_amount: MoneyString
  diff_amount: MoneyString
  items: MatchItem[]
}

export interface JobSummaryReport {
  job_id: string
  rule_name: string
  recon_scope: string
  status: string
  biz_date_start: string
  biz_date_end: string
  left_total_count: number
  right_total_count: number
  left_total_amount: MoneyString
  right_total_amount: MoneyString
  matched_count: number
  matched_amount: MoneyString
  match_rate_pct: string
  exception_count: number
  unresolved_exception_count: number
  net_diff_amount: MoneyString
  carryover_settled_count?: number
  carryover_settled_amount?: MoneyString
  exception_breakdown: Record<string, number>
  relation_breakdown: Record<string, number>
}

export interface ReconciliationException {
  id: string
  tenant_id: string
  job_id: string
  match_id: string | null
  exception_type: string
  severity: string
  primary_business_key: string
  related_tx_ids: Record<string, string[]>
  expected_amount: MoneyString
  actual_amount: MoneyString
  diff_amount: MoneyString
  diff_detail: Record<string, unknown>
  status: string
  assigned_to: string | null
  version: number
  created_at: string
  updated_at: string
}

export interface AiAnalysisRun {
  id: string
  tenant_id: string
  exception_id: string
  langgraph_thread_id: string
  status: string
  root_cause_category: string | null
  root_cause_summary: string | null
  evidence_chain: Array<{
    source_table: string
    record_id: string
    system_type: string
    summary: string
    key_fields: Record<string, string>
  }>
  suggested_actions: Array<{
    action_type: string
    adjustment_amount: MoneyString
    rationale: string
    risk_level: string
    required_approval_levels: number
  }>
  confidence_score: string | null
  guardrail_report: {
    passed?: boolean
    errors?: string[]
    checked_rules?: string[]
  }
  model_name: string
  token_usage: Record<string, number>
  created_at: string
}

export interface ApprovalRecord {
  id: string
  resolution_id: string
  approval_level: number
  approver_id: string
  decision: 'APPROVED' | 'REJECTED'
  comment: string | null
  snapshot_hash: string
  decided_at: string
}

export interface ExceptionResolution {
  id: string
  tenant_id: string
  exception_id: string
  ai_analysis_id: string | null
  action_type: string
  adjustment_amount: MoneyString
  reason: string
  attachments: string[]
  risk_level: string
  required_approval_levels: number
  current_approval_level: number
  status: string
  proposer_id: string
  version: number
  created_at: string
  approvals: ApprovalRecord[]
}

export interface ReverificationRun {
  id: string
  job_id: string
  exception_id: string | null
  resolution_id: string | null
  before_diff_amount: MoneyString
  after_diff_amount: MoneyString
  verify_result: 'PASSED' | 'FAILED'
  verify_detail: Record<string, unknown>
  triggered_by: string
  created_at: string
}

export interface ExceptionDetail {
  exception: ReconciliationException
  transactions: {
    left: Array<Record<string, string | null>>
    right: Array<Record<string, string | null>>
    third: Array<Record<string, string | null>>
  }
  ai_analyses: AiAnalysisRun[]
  resolutions: ExceptionResolution[]
  reverifications: ReverificationRun[]
}

export interface AuditLogItem {
  id: string
  tenant_id: string
  actor_type: string
  actor_id: string
  actor_display_name?: string | null
  action: string
  resource_type: string
  resource_id: string | null
  before_state: Record<string, unknown> | null
  after_state: Record<string, unknown> | null
  trace_id: string
  client_ip: string | null
  created_at: string
}

export interface CrossPeriodCarryover {
  id: string
  tenant_id: string
  origin_job_id: string
  origin_exception_id: string
  origin_resolution_id: string | null
  origin_batch_resolution_id: string | null
  rule_id: string
  recon_scope: string
  pair_scope: string
  anchor_side: string
  waiting_side: string
  origin_tx_id: string
  match_business_key: string
  match_parent_key: string | null
  match_external_key: string | null
  currency: string
  expected_amount: MoneyString
  origin_biz_date: string
  target_settle_date: string
  status: string
  settled_job_id: string | null
  settled_match_id: string | null
  settled_tx_ids: string[]
  settled_amount: MoneyString | null
  settled_diff_amount: MoneyString | null
  settled_at: string | null
  settled_biz_date?: string | null
  version: number
  created_at: string
  updated_at: string
}

export interface CarryoverSummary {
  open_count: number
  open_amount: MoneyString
  settled_count: number
  settled_amount: MoneyString
  expired_count: number
  expired_amount: MoneyString
  cancelled_count: number
}

export interface AiClusterRun {
  id: string
  tenant_id: string
  job_id: string
  cluster_id: string | null
  langgraph_thread_id: string
  status: string
  sampled_exception_ids: string[]
  target_exception_count: number
  total_abs_diff_amount: MoneyString
  root_cause_category: string | null
  root_cause_summary: string | null
  evidence_chain: AiAnalysisRun['evidence_chain']
  suggested_actions: Array<{
    action_type: string
    adjustment_amount: MoneyString
    adjustment_mode?: string
    cluster_total_abs_diff?: MoneyString
    rationale: string
    risk_level: string
    required_approval_levels: number
    requires_voucher?: boolean
  }>
  confidence_score: string | null
  guardrail_report: AiAnalysisRun['guardrail_report']
  model_name: string
  token_usage: Record<string, number>
  created_at: string
}

export interface ExceptionCluster {
  id: string
  tenant_id: string
  job_id: string
  cluster_key: string
  cluster_label: string
  exception_type: string
  severity: string
  diff_direction: string
  system_pattern: string
  currency: string
  member_count: number
  open_member_count: number
  open_exception_ids: string[]
  total_abs_diff_amount: MoneyString
  net_diff_amount: MoneyString
  sample_exception_ids: string[]
  status: string
  version: number
  created_at: string
  updated_at: string
  latest_ai_run: AiClusterRun | null
}

export interface BatchApprovalRecord {
  id: string
  batch_resolution_id: string
  approval_level: number
  approver_id: string
  decision: 'APPROVED' | 'REJECTED'
  comment: string | null
  snapshot_hash: string
  decided_at: string
}

export interface BatchResolutionItem {
  id: string
  exception_id: string
  before_diff_amount: MoneyString
  adjustment_amount: MoneyString
  verify_status: string
  error_message: string | null
}

export interface BatchResolution {
  id: string
  tenant_id: string
  job_id: string
  cluster_id: string | null
  ai_cluster_run_id: string | null
  exception_type: string
  action_type: string
  adjustment_mode: string
  item_count: number
  total_abs_diff_amount: MoneyString
  total_adjustment_amount: MoneyString
  reason: string
  attachments: string[]
  risk_level: string
  required_approval_levels: number
  current_approval_level: number
  status: string
  proposer_id: string
  version: number
  created_at: string
  updated_at: string
  approvals: BatchApprovalRecord[]
  items: BatchResolutionItem[]
}

export interface RuntimeMode {
  allow_dev_bootstrap: boolean
  allow_self_registration: boolean
}

export interface ImportRowError {
  id: string
  batch_id: string
  row_number: number
  error_message: string
  raw_payload: Record<string, unknown>
  created_at: string
}

export interface DailyReconTrendPoint {
  biz_date: string
  job_count: number
  matched_count: number
  exception_count: number
  matched_amount: MoneyString
  carryover_settled_amount: MoneyString
  net_diff_amount: MoneyString
  match_rate_pct: string
}

export interface ExceptionTypeMetric {
  exception_type: string
  count: number
  open_count: number
  abs_diff_amount: MoneyString
}

export interface CarryoverAgingBucket {
  bucket: 'NORMAL' | 'DUE_SOON' | 'OVERDUE'
  label: string
  count: number
  amount: MoneyString
}

export interface AnalyticsOverview {
  engine: string
  window_days: number
  total_jobs: number
  total_batches: number
  completed_batches: number
  active_sources_by_type: Record<string, number>
  total_matched_amount: MoneyString
  total_carryover_settled_amount: MoneyString
  total_net_diff_amount: MoneyString
  overall_match_rate_pct: string
  open_exceptions_count: number
  unresolved_exceptions_count: number
  total_exceptions_count: number
  pending_single_approvals: number
  pending_batch_approvals: number
  carryover_open_count: number
  carryover_open_amount: MoneyString
  carryover_settled_count: number
  carryover_settled_amount: MoneyString
  carryover_expired_count: number
  carryover_expired_amount: MoneyString
  daily_trend: DailyReconTrendPoint[]
  exception_breakdown: ExceptionTypeMetric[]
  carryover_aging: CarryoverAgingBucket[]
}

export interface DataConnector {
  id: string
  tenant_id: string
  data_source_id: string
  mapping_template_id: string
  name: string
  connector_type: 'SFTP' | 'HTTP_API' | 'WEBHOOK'
  config_json: Record<string, unknown>
  credentials_summary: {
    has_password?: boolean
    has_private_key?: boolean
    has_api_token?: boolean
    has_api_key?: boolean
    has_webhook_secret?: boolean
    username?: string
    api_token_hint?: string
    api_key_hint?: string
    webhook_secret_prefix?: string
  }
  webhook_token: string | null
  webhook_ingest_path: string | null
  webhook_secret_once: string | null
  schedule_cron: string | null
  schedule_enabled: boolean
  next_run_at: string | null
  last_run_at: string | null
  last_run_status: string | null
  is_active: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface ConnectorTestResult {
  ok: boolean
  connector_type: string
  detail: Record<string, unknown>
}

export interface ConnectorRun {
  id: string
  tenant_id: string
  connector_id: string
  trigger_mode: 'SCHEDULED' | 'MANUAL' | 'WEBHOOK' | 'RETRY'
  idempotency_key: string
  status: string
  files_discovered: number
  files_ingested: number
  files_skipped: number
  batches_created: string[]
  checkpoint_before: Record<string, unknown> | null
  checkpoint_after: Record<string, unknown> | null
  error_message: string | null
  triggered_by: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
}

export interface ColdArchiveRecord {
  id: string
  batch_id: string
  data_source_id: string
  archive_backend: string
  archive_uri: string
  compression_codec: string
  source_file_bytes: number
  archived_file_bytes: number
  saved_bytes: number
  compression_ratio: number
  row_count: number
  total_amount: MoneyString
  archive_sha256: string
  business_date_start: string
  business_date_end: string
  status: 'ARCHIVING' | 'VERIFIED' | 'FAILED' | string
  verified_at: string | null
  hot_source_pruned: boolean
  error_message: string | null
  triggered_by: string | null
  created_at: string
  updated_at: string
}

export interface ColdArchiveListResponse {
  items: ColdArchiveRecord[]
  total: number
  verified_count: number
  total_source_bytes: number
  total_archived_bytes: number
  total_saved_bytes: number
}

export interface ColdArchiveRunResponse {
  dry_run: boolean
  scanned: number
  archived: number
  skipped: number
  failed: number
  details: Array<{
    batch_id: string
    archive_id?: string
    business_date_end?: string
    outcome: 'ARCHIVED' | 'ELIGIBLE' | 'SKIPPED' | 'FAILED' | string
    reason?: string
    source_file_bytes?: number
    archived_file_bytes?: number
    saved_bytes?: number
    hot_source_pruned?: boolean
  }>
}

export interface ColdArchiveVerifyResponse {
  archive_id: string
  batch_id: string
  verified: boolean
  sha256_match: boolean
  row_count_match: boolean
  amount_exact_zero: boolean
  expected_amount: MoneyString
  actual_amount: MoneyString
  diff_amount: MoneyString
  verified_at: string
}

export interface OpsHealthSnapshot {
  service: string
  version: string
  app_env: string
  overall_status: 'healthy' | 'degraded' | string
  database: 'ok' | 'error' | string
  redis: 'ok' | 'error' | 'optional_offline' | string
  metrics_external_isolated: boolean
  db_pool: Record<string, number>
  celery_queues: Record<string, number>
  cold_archive_policy: {
    enabled: boolean
    retention_days: number
    zstd_level: number
    prune_hot_files_default: boolean
    backend: string
  }
  tenant_archive_summary: {
    total_records: number
    verified_count: number
    failed_count: number
    completed_batches_total: number
    unarchived_completed_batches: number
    total_source_bytes: number
    total_archived_bytes: number
    total_saved_bytes: number
    compression_ratio: number
  }
  checked_at: string
}
