export type WFEngineMode = 'FSM' | 'DAG'

export type WFDefinitionStatus = 'DRAFT' | 'PUBLISHED'

export type WFNodeType = 'START' | 'TASK' | 'CONDITION' | 'APPROVAL' | 'END'

export type WFConditionOp = 'eq' | 'ne' | 'gt' | 'gte' | 'lt' | 'lte' | 'in'

export type WFInstanceStatus =
  | 'DRAFT'
  | 'PENDING'
  | 'RUNNING'
  | 'WAITING_APPROVAL'
  | 'SUCCEEDED'
  | 'REJECTED'
  | 'CANCELLED'
  | 'TIMEOUT'

export const WF_LIFECYCLE_STATUSES: readonly WFInstanceStatus[] = [
  'DRAFT',
  'PENDING',
  'RUNNING',
  'WAITING_APPROVAL',
  'SUCCEEDED',
  'REJECTED',
  'CANCELLED',
  'TIMEOUT',
] as const

export const WF_TERMINAL_STATUSES = new Set<string>(['SUCCEEDED', 'REJECTED', 'CANCELLED', 'TIMEOUT'])

export type ApprSourceApp = 'reconcilex' | 'iam' | 'agent_engine' | 'orchestration' | 'general'

export type ApprStageMode = 'SERIAL' | 'COUNTERSIGN'

export type ApprRequestStatus = 'PENDING' | 'APPROVED' | 'REJECTED' | 'CANCELLED' | 'TIMEOUT'

export interface WFHealthReady {
  status: string
  service?: string
  database?: string
  redis?: string
  checks?: Record<string, unknown>
}

export interface WFNodeSchema {
  node_id: string
  node_type: WFNodeType
  name: string
  timeout_seconds?: number | null
  approval_template_code?: string | null
  config?: Record<string, unknown>
}

export interface WFEdgeSchema {
  from_node: string
  to_node: string
  condition_key?: string | null
  condition_op?: WFConditionOp | null
  condition_value?: unknown
}

export interface WFDefinitionCreatePayload {
  workflow_code: string
  name: string
  description?: string
  engine_mode: WFEngineMode
  source_app?: string
  status?: WFDefinitionStatus
  nodes: WFNodeSchema[]
  edges: WFEdgeSchema[]
  default_timeout_seconds?: number
  max_concurrency?: number
}

export interface WFDefinitionRecord {
  id: string
  tenant_id: string
  workflow_code: string
  version: number
  name: string
  description: string
  engine_mode: WFEngineMode | string
  source_app: string
  status: WFDefinitionStatus | string
  nodes: WFNodeSchema[]
  edges: WFEdgeSchema[]
  default_timeout_seconds: number
  max_concurrency: number
  created_by: string
  created_at: string
  updated_at: string
}

export interface WFInstanceStartPayload {
  workflow_code: string
  workflow_version?: number | null
  business_key: string
  source_app?: string
  context?: Record<string, unknown>
  timeout_seconds?: number | null
  auto_execute?: boolean
}

export interface WFInstanceRecord {
  id: string
  tenant_id: string
  definition_id: string
  workflow_code: string
  workflow_version: number
  idempotency_key: string
  source_app: string
  business_key: string
  status: WFInstanceStatus | string
  current_node_id: string | null
  completed_nodes: string[]
  context: Record<string, unknown>
  output: Record<string, unknown> | null
  waiting_approval_id: string | null
  fencing_token: number
  trace_id: string
  started_by: string
  error_code: string | null
  error_message: string | null
  timeout_at: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  idempotent_replay?: boolean
}

export interface WFCheckpointRecord {
  id: string
  instance_id: string
  step_index: number
  node_id: string
  status_at_checkpoint: string
  fencing_token: number
  state_snapshot: Record<string, unknown>
  created_at: string
}

export interface WFStateEventRecord {
  id: string
  instance_id: string
  from_status: string | null
  to_status: string
  node_id: string | null
  event_type: string
  fencing_token: number
  actor_id: string | null
  trace_id: string
  payload_redacted: Record<string, unknown>
  created_at: string
}

export interface WFInstanceDetailRecord extends WFInstanceRecord {
  checkpoints: WFCheckpointRecord[]
  events: WFStateEventRecord[]
}

export interface WFRecoverPayload {
  worker_id?: string
  resume_context_patch?: Record<string, unknown>
}

export interface WFCancelPayload {
  reason: string
}

export interface ApprStageSchema {
  stage_order: number
  name: string
  mode: ApprStageMode
  required_approvals: number
  approver_roles: string[]
}

export interface ApprCurrencyTierSchema {
  tier_code: string
  min_amount: string
  max_amount?: string | null
  stages: ApprStageSchema[]
}

export interface ApprTemplateCreatePayload {
  template_code: string
  name: string
  description?: string
  source_app: ApprSourceApp
  require_sod?: boolean
  require_snapshot_hash?: boolean
  allow_delegation?: boolean
  timeout_seconds?: number
  callback_url?: string | null
  currency_tiers?: Record<string, ApprCurrencyTierSchema[]>
  default_stages?: ApprStageSchema[]
  enabled?: boolean
}

export interface ApprTemplateRecord {
  id: string
  tenant_id: string
  template_code: string
  name: string
  description: string
  source_app: ApprSourceApp | string
  require_sod: boolean
  require_snapshot_hash: boolean
  allow_delegation: boolean
  timeout_seconds: number
  callback_url: string | null
  currency_tiers: Record<string, ApprCurrencyTierSchema[]>
  default_stages: ApprStageSchema[]
  enabled: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface ApprTaskRecord {
  id: string
  request_id: string
  stage_order: number
  stage_name: string
  stage_mode: ApprStageMode | string
  required_approvals: number
  approved_count: number
  approver_roles: string[]
  assignee_user_id: string | null
  delegated_from_user_id: string | null
  delegation_reason: string | null
  status: string
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface ApprDecisionRecord {
  id: string
  request_id: string
  task_id: string
  stage_order: number
  action: 'APPROVE' | 'REJECT' | 'DELEGATE' | string
  requested_by: string
  reviewed_by: string
  reviewed_by_roles: string[]
  snapshot_sha256_verified: string
  comment: string
  delegate_to_user_id: string | null
  trace_id: string
  created_at: string
}

export interface ApprRequestRecord {
  id: string
  tenant_id: string
  template_id: string
  template_code: string
  source_app: string
  business_key: string
  idempotency_key: string
  workflow_instance_id: string | null
  title: string
  amount: string | null
  currency: string
  matched_tier_code: string | null
  snapshot_payload: Record<string, unknown>
  snapshot_sha256: string
  status: ApprRequestStatus | string
  current_stage_order: number
  total_stages: number
  requested_by: string
  requested_by_email: string
  callback_url: string | null
  callback_status: string
  trace_id: string
  expires_at: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  idempotent_replay?: boolean
  tasks?: ApprTaskRecord[]
  decisions?: ApprDecisionRecord[]
}

export interface ApprRequestCreatePayload {
  template_code: string
  business_key: string
  title: string
  amount?: string | null
  currency?: string
  snapshot_payload?: Record<string, unknown>
  expected_snapshot_sha256?: string | null
  workflow_instance_id?: string | null
  callback_url?: string | null
}

export interface ApprDecisionPayload {
  action: 'APPROVE' | 'REJECT'
  snapshot_sha256?: string | null
  comment?: string
}

export interface ApprDelegatePayload {
  delegate_to_user_id: string
  delegate_to_roles: string[]
  reason: string
}
