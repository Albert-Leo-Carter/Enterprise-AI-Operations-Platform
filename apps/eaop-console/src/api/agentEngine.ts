import { agentEngineClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  AgentApprovalRecord,
  AgentCheckpointRecord,
  AgentHealthReady,
  AgentObservabilitySummary,
  AgentRecord,
  AgentRunEventRecord,
  AgentRunRecord,
  AgentRunsPage,
  AgentToolCallRecord,
  AgentToolRecord,
  AgentVersionRecord,
  SingleAgentGraphSnapshot,
} from '@/types/agentEngine'

export async function checkAgentEngineHealthApi(): Promise<AgentHealthReady> {
  const { data } = await agentEngineClient.get<AgentHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

export async function listAgentsApi(status?: string): Promise<AgentRecord[]> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentRecord[]>>('/api/v1/ai/agents', {
    params: status ? { status } : undefined,
  })
  return data.data
}

export async function createAgentApi(payload: {
  agent_code: string
  agent_name: string
  description: string
  agent_type: 'SINGLE_REACT' | 'WORKFLOW_AGENT'
  system_prompt: string
  system_prompt_version: string
  model_policy: {
    routing_strategy: string
    model_name: string | null
    policy_code: string | null
    temperature: number
    max_tokens: number
  }
  tool_permissions: string[]
  configuration: {
    max_steps: number
    timeout_seconds: number
    max_context_messages: number
    max_token_budget: number
    memory_enabled: boolean
    require_approval_for_high_risk: boolean
  }
  status: 'DRAFT' | 'ACTIVE' | 'DISABLED'
}): Promise<AgentRecord> {
  const { data } = await agentEngineClient.post<ApiResponse<AgentRecord>>('/api/v1/ai/agents', payload)
  return data.data
}

export async function updateAgentApi(
  agentId: string,
  payload: {
    agent_name?: string
    description?: string
    system_prompt?: string
    system_prompt_version?: string
    status?: 'DRAFT' | 'ACTIVE' | 'DISABLED'
    tool_permissions?: string[]
    change_summary?: string
  }
): Promise<AgentRecord> {
  const { data } = await agentEngineClient.patch<ApiResponse<AgentRecord>>(`/api/v1/ai/agents/${agentId}`, payload)
  return data.data
}

export async function listAgentVersionsApi(agentId: string): Promise<AgentVersionRecord[]> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentVersionRecord[]>>(
    `/api/v1/ai/agents/${agentId}/versions`
  )
  return data.data
}

export async function listAgentToolsApi(): Promise<AgentToolRecord[]> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentToolRecord[]>>('/api/v1/ai/tools')
  return data.data
}

export async function upsertAgentToolApi(payload: {
  tool_name: string
  tool_type: 'FUNCTION_CALLING' | 'INTERNAL_REST' | 'MCP'
  description: string
  input_schema: Record<string, unknown>
  permissions: string[]
  risk_level: 'LOW' | 'MEDIUM' | 'HIGH'
  requires_approval: boolean
  timeout_seconds: number
  execution_config: Record<string, unknown>
  enabled: boolean
}): Promise<AgentToolRecord> {
  const { data } = await agentEngineClient.post<ApiResponse<AgentToolRecord>>('/api/v1/ai/tools', payload)
  return data.data
}

export async function listAgentRunsApi(params?: {
  agent_id?: string
  status?: string
  run_id?: string
  page?: number
  page_size?: number
}): Promise<AgentRunsPage> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentRunsPage>>('/api/v1/ai/runs', { params })
  return data.data
}

export async function createAgentRunApi(payload: {
  agent_id: string
  prompt: string
  session_id?: string
  idempotency_key?: string
  auto_start?: boolean
}): Promise<AgentRunRecord> {
  const { data } = await agentEngineClient.post<ApiResponse<AgentRunRecord>>('/api/v1/ai/runs', payload)
  return data.data
}

export async function resumeAgentRunApi(runId: string, checkpointId?: string): Promise<AgentRunRecord> {
  const { data } = await agentEngineClient.post<ApiResponse<AgentRunRecord>>(`/api/v1/ai/runs/${runId}/resume`, {
    checkpoint_id: checkpointId || null,
  })
  return data.data
}

export async function cancelAgentRunApi(runId: string): Promise<AgentRunRecord> {
  const { data } = await agentEngineClient.post<ApiResponse<AgentRunRecord>>(`/api/v1/ai/runs/${runId}/cancel`)
  return data.data
}

export async function recoverStaleRunsApi(): Promise<{ recovered_count: number; runs: AgentRunRecord[] }> {
  const { data } = await agentEngineClient.post<ApiResponse<{ recovered_count: number; runs: AgentRunRecord[] }>>(
    '/api/v1/ai/runs/recover-stale'
  )
  return data.data
}

export async function getRunEventsApi(runId: string): Promise<AgentRunEventRecord[]> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentRunEventRecord[]>>(`/api/v1/ai/runs/${runId}/events`)
  return data.data
}

export async function getRunCheckpointsApi(runId: string): Promise<AgentCheckpointRecord[]> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentCheckpointRecord[]>>(
    `/api/v1/ai/runs/${runId}/checkpoints`
  )
  return data.data
}

export async function getRunToolCallsApi(runId: string): Promise<AgentToolCallRecord[]> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentToolCallRecord[]>>(
    `/api/v1/ai/runs/${runId}/tool-calls`
  )
  return data.data
}

export async function getRunGraphApi(runId: string): Promise<SingleAgentGraphSnapshot> {
  const { data } = await agentEngineClient.get<ApiResponse<SingleAgentGraphSnapshot>>(`/api/v1/ai/runs/${runId}/graph`)
  return data.data
}

export async function listApprovalsApi(status?: string): Promise<AgentApprovalRecord[]> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentApprovalRecord[]>>('/api/v1/ai/approvals', {
    params: status ? { status } : undefined,
  })
  return data.data
}

export async function reviewApprovalApi(
  approvalId: string,
  payload: { decision: 'APPROVED' | 'REJECTED'; comment: string; auto_resume: boolean }
): Promise<{ approval: AgentApprovalRecord; run: AgentRunRecord }> {
  const { data } = await agentEngineClient.post<ApiResponse<{ approval: AgentApprovalRecord; run: AgentRunRecord }>>(
    `/api/v1/ai/approvals/${approvalId}/review`,
    payload
  )
  return data.data
}

export async function getAgentObservabilitySummaryApi(): Promise<AgentObservabilitySummary> {
  const { data } = await agentEngineClient.get<ApiResponse<AgentObservabilitySummary>>(
    '/api/v1/ai/agent-observability/summary'
  )
  return data.data
}
