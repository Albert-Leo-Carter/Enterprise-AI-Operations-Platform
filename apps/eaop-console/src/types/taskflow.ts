export type TaskFlowScheduleType = 'CRON' | 'ONCE' | 'DAG'
export type TaskFlowExecutorType = 'HTTP_WEBHOOK' | 'NOOP' | 'DAG_ORCHESTRATOR'
export type TaskFlowTriggerType = 'MANUAL' | 'CRON' | 'ONCE' | 'DAG' | 'DLQ_REDRIVE'
export type TaskFlowRunStatus =
  | 'PENDING'
  | 'RUNNING'
  | 'SUCCEEDED'
  | 'RETRY_WAIT'
  | 'FAILED'
  | 'DEAD_LETTERED'
  | 'CANCELLED'
export type TaskFlowDLQStatus = 'PENDING_REDRIVE' | 'REDRIVEN' | 'DISCARDED'

export interface TaskFlowHealthReady {
  status: string
  service: string
  checks?: Record<string, string>
}

export interface TaskFlowJob {
  id: string
  tenant_id: string
  name: string
  description: string
  schedule_type: TaskFlowScheduleType
  cron_expr?: string
  dag_spec?: Record<string, unknown>
  executor_type: TaskFlowExecutorType
  target_url?: string
  http_method: string
  max_retries: number
  retry_backoff_seconds: number
  timeout_seconds: number
  max_concurrency: number
  enabled: boolean
  next_run_at?: string | null
  created_by: string
  created_at: string
  updated_at: string
}

export interface TaskFlowRun {
  id: string
  tenant_id: string
  job_id: string
  trigger_type: TaskFlowTriggerType
  status: TaskFlowRunStatus
  idempotency_key?: string | null
  request_hash?: string
  payload?: Record<string, unknown>
  attempt: number
  max_retries: number
  fencing_token: number
  lease_owner?: string
  scheduled_for: string
  started_at?: string | null
  finished_at?: string | null
  next_retry_at?: string | null
  last_error?: string
  result_summary?: Record<string, unknown>
  redriven_from_dlq_id?: string | null
  trace_id?: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface TaskFlowExecutionLog {
  id: string
  tenant_id: string
  job_id: string
  run_id: string
  attempt: number
  fencing_token: number
  event_type: string
  message: string
  metadata?: Record<string, unknown>
  trace_id?: string
  created_at: string
}

export interface TaskFlowDeadLetter {
  id: string
  tenant_id: string
  job_id: string
  run_id: string
  payload?: Record<string, unknown>
  error_message: string
  attempts: number
  status: TaskFlowDLQStatus
  redriven_run_id?: string | null
  redriven_by?: string | null
  redriven_at?: string | null
  created_at: string
  updated_at: string
}

export interface TaskFlowCreateRunPayload {
  job_id: string
  trigger_type?: TaskFlowTriggerType
  payload?: Record<string, unknown>
}

export interface TaskFlowCreateRunResult {
  run: TaskFlowRun
  idempotency_replayed: boolean
}

export interface TaskFlowRunDetailResponse {
  run: TaskFlowRun
  execution_logs: TaskFlowExecutionLog[]
}

export interface TaskFlowRedriveResponse {
  dead_letter: TaskFlowDeadLetter
  run: TaskFlowRun
}
