import type { OrchestrationGraphContract } from './console'

export type AgentStatus = 'DRAFT' | 'ACTIVE' | 'DISABLED'
export type AgentRunLifecycleStatus =
  | 'DRAFT'
  | 'READY'
  | 'QUEUED'
  | 'RUNNING'
  | 'WAITING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED'
  | 'TIMEOUT'

export interface AgentHealthReady {
  status: string
  service: string
  database: string
  redis: string
  model_gateway: string
}

export interface AgentModelPolicy {
  routing_strategy: string
  model_name: string | null
  policy_code: string | null
  temperature: number
  max_tokens: number
}

export interface AgentRuntimeConfig {
  max_steps: number
  timeout_seconds: number
  max_context_messages: number
  max_token_budget: number
  memory_enabled: boolean
  require_approval_for_high_risk: boolean
}

export interface AgentRecord {
  id: string
  agent_id: string
  tenant_id: string
  application_id: string
  agent_code: string
  agent_name: string
  description: string
  agent_type: 'SINGLE_REACT' | 'WORKFLOW_AGENT'
  version: number
  model_policy: AgentModelPolicy
  tool_permissions: string[]
  system_prompt: string
  system_prompt_version: string
  configuration: AgentRuntimeConfig
  status: AgentStatus
  created_by: string
  created_at: string
  updated_at: string
}

export interface AgentVersionRecord {
  id: string
  agent_id: string
  version: number
  system_prompt_version: string
  model_policy: AgentModelPolicy
  tool_permissions: string[]
  configuration: AgentRuntimeConfig
  change_summary: string
  created_by: string
  created_at: string
}

export interface AgentToolRecord {
  id: string
  tool_id: string
  tool_name: string
  tool_type: 'FUNCTION_CALLING' | 'INTERNAL_REST' | 'MCP'
  description: string
  input_schema: Record<string, unknown>
  output_schema: Record<string, unknown>
  version: string
  permissions: string[]
  risk_level: 'LOW' | 'MEDIUM' | 'HIGH'
  requires_approval: boolean
  timeout_seconds: number
  retry_policy: Record<string, unknown>
  execution_config: Record<string, unknown>
  enabled: boolean
  created_at: string
  updated_at: string
}

export interface AgentRunRecord {
  id: string
  run_id: string
  tenant_id: string
  agent_id: string
  agent_code: string
  agent_version: number
  user_id: string
  application_id: string
  session_id: string | null
  trace_id: string
  idempotency_key: string | null
  idempotent_reused: boolean
  status: AgentRunLifecycleStatus
  input_payload: Record<string, unknown>
  output_payload: {
    answer?: string
    tool_results?: Array<Record<string, unknown>>
    waiting_approval_id?: string | null
  } | null
  error_code: string | null
  error_message: string | null
  current_node: string | null
  current_checkpoint_id: string | null
  step_count: number
  retry_count: number
  max_steps: number
  timeout_seconds: number
  worker_id: string | null
  fencing_token: number
  total_input_tokens: number
  total_output_tokens: number
  total_tokens: number
  total_cost: string
  currency: string
  started_at: string | null
  completed_at: string | null
  created_at: string
  updated_at: string
}

export interface AgentRunsPage {
  items: AgentRunRecord[]
  total: number
  page: number
  page_size: number
}

export interface AgentRunEventRecord {
  id: string
  run_id: string
  trace_id: string
  event_type: string
  node_name: string
  step_number: number
  checkpoint_id: string | null
  status: string
  latency_ms: number
  tokens: number
  payload: Record<string, unknown>
  error_message: string | null
  created_at: string
}

export interface AgentCheckpointRecord {
  id: string
  run_id: string
  checkpoint_id: string
  parent_checkpoint_id: string | null
  node_name: string
  step_number: number
  checkpoint_type: string
  state_summary: Record<string, unknown>
  pending_writes_count: number
  created_at: string
}

export interface AgentToolCallRecord {
  id: string
  run_id: string
  tool_id: string | null
  tool_name: string
  tool_type: string
  user_id: string
  trace_id: string
  step_number: number
  input_args: Record<string, unknown>
  output_summary: Record<string, unknown>
  status: string
  approval_id: string | null
  duration_ms: number
  error_message: string | null
  created_at: string
}

export interface AgentApprovalRecord {
  id: string
  run_id: string
  agent_id: string
  checkpoint_id: string | null
  node_name: string
  tool_name: string
  risk_level: string
  proposed_action: Record<string, unknown>
  reason: string
  status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'EXPIRED' | 'CANCELLED'
  requested_by: string
  reviewed_by: string | null
  review_comment: string | null
  reviewed_at: string | null
  created_at: string
}

export interface AgentObservabilitySummary {
  total_agents: number
  active_agents: number
  total_runs: number
  running_runs: number
  waiting_runs: number
  succeeded_runs: number
  failed_runs: number
  success_rate_pct: number
  pending_approvals: number
  total_tokens: number
  costs_by_currency: Record<string, string>
  failure_breakdown: Array<{ error_code: string; count: number }>
}

export type SingleAgentGraphSnapshot = OrchestrationGraphContract
