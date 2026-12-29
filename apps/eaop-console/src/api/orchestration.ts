import { orchClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  MultiAgentGraphSnapshot,
  OrchA2AMessageRecord,
  OrchCheckpointRecord,
  OrchHealthReady,
  OrchPattern,
  OrchRunEventRecord,
  OrchRunRecord,
  OrchRunsPage,
  OrchSubtaskRecord,
  OrchWorkflowRecord,
} from '@/types/orchestration'

export async function checkOrchestrationHealthApi(): Promise<OrchHealthReady> {
  const { data } = await orchClient.get<OrchHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

export async function listOrchWorkflowsApi(status?: string): Promise<OrchWorkflowRecord[]> {
  const { data } = await orchClient.get<ApiResponse<OrchWorkflowRecord[]>>('/api/v1/ai/orchestrations/workflows', {
    params: status ? { status } : undefined,
  })
  return data.data
}

export async function createOrchWorkflowApi(payload: {
  workflow_code: string
  workflow_name: string
  description?: string
  pattern: OrchPattern
  graph_spec: Record<string, unknown>
  policy_permissions?: string[]
  budget_limit_decimal?: string | null
  budget_currency?: string
  max_handoffs?: number
  max_replans?: number
  require_plan_approval?: boolean
  status?: 'DRAFT' | 'ACTIVE' | 'DISABLED'
}): Promise<OrchWorkflowRecord> {
  const { data } = await orchClient.post<ApiResponse<OrchWorkflowRecord>>('/api/v1/ai/orchestrations/workflows', payload)
  return data.data
}

export async function listOrchRunsApi(params?: {
  workflow_id?: string
  status?: string
  page?: number
  page_size?: number
}): Promise<OrchRunsPage> {
  const { data } = await orchClient.get<ApiResponse<OrchRunsPage>>('/api/v1/ai/orchestrations/runs', { params })
  return data.data
}

export async function createOrchRunApi(payload: {
  workflow_id: string
  goal: string
  input_payload?: Record<string, unknown>
  idempotency_key?: string
  budget_limit_decimal?: string | null
  budget_currency?: string
  require_plan_approval?: boolean
  auto_start?: boolean
}): Promise<OrchRunRecord> {
  const { data } = await orchClient.post<ApiResponse<OrchRunRecord>>('/api/v1/ai/orchestrations/runs', payload)
  return data.data
}

export async function getOrchRunGraphApi(runId: string): Promise<MultiAgentGraphSnapshot> {
  const { data } = await orchClient.get<ApiResponse<MultiAgentGraphSnapshot>>(
    `/api/v1/ai/orchestrations/runs/${runId}/graph`
  )
  return data.data
}

export async function getOrchRunSubtasksApi(runId: string): Promise<OrchSubtaskRecord[]> {
  const { data } = await orchClient.get<ApiResponse<OrchSubtaskRecord[]>>(
    `/api/v1/ai/orchestrations/runs/${runId}/subtasks`
  )
  return data.data
}

export async function getOrchRunMessagesApi(runId: string): Promise<OrchA2AMessageRecord[]> {
  const { data } = await orchClient.get<ApiResponse<OrchA2AMessageRecord[]>>(
    `/api/v1/ai/orchestrations/runs/${runId}/messages`
  )
  return data.data
}

export async function getOrchRunCheckpointsApi(runId: string): Promise<OrchCheckpointRecord[]> {
  const { data } = await orchClient.get<ApiResponse<OrchCheckpointRecord[]>>(
    `/api/v1/ai/orchestrations/runs/${runId}/checkpoints`
  )
  return data.data
}

export async function getOrchRunEventsApi(runId: string): Promise<OrchRunEventRecord[]> {
  const { data } = await orchClient.get<ApiResponse<OrchRunEventRecord[]>>(
    `/api/v1/ai/orchestrations/runs/${runId}/events`
  )
  return data.data
}

export async function reviewOrchPlanApprovalApi(
  runId: string,
  payload: { decision: 'APPROVED' | 'REJECTED'; comment: string; auto_resume: boolean }
): Promise<OrchRunRecord> {
  const { data } = await orchClient.post<ApiResponse<OrchRunRecord>>(
    `/api/v1/ai/orchestrations/runs/${runId}/plan-approval`,
    payload
  )
  return data.data
}

export async function resumeOrchRunApi(runId: string): Promise<OrchRunRecord> {
  const { data } = await orchClient.post<ApiResponse<OrchRunRecord>>(`/api/v1/ai/orchestrations/runs/${runId}/resume`, {})
  return data.data
}

export async function cancelOrchRunApi(runId: string): Promise<OrchRunRecord> {
  const { data } = await orchClient.post<ApiResponse<OrchRunRecord>>(`/api/v1/ai/orchestrations/runs/${runId}/cancel`)
  return data.data
}

export async function recoverStaleOrchRunsApi(): Promise<{ recovered_count: number; runs: OrchRunRecord[] }> {
  const { data } = await orchClient.post<ApiResponse<{ recovered_count: number; runs: OrchRunRecord[] }>>(
    '/api/v1/ai/orchestrations/runs/recover-stale'
  )
  return data.data
}
