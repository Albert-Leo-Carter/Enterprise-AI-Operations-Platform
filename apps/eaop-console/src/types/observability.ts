export type ObsSourceModule =
  | 'model_gateway'
  | 'agent_engine'
  | 'orchestration'
  | 'rag_engine'
  | 'memory'
  | 'tool_registry'
  | 'observability'

export type ObsSpanStatus = 'OK' | 'ERROR' | 'TIMEOUT' | 'CANCELLED'

export type AlertMetricType =
  | 'LATENCY_P95_MS'
  | 'LATENCY_P99_MS'
  | 'ERROR_RATE_PCT'
  | 'DAILY_COST_DECIMAL'
  | 'HALLUCINATION_RATE_PCT'

export type AlertSeverity = 'INFO' | 'WARNING' | 'CRITICAL'

export interface ObservabilityHealthReady {
  status: string
  service?: string
  database?: string
  redis?: string
  checks?: Record<string, unknown>
}

export interface ObsModuleStats {
  source_module: ObsSourceModule | string
  request_count: number
  error_count: number
  error_rate_pct: number
  p50_latency_ms: number
  p95_latency_ms: number
  p99_latency_ms: number
  total_tokens: number
  cost_by_currency: Record<string, string>
}

export interface ObsOverviewData {
  scope: 'HQ_CROSS_TENANT_READONLY' | 'TENANT_SCOPED' | string
  tenant_id: string | null
  observed_tenant_count: number
  window_hours: number
  total_requests: number
  unique_traces: number
  error_requests: number
  error_rate_pct: number
  latency_ms: {
    p50: number
    p95: number
    p99: number
    avg: number
  }
  tokens: {
    input: number
    output: number
    cached: number
    total: number
  }
  cost_by_currency: Record<string, string>
  by_module: ObsModuleStats[]
  alerts_triggered_count: number
  critical_alerts_count: number
  eval_runs_count: number
  avg_eval_accuracy: number | null
  avg_hallucination_rate: number
}

export interface CostLedgerCurrencySummary {
  currency: string
  record_count: number
  input_tokens: number
  output_tokens: number
  cached_tokens: number
  total_tokens: number
  input_cost: string
  output_cost: string
  total_cost: string
}

export interface CostLedgerBreakdownRow {
  billing_date: string
  currency: string
  source_module: ObsSourceModule | string
  model_code: string
  record_count: number
  input_tokens: number
  output_tokens: number
  total_tokens: number
  total_cost: string
}

export interface CostLedgerData {
  days: number
  rounding_mode: string
  precision: string
  totals_by_currency: CostLedgerCurrencySummary[]
  breakdown: CostLedgerBreakdownRow[]
}

export interface TraceSummaryItem {
  trace_id: string
  tenant_id: string
  span_count: number
  modules: string[]
  status: 'OK' | 'ERROR' | string
  total_latency_ms: number
  total_tokens: number
  cost_by_currency: Record<string, string>
  latest_at: string
}

export interface TraceListData {
  total: number
  items: TraceSummaryItem[]
}

export interface TraceSpanRecord {
  id: string
  tenant_id: string
  trace_id: string
  span_id: string
  parent_span_id: string | null
  source_module: ObsSourceModule | string
  operation_name: string
  status: ObsSpanStatus | string
  application_id: string
  model_code: string | null
  provider_code: string | null
  agent_code: string | null
  latency_ms: number
  input_tokens: number
  output_tokens: number
  cached_tokens: number
  total_tokens: number
  cost_decimal: string
  currency: string
  hallucination_score: number | null
  attributes_redacted: Record<string, unknown>
  error_message_redacted: string | null
  started_at: string
  ended_at: string
  created_at: string
}

export interface TraceDetailData {
  trace_id: string
  tenant_id: string
  span_count: number
  modules: string[]
  total_latency_ms: number
  total_tokens: number
  cost_by_currency: Record<string, string>
  cross_module_eaop_ai_refs: Record<string, number>
  spans: TraceSpanRecord[]
}

export interface AlertRuleRecord {
  id: string
  tenant_id: string
  rule_code: string
  name: string
  description: string
  metric_type: AlertMetricType
  source_module: ObsSourceModule | null
  threshold_value: string
  currency: string | null
  window_minutes: number
  severity: AlertSeverity
  cooldown_seconds: number
  webhook_url: string | null
  enabled: boolean
  created_at: string
  updated_at: string
}

export interface AlertRuleListData {
  total: number
  items: AlertRuleRecord[]
}

export interface AlertRuleCreatePayload {
  rule_code: string
  name: string
  description?: string
  metric_type: AlertMetricType
  source_module?: ObsSourceModule | null
  threshold_value: string
  currency?: string | null
  window_minutes?: number
  severity?: AlertSeverity
  cooldown_seconds?: number
  webhook_url?: string | null
  enabled?: boolean
}

export interface AlertRuleUpdatePayload {
  name?: string
  description?: string
  threshold_value?: string
  window_minutes?: number
  severity?: AlertSeverity
  cooldown_seconds?: number
  webhook_url?: string | null
  enabled?: boolean
}

export interface AlertEventRecord {
  id: string
  tenant_id: string
  rule_id: string | null
  rule_code: string
  trace_id: string
  severity: AlertSeverity
  metric_type: AlertMetricType
  source_module: ObsSourceModule | null
  observed_value: string
  threshold_value: string
  currency: string | null
  status: string
  summary_redacted: string
  details_redacted: Record<string, unknown>
  created_at: string
}

export interface AlertEventListData {
  total: number
  items: AlertEventRecord[]
}

export interface AlertEvaluateResult {
  evaluated_rules: number
  triggered_count: number
  suppressed_by_cooldown: number
  triggered_events: AlertEventRecord[]
}

export interface GoldenCaseInput {
  input: string
  expected_output: string
  reference_context?: string
  expected_keywords?: string[]
}

export interface EvalDatasetRecord {
  id: string
  tenant_id: string
  dataset_code: string
  name: string
  description: string
  domain: string
  version: string
  case_count: number
  created_at: string
  updated_at: string
}

export interface EvalDatasetListData {
  total: number
  items: EvalDatasetRecord[]
}

export interface EvalDatasetCreatePayload {
  dataset_code: string
  name: string
  description?: string
  domain?: string
  version?: string
  cases: GoldenCaseInput[]
}

export interface EvalCaseObservation {
  case_index: number
  actual_output: string
  latency_ms?: number
  tokens?: number
  cost_decimal?: string
}

export interface EvalRunCreatePayload {
  dataset_id: string
  target_module?: ObsSourceModule
  model_code: string
  agent_code?: string | null
  currency?: string
  pass_threshold?: number
  observations?: EvalCaseObservation[]
}

export interface EvalCaseResultRecord {
  id: string
  case_index: number
  passed: boolean
  similarity_score: number
  hallucination_score: number
  latency_ms: number
  tokens: number
  cost_decimal: string
  currency: string
  input_preview_redacted: string
  expected_preview_redacted: string
  actual_preview_redacted: string
  rationale_redacted: string
}

export interface EvalRunRecord {
  id: string
  tenant_id: string
  dataset_id: string
  dataset_code: string
  trace_id: string
  target_module: ObsSourceModule | string
  model_code: string
  agent_code: string | null
  status: string
  total_cases: number
  passed_cases: number
  accuracy_score: number
  faithfulness_score: number
  hallucination_rate: number
  avg_latency_ms: number
  p95_latency_ms: number
  total_tokens: number
  total_cost: string
  currency: string
  created_at: string
  completed_at: string | null
  case_results?: EvalCaseResultRecord[]
}

export interface EvalRunListData {
  total: number
  items: EvalRunRecord[]
}
