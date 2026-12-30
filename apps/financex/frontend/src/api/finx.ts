import { finxHttpClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  AIAssessmentCreatePayload,
  AIAssessmentRecord,
  ApprovalDecision,
  BlacklistEntryCreatePayload,
  BlacklistEntryRecord,
  CaseAttachReceiptPayload,
  CaseDispositionAction,
  CreditDrawdownCreatePayload,
  CreditDrawdownRecord,
  CreditLimitCreatePayload,
  CreditLimitLedgerEntry,
  CreditLimitListResponse,
  CreditLimitRecord,
  CreditReleasePayload,
  CreditStatusAction,
  HealthReadyResponse,
  RiskAlertRecord,
  RiskCaseRecord,
  RiskRuleCreatePayload,
  RiskRuleRecord,
  TransactionEvaluatePayload,
  TransactionEvaluationRecord,
} from '@/types/finx'

// Health probe
export async function checkFinxHealthReadyApi(): Promise<HealthReadyResponse> {
  const { data } = await finxHttpClient.get<HealthReadyResponse>('/health/ready')
  return data
}

// Domain 1: Credit Limits & Multi-Currency Ledger
export async function listCreditLimitsApi(params?: {
  customer_code?: string
  currency?: string
  status?: string
}): Promise<CreditLimitListResponse> {
  const { data } = await finxHttpClient.get<ApiResponse<CreditLimitListResponse>>('/api/v1/finx/credit-limits', {
    params,
  })
  return data.data
}

export async function createCreditLimitApi(payload: CreditLimitCreatePayload): Promise<CreditLimitRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<CreditLimitRecord>>('/api/v1/finx/credit-limits', payload)
  return data.data
}

export async function getCreditLimitApi(limitId: string, signal?: AbortSignal): Promise<CreditLimitRecord> {
  const { data } = await finxHttpClient.get<ApiResponse<CreditLimitRecord>>(`/api/v1/finx/credit-limits/${limitId}`, {
    signal,
  })
  return data.data
}

export async function transitionCreditLimitStatusApi(
  limitId: string,
  payload: { action: CreditStatusAction; reason: string }
): Promise<CreditLimitRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<CreditLimitRecord>>(
    `/api/v1/finx/credit-limits/${limitId}/status`,
    payload
  )
  return data.data
}

export async function decideUnfreezeApprovalApi(
  limitId: string,
  payload: { decision: ApprovalDecision; expected_snapshot_sha256: string; comment?: string }
): Promise<CreditLimitRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<CreditLimitRecord>>(
    `/api/v1/finx/credit-limits/${limitId}/unfreeze-approve`,
    payload
  )
  return data.data
}

export async function createCreditDrawdownApi(
  limitId: string,
  payload: CreditDrawdownCreatePayload
): Promise<CreditDrawdownRecord> {
  const headers = payload.idempotency_key ? { 'Idempotency-Key': payload.idempotency_key } : undefined
  const { data } = await finxHttpClient.post<ApiResponse<CreditDrawdownRecord>>(
    `/api/v1/finx/credit-limits/${limitId}/drawdowns`,
    payload,
    { headers }
  )
  return data.data
}

export async function submitCreditDrawdownApi(drawdownId: string): Promise<CreditDrawdownRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<CreditDrawdownRecord>>(
    `/api/v1/finx/credit-limits/drawdowns/${drawdownId}/submit`
  )
  return data.data
}

export async function releaseCreditApi(
  limitId: string,
  payload: CreditReleasePayload
): Promise<CreditLimitRecord> {
  const headers = payload.idempotency_key ? { 'Idempotency-Key': payload.idempotency_key } : undefined
  const { data } = await finxHttpClient.post<ApiResponse<CreditLimitRecord>>(
    `/api/v1/finx/credit-limits/${limitId}/release`,
    payload,
    { headers }
  )
  return data.data
}

export async function listCreditLimitLedgerApi(
  limitId: string,
  signal?: AbortSignal
): Promise<CreditLimitLedgerEntry[]> {
  const { data } = await finxHttpClient.get<ApiResponse<CreditLimitLedgerEntry[]>>(
    `/api/v1/finx/credit-limits/${limitId}/ledger`,
    { signal }
  )
  return data.data
}

// Domain 2: Real-Time Risk Rules, Blacklist & Transaction Evaluation
export async function listRiskRulesApi(activeOnly = true): Promise<RiskRuleRecord[]> {
  const { data } = await finxHttpClient.get<ApiResponse<RiskRuleRecord[]>>('/api/v1/finx/risk-rules', {
    params: { active_only: activeOnly },
  })
  return data.data
}

export async function createRiskRuleApi(payload: RiskRuleCreatePayload): Promise<RiskRuleRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<RiskRuleRecord>>('/api/v1/finx/risk-rules', payload)
  return data.data
}

export async function listBlacklistEntriesApi(): Promise<BlacklistEntryRecord[]> {
  const { data } = await finxHttpClient.get<ApiResponse<BlacklistEntryRecord[]>>('/api/v1/finx/risk-rules/blacklist')
  return data.data
}

export async function createBlacklistEntryApi(payload: BlacklistEntryCreatePayload): Promise<BlacklistEntryRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<BlacklistEntryRecord>>(
    '/api/v1/finx/risk-rules/blacklist',
    payload
  )
  return data.data
}

export async function evaluateTransactionApi(
  payload: TransactionEvaluatePayload
): Promise<TransactionEvaluationRecord> {
  const headers = payload.idempotency_key ? { 'Idempotency-Key': payload.idempotency_key } : undefined
  const { data } = await finxHttpClient.post<ApiResponse<TransactionEvaluationRecord>>(
    '/api/v1/finx/transactions/evaluate',
    payload,
    { headers }
  )
  return data.data
}

export async function listTransactionEvaluationsApi(params?: {
  customer_code?: string
  decision?: string
  limit?: number
}): Promise<TransactionEvaluationRecord[]> {
  const { data } = await finxHttpClient.get<ApiResponse<TransactionEvaluationRecord[]>>(
    '/api/v1/finx/transactions/evaluations',
    { params }
  )
  return data.data
}

// Domain 3: Risk Alerts & Cases
export async function listRiskAlertsApi(status?: string): Promise<RiskAlertRecord[]> {
  const { data } = await finxHttpClient.get<ApiResponse<RiskAlertRecord[]>>('/api/v1/finx/alerts', {
    params: status ? { status } : undefined,
  })
  return data.data
}

export async function acknowledgeRiskAlertApi(alertId: string): Promise<RiskAlertRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<RiskAlertRecord>>(
    `/api/v1/finx/alerts/${alertId}/acknowledge`
  )
  return data.data
}

export async function listRiskCasesApi(params?: {
  status?: string
  severity?: string
}): Promise<RiskCaseRecord[]> {
  const { data } = await finxHttpClient.get<ApiResponse<RiskCaseRecord[]>>('/api/v1/finx/cases', { params })
  return data.data
}

export async function getRiskCaseApi(caseId: string, signal?: AbortSignal): Promise<RiskCaseRecord> {
  const { data } = await finxHttpClient.get<ApiResponse<RiskCaseRecord>>(`/api/v1/finx/cases/${caseId}`, { signal })
  return data.data
}

export async function attachCaseReceiptApi(
  caseId: string,
  payload: CaseAttachReceiptPayload
): Promise<RiskCaseRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<RiskCaseRecord>>(
    `/api/v1/finx/cases/${caseId}/attach-receipt`,
    payload
  )
  return data.data
}

export async function requestCaseReleaseApi(caseId: string, justification: string): Promise<RiskCaseRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<RiskCaseRecord>>(
    `/api/v1/finx/cases/${caseId}/request-release`,
    { justification }
  )
  return data.data
}

export async function decideCaseApprovalApi(
  caseId: string,
  payload: { decision: ApprovalDecision; expected_snapshot_sha256: string; comment?: string }
): Promise<RiskCaseRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<RiskCaseRecord>>(
    `/api/v1/finx/cases/${caseId}/approval-decision`,
    payload
  )
  return data.data
}

export async function closeCaseApi(
  caseId: string,
  payload: { disposition_action: CaseDispositionAction; resolution_notes: string }
): Promise<RiskCaseRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<RiskCaseRecord>>(
    `/api/v1/finx/cases/${caseId}/close`,
    payload
  )
  return data.data
}

// Domain 4: AI Financial Risk Assessment & Compliance Reports
export async function listAIAssessmentsApi(params?: {
  target_type?: string
  compliance_status?: string
  limit?: number
}): Promise<AIAssessmentRecord[]> {
  const { data } = await finxHttpClient.get<ApiResponse<AIAssessmentRecord[]>>('/api/v1/finx/ai-assessments', {
    params,
  })
  return data.data
}

export async function createAIAssessmentApi(payload: AIAssessmentCreatePayload): Promise<AIAssessmentRecord> {
  const { data } = await finxHttpClient.post<ApiResponse<AIAssessmentRecord>>('/api/v1/finx/ai-assessments', payload)
  return data.data
}
