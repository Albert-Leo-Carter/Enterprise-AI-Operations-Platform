export type GatewayModelType = 'CHAT' | 'EMBEDDING' | 'RERANK'

export type GatewayProviderType =
  | 'openai'
  | 'openai_compatible'
  | 'qwen'
  | 'deepseek'
  | 'gemini'
  | 'claude'
  | 'vllm'
  | 'ollama'
  | 'mock'

export type GatewayRoutingStrategy =
  | 'EXPLICIT'
  | 'TASK_TYPE'
  | 'CAPABILITY'
  | 'TENANT_POLICY'
  | 'LOWEST_COST'
  | 'LOWEST_LATENCY'
  | 'AVAILABILITY'
  | 'PRIORITY_FALLBACK'

export interface GatewayHealthReady {
  status: string
  service: string
  database: string
  redis: string
}

export interface GatewayProvider {
  id: string
  code: string
  name: string
  provider_type: GatewayProviderType
  base_url: string
  protocol: string
  status: 'ACTIVE' | 'DISABLED'
  health_status: 'HEALTHY' | 'DEGRADED' | 'UNHEALTHY' | 'UNKNOWN'
  last_health_check_at: string | null
  last_health_message: string | null
  active_key_masked: string | null
  active_key_version: number | null
  created_at: string
  updated_at: string
}

export interface GatewayProviderCreatePayload {
  code: string
  name: string
  provider_type: GatewayProviderType
  base_url: string
  protocol?: string
  api_key?: string
  key_name?: string
}

export interface GatewayProviderHealthProbe {
  provider_id: string
  provider_code: string
  healthy: boolean
  status: string
  latency_ms: number
  message: string
}

export interface ModelCapabilities {
  chat: boolean
  streaming: boolean
  embedding: boolean
  reranking: boolean
  vision: boolean
  tool_calling: boolean
  structured_output: boolean
}

export interface ModelPricingSnapshot {
  currency: string
  input_price_per_1m: string
  output_price_per_1m: string
  cached_input_price_per_1m: string
  version: number
}

export interface ModelTimeoutConfig {
  connect_seconds: number
  read_seconds: number
}

export interface GatewayModel {
  id: string
  model_id: string
  provider_id: string
  provider_code: string
  model_name: string
  display_name: string
  model_type: GatewayModelType
  endpoint: string
  protocol: string
  capabilities: ModelCapabilities
  context_window: number
  max_output_tokens: number
  pricing_config: ModelPricingSnapshot
  timeout_config: ModelTimeoutConfig
  rpm_limit: number
  tpm_limit: number
  max_concurrency: number
  status: 'ACTIVE' | 'DISABLED' | 'MAINTENANCE'
  health_status: 'HEALTHY' | 'DEGRADED' | 'UNHEALTHY' | 'UNKNOWN'
  avg_latency_ms: number
  created_at: string
  updated_at: string
}

export interface GatewayModelCreatePayload {
  provider_id: string
  model_name: string
  display_name: string
  model_type: GatewayModelType
  endpoint?: string
  capabilities: ModelCapabilities
  context_window: number
  max_output_tokens: number
  currency: string
  input_price_per_1m: string
  output_price_per_1m: string
  cached_input_price_per_1m: string
  timeout_config: ModelTimeoutConfig
  rpm_limit: number
  tpm_limit: number
  max_concurrency: number
}

export interface ModelPricingVersion {
  id: string
  model_id: string
  version: number
  currency: string
  input_price_per_1m: string
  output_price_per_1m: string
  cached_input_price_per_1m: string
  effective_from: string
  created_at?: string
}

export interface GatewayRoutingPolicy {
  id: string
  policy_code: string
  name: string
  strategy: GatewayRoutingStrategy
  task_type: string | null
  required_capabilities: string[]
  primary_model_id: string | null
  fallback_model_ids: string[]
  max_retries: number
  timeout_seconds: number
  is_active: boolean
  updated_at?: string
}

export interface GatewayRoutingPolicyPayload {
  policy_code: string
  name: string
  strategy: GatewayRoutingStrategy
  task_type: string | null
  required_capabilities: string[]
  primary_model_id: string | null
  fallback_model_ids: string[]
  max_retries: number
  timeout_seconds: number
  is_active: boolean
}

export interface GatewayApiKey {
  id: string
  provider_id: string
  provider_code: string
  key_name: string
  key_version: number
  encryption_key_id: string
  key_masked: string
  status: 'ACTIVE' | 'ROTATED' | 'REVOKED'
  last_used_at: string | null
  rotated_at: string | null
  created_at: string
}

export interface GatewayKeyAccessAudit {
  id: string
  provider_id: string
  api_key_id: string
  actor_user_id: string
  action: string
  request_id: string | null
  detail: string | null
  created_at: string
}

export interface GatewayQuota {
  id: string
  scope_type: 'TENANT' | 'USER' | 'MODEL'
  scope_id: string
  rpm_limit: number
  tpm_limit: number
  max_concurrency: number
  max_request_bytes: number
  daily_budget_amount: string | null
  monthly_budget_amount: string | null
  budget_currency: string
  is_active: boolean
  updated_at?: string
}

export interface GatewayQuotaPayload {
  scope_type: 'TENANT' | 'USER' | 'MODEL'
  scope_id?: string | null
  rpm_limit: number
  tpm_limit: number
  max_concurrency: number
  max_request_bytes: number
  daily_budget_amount: string | null
  monthly_budget_amount: string | null
  budget_currency: string
  is_active: boolean
}

export interface GatewayAnalyticsSummary {
  total_calls: number
  failed_calls: number
  fallback_calls: number
  failure_rate_pct: number
  avg_latency_ms: number
  input_tokens: number
  output_tokens: number
  cached_tokens: number
  total_tokens: number
  costs_by_currency: Record<string, string>
}

export interface GatewayModelDimensionRow {
  model_name: string
  currency: string
  calls: number
  failed: number
  input_tokens: number
  output_tokens: number
  total_tokens: number
  total_cost: string
  avg_latency_ms: number
}

export interface GatewayUserDimensionRow {
  user_id: string
  currency: string
  calls: number
  total_tokens: number
  total_cost: string
}

export interface GatewayAppDimensionRow {
  application_id: string
  currency: string
  calls: number
  total_tokens: number
  total_cost: string
}

export interface GatewayDailyTokenPoint {
  date: string
  calls: number
  input_tokens: number
  output_tokens: number
  failed: number
}

export interface GatewayCurrencyPeriodCost {
  date?: string
  month?: string
  currency: string
  total_cost: string
}

export interface GatewayUsageCostAnalytics {
  window_days: number
  summary: GatewayAnalyticsSummary
  by_model: GatewayModelDimensionRow[]
  by_user: GatewayUserDimensionRow[]
  by_application: GatewayAppDimensionRow[]
  daily_token_trend: GatewayDailyTokenPoint[]
  daily_costs_by_currency: GatewayCurrencyPeriodCost[]
  monthly_costs_by_currency: GatewayCurrencyPeriodCost[]
}

export interface CircuitBreakerSnapshot {
  state: 'CLOSED' | 'OPEN'
  consecutive_failures: number
  retry_after_seconds: number
  ema_latency_ms: number
}

export interface GatewayHealthMonitorSnapshot {
  providers: Array<{
    id: string
    code: string
    name: string
    provider_type: string
    status: string
    health_status: string
    last_health_check_at: string | null
    last_health_message: string | null
  }>
  models: Array<{
    id: string
    provider_id: string
    model_name: string
    display_name: string
    model_type: string
    status: string
    health_status: string
    avg_latency_ms: number
    circuit_breaker: CircuitBreakerSnapshot
  }>
}

export interface GatewayCallLogItem {
  id: string
  tenant_id: string
  user_id: string
  application_id: string
  model_id: string | null
  provider_id: string | null
  model_name: string
  request_id: string
  trace_id: string
  routing_strategy: string
  is_streaming: boolean
  fallback_used: boolean
  input_tokens: number
  output_tokens: number
  cached_tokens: number
  total_tokens: number
  input_cost: string
  output_cost: string
  total_cost: string
  currency: string
  pricing_version: number
  request_duration: number
  status: string
  error_category: string | null
  error_message: string | null
  created_at: string
}

export interface GatewayCallLogsPage {
  items: GatewayCallLogItem[]
  total: number
  page: number
  page_size: number
}

export interface GatewayChatInvokePayload {
  model?: string
  routing_strategy: GatewayRoutingStrategy
  policy_code?: string
  messages: Array<{ role: 'system' | 'user' | 'assistant'; content: string }>
  stream: boolean
  temperature: number
  max_tokens?: number
}

export interface GatewayChatInvokeResult {
  request_id: string
  trace_id: string
  model_id: string
  provider_id: string
  model_name: string
  provider_type: string
  routing_strategy: string
  fallback_used: boolean
  content: string
  finish_reason: string
  usage: {
    input_tokens: number
    output_tokens: number
    cached_tokens: number
    total_tokens: number
  }
  cost: {
    input_cost: string
    output_cost: string
    total_cost: string
    currency: string
    pricing_version: number
  }
  request_duration_ms: number
}

export interface GatewayStreamEventItem {
  event: 'message_start' | 'content_delta' | 'usage' | 'message_complete' | 'error'
  data: Record<string, unknown>
}
