import { taskflowClient } from './client'
import type {
  TaskFlowCreateRunPayload,
  TaskFlowCreateRunResult,
  TaskFlowDeadLetter,
  TaskFlowExecutionLog,
  TaskFlowHealthReady,
  TaskFlowJob,
  TaskFlowRedriveResponse,
  TaskFlowRun,
  TaskFlowRunDetailResponse,
} from '@/types/taskflow'

export function generateTaskFlowIdempotencyKey(prefix = 'tf-run'): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export async function checkTaskFlowHealthApi(): Promise<TaskFlowHealthReady> {
  const { data } = await taskflowClient.get<TaskFlowHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

export async function listTaskFlowJobsApi(limit = 50): Promise<TaskFlowJob[]> {
  const { data } = await taskflowClient.get<{ data: TaskFlowJob[]; count: number }>('/api/v1/taskflow/jobs', {
    params: { limit },
  })
  return Array.isArray(data?.data) ? data.data : []
}

export async function getTaskFlowJobApi(jobId: string): Promise<TaskFlowJob> {
  const { data } = await taskflowClient.get<{ data: TaskFlowJob }>(
    `/api/v1/taskflow/jobs/${encodeURIComponent(jobId)}`
  )
  return data.data
}

export async function patchTaskFlowJobEnabledApi(jobId: string, enabled: boolean): Promise<TaskFlowJob> {
  const { data } = await taskflowClient.patch<{ data: TaskFlowJob }>(
    `/api/v1/taskflow/jobs/${encodeURIComponent(jobId)}`,
    { enabled }
  )
  return data.data
}

export async function listTaskFlowRunsApi(params?: {
  job_id?: string
  status?: string
  limit?: number
}): Promise<TaskFlowRun[]> {
  const cleaned: Record<string, string | number> = {}
  if (params?.job_id?.trim()) cleaned.job_id = params.job_id.trim()
  if (params?.status?.trim() && params.status !== 'ALL') cleaned.status = params.status.trim()
  if (params?.limit) cleaned.limit = params.limit
  const { data } = await taskflowClient.get<{ data: TaskFlowRun[]; count: number }>('/api/v1/taskflow/runs', {
    params: Object.keys(cleaned).length > 0 ? cleaned : undefined,
  })
  return Array.isArray(data?.data) ? data.data : []
}

export async function getTaskFlowRunDetailApi(runId: string): Promise<TaskFlowRunDetailResponse> {
  const { data } = await taskflowClient.get<{
    data: TaskFlowRun
    execution_logs: TaskFlowExecutionLog[]
  }>(`/api/v1/taskflow/runs/${encodeURIComponent(runId)}`)
  return {
    run: data.data,
    execution_logs: Array.isArray(data.execution_logs) ? data.execution_logs : [],
  }
}

export async function triggerTaskFlowRunApi(
  payload: TaskFlowCreateRunPayload,
  idempotencyKey?: string
): Promise<TaskFlowCreateRunResult> {
  const key = idempotencyKey?.trim() || generateTaskFlowIdempotencyKey('tf-run')
  const { data } = await taskflowClient.post<{
    data: TaskFlowRun
    idempotency_replayed?: boolean
  }>(
    '/api/v1/taskflow/runs',
    {
      job_id: payload.job_id,
      trigger_type: payload.trigger_type || 'MANUAL',
      payload: payload.payload ?? {},
    },
    {
      headers: {
        'Idempotency-Key': key,
      },
    }
  )
  return {
    run: data.data,
    idempotency_replayed: Boolean(data.idempotency_replayed),
  }
}

export async function cancelTaskFlowRunApi(runId: string): Promise<TaskFlowRun> {
  const { data } = await taskflowClient.post<{ data: TaskFlowRun }>(
    `/api/v1/taskflow/runs/${encodeURIComponent(runId)}/cancel`
  )
  return data.data
}

export async function listTaskFlowDLQApi(params?: {
  status?: string
  limit?: number
}): Promise<TaskFlowDeadLetter[]> {
  const cleaned: Record<string, string | number> = {}
  if (params?.status?.trim() && params.status !== 'ALL') cleaned.status = params.status.trim()
  if (params?.limit) cleaned.limit = params.limit
  const { data } = await taskflowClient.get<{ data: TaskFlowDeadLetter[]; count: number }>('/api/v1/taskflow/dlq', {
    params: Object.keys(cleaned).length > 0 ? cleaned : undefined,
  })
  return Array.isArray(data?.data) ? data.data : []
}

export async function redriveTaskFlowDLQApi(dlqId: string, reason?: string): Promise<TaskFlowRedriveResponse> {
  const { data } = await taskflowClient.post<TaskFlowRedriveResponse>(
    `/api/v1/taskflow/dlq/${encodeURIComponent(dlqId)}/redrive`,
    {
      reason: reason?.trim() || 'EAOP Console operator redrive',
    }
  )
  return data
}
