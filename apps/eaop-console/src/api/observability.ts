import { obsClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  AlertEvaluateResult,
  AlertEventListData,
  AlertRuleCreatePayload,
  AlertRuleListData,
  AlertRuleRecord,
  AlertRuleUpdatePayload,
  CostLedgerData,
  EvalDatasetCreatePayload,
  EvalDatasetListData,
  EvalDatasetRecord,
  EvalRunCreatePayload,
  EvalRunListData,
  EvalRunRecord,
  ObservabilityHealthReady,
  ObsOverviewData,
  TraceDetailData,
  TraceListData,
} from '@/types/observability'

export async function checkObsHealthApi(): Promise<ObservabilityHealthReady> {
  const { data } = await obsClient.get<ObservabilityHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

export async function getObsOverviewApi(params?: {
  window_hours?: number
  target_tenant_id?: string
}): Promise<ObsOverviewData> {
  const { data } = await obsClient.get<ApiResponse<ObsOverviewData>>('/api/v1/ai/observability/overview', {
    params,
  })
  return data.data
}

export async function getCostLedgerApi(params?: {
  currency?: string
  source_module?: string
  model_code?: string
  application_id?: string
  days?: number
  target_tenant_id?: string
}): Promise<CostLedgerData> {
  const { data } = await obsClient.get<ApiResponse<CostLedgerData>>('/api/v1/ai/observability/cost-ledger', {
    params: { ...params, export_format: 'json' },
  })
  return data.data
}

export async function exportCostLedgerCsvApi(params?: {
  currency?: string
  source_module?: string
  model_code?: string
  application_id?: string
  days?: number
  target_tenant_id?: string
}): Promise<string> {
  const { data } = await obsClient.get<string>('/api/v1/ai/observability/cost-ledger', {
    params: { ...params, export_format: 'csv' },
    responseType: 'text',
  })
  return data
}

export async function listTracesApi(params?: {
  trace_id?: string
  source_module?: string
  status?: string
  model_code?: string
  min_latency_ms?: number
  target_tenant_id?: string
  limit?: number
}): Promise<TraceListData> {
  const { data } = await obsClient.get<ApiResponse<TraceListData>>('/api/v1/ai/observability/traces', {
    params,
  })
  return data.data
}

export async function getTraceDetailApi(
  traceId: string,
  targetTenantId?: string
): Promise<TraceDetailData> {
  const { data } = await obsClient.get<ApiResponse<TraceDetailData>>(
    `/api/v1/ai/observability/traces/${encodeURIComponent(traceId)}`,
    {
      params: targetTenantId ? { target_tenant_id: targetTenantId } : undefined,
    }
  )
  return data.data
}

export async function listAlertRulesApi(targetTenantId?: string): Promise<AlertRuleListData> {
  const { data } = await obsClient.get<ApiResponse<AlertRuleListData>>('/api/v1/ai/observability/alerts/rules', {
    params: targetTenantId ? { target_tenant_id: targetTenantId } : undefined,
  })
  return data.data
}

export async function createAlertRuleApi(payload: AlertRuleCreatePayload): Promise<AlertRuleRecord> {
  const { data } = await obsClient.post<ApiResponse<AlertRuleRecord>>(
    '/api/v1/ai/observability/alerts/rules',
    payload
  )
  return data.data
}

export async function updateAlertRuleApi(
  ruleId: string,
  payload: AlertRuleUpdatePayload
): Promise<AlertRuleRecord> {
  const { data } = await obsClient.patch<ApiResponse<AlertRuleRecord>>(
    `/api/v1/ai/observability/alerts/rules/${ruleId}`,
    payload
  )
  return data.data
}

export async function evaluateAlertsApi(): Promise<AlertEvaluateResult> {
  const { data } = await obsClient.post<ApiResponse<AlertEvaluateResult>>(
    '/api/v1/ai/observability/alerts/evaluate'
  )
  return data.data
}

export async function listAlertEventsApi(params?: {
  severity?: string
  metric_type?: string
  target_tenant_id?: string
  limit?: number
}): Promise<AlertEventListData> {
  const { data } = await obsClient.get<ApiResponse<AlertEventListData>>('/api/v1/ai/observability/alerts', {
    params,
  })
  return data.data
}

export async function listEvalDatasetsApi(targetTenantId?: string): Promise<EvalDatasetListData> {
  const { data } = await obsClient.get<ApiResponse<EvalDatasetListData>>(
    '/api/v1/ai/observability/evaluations/datasets',
    {
      params: targetTenantId ? { target_tenant_id: targetTenantId } : undefined,
    }
  )
  return data.data
}

export async function createEvalDatasetApi(payload: EvalDatasetCreatePayload): Promise<EvalDatasetRecord> {
  const { data } = await obsClient.post<ApiResponse<EvalDatasetRecord>>(
    '/api/v1/ai/observability/evaluations/datasets',
    payload
  )
  return data.data
}

export async function listEvalRunsApi(params?: {
  target_tenant_id?: string
  limit?: number
}): Promise<EvalRunListData> {
  const { data } = await obsClient.get<ApiResponse<EvalRunListData>>('/api/v1/ai/observability/evaluations', {
    params,
  })
  return data.data
}

export async function createEvalRunApi(payload: EvalRunCreatePayload): Promise<EvalRunRecord> {
  const { data } = await obsClient.post<ApiResponse<EvalRunRecord>>(
    '/api/v1/ai/observability/evaluations',
    payload
  )
  return data.data
}

export async function getEvalRunDetailApi(
  runId: string,
  targetTenantId?: string
): Promise<EvalRunRecord> {
  const { data } = await obsClient.get<ApiResponse<EvalRunRecord>>(
    `/api/v1/ai/observability/evaluations/${runId}`,
    {
      params: targetTenantId ? { target_tenant_id: targetTenantId } : undefined,
    }
  )
  return data.data
}
