import {
  apiClient,
  clearScopedIdempotencyKey,
  getOrCreateScopedIdempotencyKey,
} from './client'
import type {
  ApiResponse,
  ExceptionCluster,
  JobSummaryReport,
  PaginatedData,
  ReconciliationJob,
  ReconciliationMatch,
  ReconciliationRule,
  ReverificationRun,
} from '@/types/api'

export async function listRulesApi(includeInactive = false): Promise<ReconciliationRule[]> {
  const { data } = await apiClient.get<ApiResponse<ReconciliationRule[]>>('/reconciliation/rules', {
    params: includeInactive ? { include_inactive: true } : undefined,
  })
  return data.data
}

export async function updateRuleApi(
  ruleId: string,
  payload: {
    name?: string
    amount_tolerance?: string
    enable_1_to_n?: boolean
    enable_n_to_1?: boolean
    enable_subset_match?: boolean
    cross_period_days?: number
    carryover_window_days?: number
    is_active?: boolean
  }
): Promise<ReconciliationRule> {
  const { data } = await apiClient.patch<ApiResponse<ReconciliationRule>>(
    `/reconciliation/rules/${ruleId}`,
    payload
  )
  return data.data
}

export async function createRuleApi(payload: {
  name: string
  recon_scope: 'ORDER_PAYMENT' | 'ORDER_ERP' | 'PAYMENT_ERP' | 'THREE_WAY'
  left_source_id: string
  right_source_id: string
  third_source_id?: string | null
  amount_field: 'gross_amount' | 'net_amount'
  amount_tolerance: string
  enable_1_to_n: boolean
  enable_n_to_1: boolean
  enable_subset_match: boolean
  cross_period_days: number
  carryover_window_days?: number
  match_key_config?: Record<string, string>
  status_compatibility_matrix?: Record<string, string[]>
}): Promise<ReconciliationRule> {
  const { data } = await apiClient.post<ApiResponse<ReconciliationRule>>('/reconciliation/rules', payload)
  return data.data
}

export async function listJobsApi(limit?: number): Promise<ReconciliationJob[]> {
  const { data } = await apiClient.get<ApiResponse<ReconciliationJob[]>>('/reconciliation/jobs', {
    params: limit ? { limit } : undefined,
  })
  return data.data
}

export async function createJobApi(payload: {
  rule_id: string
  biz_date_start: string
  biz_date_end: string
  input_batch_ids: Record<string, string[]>
  idempotencyKey?: string
}): Promise<ReconciliationJob> {
  const { idempotencyKey, ...body } = payload
  const scopeKey = `recon_job:${body.rule_id}:${body.biz_date_start}:${body.biz_date_end}:${JSON.stringify(body.input_batch_ids)}`
  const idemKey = idempotencyKey || getOrCreateScopedIdempotencyKey(scopeKey)
  const { data } = await apiClient.post<ApiResponse<ReconciliationJob>>('/reconciliation/jobs', body, {
    headers: { 'Idempotency-Key': idemKey },
  })
  clearScopedIdempotencyKey(scopeKey)
  return data.data
}

export async function resumeJobApi(jobId: string): Promise<ReconciliationJob> {
  const { data } = await apiClient.post<ApiResponse<ReconciliationJob>>(`/reconciliation/jobs/${jobId}/resume`)
  return data.data
}

export async function listJobMatchesApi(
  jobId: string,
  params?: { match_relation?: string; match_status?: string; page?: number; page_size?: number }
): Promise<PaginatedData<ReconciliationMatch>> {
  const { data } = await apiClient.get<ApiResponse<PaginatedData<ReconciliationMatch>>>(
    `/reconciliation/jobs/${jobId}/matches`,
    { params }
  )
  return data.data
}

export async function getJobReportApi(jobId: string): Promise<JobSummaryReport> {
  const { data } = await apiClient.get<ApiResponse<JobSummaryReport>>(`/reconciliation/jobs/${jobId}/report`)
  return data.data
}

export async function reverifyJobApi(jobId: string): Promise<ReverificationRun[]> {
  const { data } = await apiClient.post<ApiResponse<ReverificationRun[]>>(
    `/reconciliation/jobs/${jobId}/reverify`
  )
  return data.data
}

export async function downloadExceptionsCsvApi(jobId: string): Promise<void> {
  const resp = await apiClient.get<string>(`/reconciliation/jobs/${jobId}/report?format=csv`, {
    responseType: 'text',
  })
  const blob = new Blob([resp.data], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `reconcilex_exceptions_${jobId}.csv`
  link.click()
  URL.revokeObjectURL(url)
}

export async function computeJobClustersApi(jobId: string): Promise<ExceptionCluster[]> {
  const { data } = await apiClient.post<ApiResponse<ExceptionCluster[]>>(
    `/reconciliation/jobs/${jobId}/clusters/compute`
  )
  return data.data
}

export async function listJobClustersApi(jobId: string): Promise<ExceptionCluster[]> {
  const { data } = await apiClient.get<ApiResponse<ExceptionCluster[]>>(
    `/reconciliation/jobs/${jobId}/clusters`
  )
  return data.data
}
