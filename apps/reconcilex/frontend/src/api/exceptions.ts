import { apiClient } from './client'
import type {
  AiAnalysisRun,
  AiClusterRun,
  ApiResponse,
  BatchResolution,
  ExceptionDetail,
  ExceptionResolution,
  PaginatedData,
  ReconciliationException,
  ReverificationRun,
} from '@/types/api'

export async function listExceptionsApi(params?: {
  job_id?: string
  status?: string
  exception_type?: string
  severity?: string
  business_key?: string
  page?: number
  page_size?: number
}): Promise<PaginatedData<ReconciliationException>> {
  const { data } = await apiClient.get<ApiResponse<PaginatedData<ReconciliationException>>>('/exceptions', {
    params,
  })
  return data.data
}

export async function getExceptionDetailApi(exceptionId: string): Promise<ExceptionDetail> {
  const { data } = await apiClient.get<ApiResponse<ExceptionDetail>>(`/exceptions/${exceptionId}`)
  return data.data
}

export async function triggerAiAnalysisApi(exceptionId: string): Promise<AiAnalysisRun> {
  const { data } = await apiClient.post<ApiResponse<AiAnalysisRun>>(`/exceptions/${exceptionId}/ai-analyze`)
  return data.data
}

export async function proposeResolutionApi(
  exceptionId: string,
  payload: {
    action_type: string
    adjustment_amount: string
    reason: string
    attachments: string[]
    ai_analysis_id?: string | null
  }
): Promise<ExceptionResolution> {
  const { data } = await apiClient.post<ApiResponse<ExceptionResolution>>(
    `/exceptions/${exceptionId}/resolutions`,
    payload
  )
  return data.data
}

export async function reverifyExceptionApi(exceptionId: string): Promise<ReverificationRun> {
  const { data } = await apiClient.post<ApiResponse<ReverificationRun>>(
    `/exceptions/${exceptionId}/reverify`
  )
  return data.data
}

export async function listPendingApprovalsApi(): Promise<ExceptionResolution[]> {
  const { data } = await apiClient.get<ApiResponse<ExceptionResolution[]>>('/approvals/pending')
  return data.data
}

export async function decideApprovalApi(
  resolutionId: string,
  payload: { decision: 'APPROVED' | 'REJECTED'; comment?: string }
): Promise<ExceptionResolution> {
  const { data } = await apiClient.post<ApiResponse<ExceptionResolution>>(
    `/approvals/${resolutionId}/decision`,
    payload
  )
  return data.data
}

export async function triggerClusterAiAnalysisApi(clusterId: string): Promise<AiClusterRun> {
  const { data } = await apiClient.post<ApiResponse<AiClusterRun>>(
    `/exceptions/clusters/${clusterId}/ai-analyze`
  )
  return data.data
}

export async function listClusterAiAnalysesApi(clusterId: string): Promise<AiClusterRun[]> {
  const { data } = await apiClient.get<ApiResponse<AiClusterRun[]>>(
    `/exceptions/clusters/${clusterId}/ai-analyses`
  )
  return data.data
}

export async function proposeBatchResolutionApi(payload: {
  job_id: string
  cluster_id?: string | null
  ai_cluster_run_id?: string | null
  exception_ids: string[]
  action_type: string
  adjustment_mode: 'MATCH_EXCEPTION_DIFF' | 'ZERO_NON_MONETARY'
  reason: string
  attachments: string[]
}): Promise<BatchResolution> {
  const { data } = await apiClient.post<ApiResponse<BatchResolution>>(
    '/exceptions/batch-resolutions',
    payload
  )
  return data.data
}

export async function reverifyBatchResolutionApi(batchId: string): Promise<BatchResolution> {
  const { data } = await apiClient.post<ApiResponse<BatchResolution>>(
    `/exceptions/batch-resolutions/${batchId}/reverify`
  )
  return data.data
}

export async function listBatchResolutionsApi(params?: {
  job_id?: string
  status?: string
  limit?: number
}): Promise<BatchResolution[]> {
  const { data } = await apiClient.get<ApiResponse<BatchResolution[]>>('/exceptions/batch-resolutions', {
    params,
  })
  return data.data
}

export async function getBatchResolutionApi(batchId: string): Promise<BatchResolution> {
  const { data } = await apiClient.get<ApiResponse<BatchResolution>>(
    `/exceptions/batch-resolutions/${batchId}`
  )
  return data.data
}

export async function listPendingBatchApprovalsApi(): Promise<BatchResolution[]> {
  const { data } = await apiClient.get<ApiResponse<BatchResolution[]>>('/approvals/batches/pending')
  return data.data
}

export async function decideBatchApprovalApi(
  batchId: string,
  payload: { decision: 'APPROVED' | 'REJECTED'; comment?: string }
): Promise<BatchResolution> {
  const { data } = await apiClient.post<ApiResponse<BatchResolution>>(
    `/approvals/batches/${batchId}/decision`,
    payload
  )
  return data.data
}
