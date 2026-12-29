import { wfClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  ApprDecisionPayload,
  ApprDelegatePayload,
  ApprRequestCreatePayload,
  ApprRequestRecord,
  ApprTemplateCreatePayload,
  ApprTemplateRecord,
  WFCancelPayload,
  WFDefinitionCreatePayload,
  WFDefinitionRecord,
  WFHealthReady,
  WFInstanceDetailRecord,
  WFInstanceRecord,
  WFInstanceStartPayload,
  WFRecoverPayload,
} from '@/types/workflow'

export function generateIdempotencyKey(prefix: string): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export async function checkWfHealthApi(): Promise<WFHealthReady> {
  const { data } = await wfClient.get<WFHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

export async function listWorkflowDefinitionsApi(workflowCode?: string): Promise<WFDefinitionRecord[]> {
  const { data } = await wfClient.get<ApiResponse<WFDefinitionRecord[]>>('/api/v1/workflows/definitions', {
    params: workflowCode ? { workflow_code: workflowCode } : undefined,
  })
  return data.data
}

export async function getWorkflowDefinitionApi(definitionId: string): Promise<WFDefinitionRecord> {
  const { data } = await wfClient.get<ApiResponse<WFDefinitionRecord>>(
    `/api/v1/workflows/definitions/${encodeURIComponent(definitionId)}`
  )
  return data.data
}

export async function createWorkflowDefinitionApi(
  payload: WFDefinitionCreatePayload
): Promise<WFDefinitionRecord> {
  const { data } = await wfClient.post<ApiResponse<WFDefinitionRecord>>(
    '/api/v1/workflows/definitions',
    payload
  )
  return data.data
}

export async function listWorkflowInstancesApi(params?: {
  status?: string
  workflow_code?: string
  limit?: number
}): Promise<WFInstanceRecord[]> {
  const { data } = await wfClient.get<ApiResponse<WFInstanceRecord[]>>('/api/v1/workflows/instances', {
    params,
  })
  return data.data
}

export async function getWorkflowInstanceDetailApi(instanceId: string): Promise<WFInstanceDetailRecord> {
  const { data } = await wfClient.get<ApiResponse<WFInstanceDetailRecord>>(
    `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}`
  )
  return data.data
}

export async function startWorkflowInstanceApi(
  payload: WFInstanceStartPayload,
  idempotencyKey?: string
): Promise<WFInstanceRecord> {
  const key = idempotencyKey?.trim() || generateIdempotencyKey(`wf-${payload.workflow_code}`)
  const { data } = await wfClient.post<ApiResponse<WFInstanceRecord>>(
    '/api/v1/workflows/instances',
    payload,
    {
      headers: {
        'Idempotency-Key': key,
      },
    }
  )
  return data.data
}

export async function recoverWorkflowInstanceApi(
  instanceId: string,
  payload: WFRecoverPayload = {}
): Promise<WFInstanceRecord> {
  const { data } = await wfClient.post<ApiResponse<WFInstanceRecord>>(
    `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}/recover`,
    payload
  )
  return data.data
}

export async function cancelWorkflowInstanceApi(
  instanceId: string,
  payload: WFCancelPayload
): Promise<WFInstanceRecord> {
  const { data } = await wfClient.post<ApiResponse<WFInstanceRecord>>(
    `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}/cancel`,
    payload
  )
  return data.data
}

export async function listApprovalTemplatesApi(sourceApp?: string): Promise<ApprTemplateRecord[]> {
  const { data } = await wfClient.get<ApiResponse<ApprTemplateRecord[]>>('/api/v1/approvals/templates', {
    params: sourceApp ? { source_app: sourceApp } : undefined,
  })
  return data.data
}

export async function createApprovalTemplateApi(
  payload: ApprTemplateCreatePayload
): Promise<ApprTemplateRecord> {
  const { data } = await wfClient.post<ApiResponse<ApprTemplateRecord>>(
    '/api/v1/approvals/templates',
    payload
  )
  return data.data
}

export async function listApprovalRequestsApi(params?: {
  status?: string
  source_app?: string
  limit?: number
}): Promise<ApprRequestRecord[]> {
  const { data } = await wfClient.get<ApiResponse<ApprRequestRecord[]>>('/api/v1/approvals/requests', {
    params,
  })
  return data.data
}

export async function getApprovalRequestDetailApi(requestId: string): Promise<ApprRequestRecord> {
  const { data } = await wfClient.get<ApiResponse<ApprRequestRecord>>(
    `/api/v1/approvals/requests/${encodeURIComponent(requestId)}`
  )
  return data.data
}

export async function createApprovalRequestApi(
  payload: ApprRequestCreatePayload,
  idempotencyKey?: string
): Promise<ApprRequestRecord> {
  const key = idempotencyKey?.trim() || generateIdempotencyKey(`appr-${payload.template_code}`)
  const { data } = await wfClient.post<ApiResponse<ApprRequestRecord>>(
    '/api/v1/approvals/requests',
    payload,
    {
      headers: {
        'Idempotency-Key': key,
      },
    }
  )
  return data.data
}

export async function decideApprovalRequestApi(
  requestId: string,
  payload: ApprDecisionPayload
): Promise<ApprRequestRecord> {
  const { data } = await wfClient.post<ApiResponse<ApprRequestRecord>>(
    `/api/v1/approvals/requests/${encodeURIComponent(requestId)}/decisions`,
    payload
  )
  return data.data
}

export async function delegateApprovalRequestApi(
  requestId: string,
  payload: ApprDelegatePayload
): Promise<ApprRequestRecord> {
  const { data } = await wfClient.post<ApiResponse<ApprRequestRecord>>(
    `/api/v1/approvals/requests/${encodeURIComponent(requestId)}/delegate`,
    payload
  )
  return data.data
}
