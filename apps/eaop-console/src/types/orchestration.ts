import type { OrchestrationEdgeSpec, OrchestrationNodeSpec } from './console'

export type OrchPattern = 'DAG_PIPELINE' | 'SUPERVISOR' | 'PLANNER_EXECUTOR'

export interface OrchHealthReady {
  status: 'ready' | 'degraded'
  service: string
  database: string
  redis: string
  model_gateway?: string
  agent_engine?: string
}

export interface OrchWorkflowRecord {
  id: string
  tenant_id: string
  application_id: string
  workflow_code: string
  workflow_name: string
  description: string
  pattern: OrchPattern
  version: number
  graph_spec: Record<string, unknown>
  model_policy: Record<string, unknown>
  policy_permissions: string[]
  budget_limit_decimal: string | null
  budget_currency: string
  max_handoffs: number
  max_replans: number
  max_wall_seconds: number
  require_plan_approval: boolean
  status: 'DRAFT' | 'ACTIVE' | 'DISABLED'
  created_by: string
  created_at: string
  updated_at: string
}

export interface OrchRunRecord {
  id: string
  tenant_id: string
  workflow_id: string
  workflow_code: string
  workflow_version: number
  pattern: OrchPattern
  user_id: string
  application_id: string
  trace_id: string
  idempotency_key: string | null
  status: 'DRAFT' | 'READY' | 'QUEUED' | 'RUNNING' | 'WAITING' | 'SUCCEEDED' | 'FAILED' | 'CANCELLED' | 'TIMEOUT'
  waiting_reason: 'PLAN_APPROVAL' | 'SUBTASK_HITL' | null
  waiting_approval_id: string | null
  goal: string
  input_payload: Record<string, unknown>
  plan_steps: Array<Record<string, unknown>>
  completed_node_ids: string[]
  node_outputs: Record<string, unknown>
  final_output: Record<string, unknown> | null
  error_code: string | null
  error_message: string | null
  current_node_id: string | null
  current_checkpoint_id: string | null
  handoff_count: number
  max_handoffs: number
  replan_count: number
  max_replans: number
  worker_id: string | null
  fencing_token: number
  lease_expires_at: string | null
  budget_limit_decimal: string | null
  budget_currency: string
  planner_cost_decimal: string
  subtask_cost_decimal: string
  total_cost_decimal: string
  cost_by_currency: Record<string, string>
  total_tokens: number
  is_readonly_session: boolean
  plan_approval_status: 'NONE' | 'PENDING' | 'APPROVED' | 'REJECTED'
  plan_requested_by: string | null
  plan_reviewed_by: string | null
  plan_review_comment: string | null
  plan_reviewed_at: string | null
  started_at: string | null
  completed_at: string | null
  created_at: string
  updated_at: string
}

export interface OrchRunsPage {
  items: OrchRunRecord[]
  total: number
  page: number
  page_size: number
}

export interface OrchSubtaskRecord {
  id: string
  orch_run_id: string
  node_id: string
  node_label: string
  target_agent_id: string | null
  target_agent_code: string
  target_agent_version: number
  m4_run_id: string | null
  idempotency_key: string
  attempt: number
  status: string
  effective_permissions: string[]
  input_summary: Record<string, unknown>
  output_summary: Record<string, unknown> | null
  m4_approval_id: string | null
  cost_decimal: string
  currency: string
  tokens: number
  latency_ms: number
  error_code: string | null
  error_message: string | null
  started_at: string | null
  completed_at: string | null
  created_at: string
}

export interface OrchA2AMessageRecord {
  message_id: string
  orch_run_id: string
  trace_id: string
  tenant_id: string
  from_node_id: string
  to_node_id: string
  to_agent_run_id: string | null
  message_type: 'TASK_DISPATCH' | 'ARTIFACT_HANDOFF' | 'REVIEW_FEEDBACK' | 'ESCALATION'
  payload_schema_version: string
  payload: Record<string, unknown>
  artifact_refs: string[]
  created_at: string
}

export interface OrchCheckpointRecord {
  id: string
  orch_run_id: string
  thread_id: string
  checkpoint_id: string
  parent_checkpoint_id: string | null
  node_name: string
  step_number: number
  state_summary: Record<string, unknown>
  created_at: string
}

export interface OrchRunEventRecord {
  id: string
  orch_run_id: string
  workflow_id: string
  user_id: string
  trace_id: string
  event_type: string
  node_id: string
  step_number: number
  checkpoint_id: string | null
  status: string
  latency_ms: number
  tokens: number
  payload: Record<string, unknown>
  error_message: string | null
  created_at: string
}

export interface MultiAgentGraphNodeSpec extends OrchestrationNodeSpec {
  m4_run_id?: string | null
  agent_code?: string
}

export interface MultiAgentGraphSnapshot {
  run_id: string
  workflow_code: string
  orchestration_mode: OrchPattern
  is_schema_preview: boolean
  status: 'QUEUED' | 'RUNNING' | 'WAITING_APPROVAL' | 'COMPLETED' | 'FAILED' | 'CANCELLED'
  waiting_reason: string | null
  plan_approval_status: string
  cost_by_currency: Record<string, string>
  total_tokens: number
  fencing_token: number
  nodes: MultiAgentGraphNodeSpec[]
  edges: OrchestrationEdgeSpec[]
}
