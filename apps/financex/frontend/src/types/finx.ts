export type RiskRating = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'
export type CreditLimitStatus = 'ACTIVE' | 'FROZEN' | 'PENDING_UNFREEZE' | 'REVOKED'
export type CreditStatusAction = 'FREEZE' | 'REVOKE' | 'REQUEST_UNFREEZE'
export type ApprovalDecision = 'APPROVE' | 'REJECT'
export type DrawdownMode = 'DRAFT' | 'SUBMIT'

export interface CreditLimitRecord {
  id: string
  tenant_id: string
  customer_code: string
  customer_name: string
  currency: string
  credit_limit: string
  utilized_amount: string
  reserved_amount: string
  available_amount: string
  status: CreditLimitStatus
  risk_rating: RiskRating
  freeze_reason?: string | null
  frozen_by?: string | null
  frozen_at?: string | null
  revoked_at?: string | null
  unfreeze_requested_by?: string | null
  approval_request_id?: string | null
  approval_snapshot_sha256?: string | null
  approved_by?: string | null
  approved_at?: string | null
  version: number
  created_by: string
  created_at: string
  updated_at: string
}

export interface CurrencyTotalsSummary {
  credit_limit: string
  utilized_amount: string
  available_amount: string
}

export interface CreditLimitListResponse {
  items: CreditLimitRecord[]
  totals_by_currency: Record<string, CurrencyTotalsSummary>
}

export interface CreditDrawdownRecord {
  id: string
  tenant_id: string
  drawdown_number: string
  credit_limit_id: string
  customer_code: string
  currency: string
  amount: string
  status: string
  idempotency_key?: string | null
  purpose: string
  submitted_at?: string | null
  created_by: string
  created_at: string
}

export interface CreditLimitLedgerEntry {
  id: string
  tenant_id: string
  credit_limit_id: string
  customer_code: string
  currency: string
  movement_type: string
  amount_delta: string
  utilized_after: string
  reserved_after: string
  available_after: string
  reference_type: string
  reference_id: string
  actor_id: string
  trace_id: string
  created_at: string
}

export interface CreditLimitCreatePayload {
  customer_code: string
  customer_name: string
  currency: string
  credit_limit: string
  risk_rating: RiskRating
  contact_email?: string
  contact_phone?: string
  bank_account?: string
  metadata?: Record<string, unknown>
}

export interface CreditDrawdownCreatePayload {
  amount: string
  currency: string
  mode: DrawdownMode
  purpose?: string
  idempotency_key?: string
}

export interface CreditReleasePayload {
  amount: string
  currency: string
  reference_id?: string
  idempotency_key?: string
}

export type RiskRuleType =
  | 'SINGLE_TXN_LIMIT'
  | 'VELOCITY_WINDOW'
  | 'BLACKLIST'
  | 'CROSS_CURRENCY_COUNTERPARTY'

export type RuleActionOnHit = 'BLOCK' | 'MANUAL_REVIEW' | 'FLAG'
export type TransactionDecision = 'ALLOW' | 'MANUAL_REVIEW' | 'BLOCK'
export type BlacklistEntityType = 'COUNTERPARTY' | 'ACCOUNT' | 'CUSTOMER' | 'COUNTRY'
export type BlacklistSeverity = 'MEDIUM' | 'HIGH' | 'CRITICAL'

export interface RiskRuleRecord {
  id: string
  tenant_id: string
  rule_code: string
  version: number
  name: string
  rule_type: RiskRuleType
  currency?: string | null
  threshold_amount?: string | null
  window_seconds?: number | null
  max_count_in_window?: number | null
  score_weight: string
  action_on_hit: RuleActionOnHit
  config: Record<string, unknown>
  is_active: boolean
  created_by: string
  created_at: string
}

export interface RiskRuleCreatePayload {
  rule_code: string
  name: string
  rule_type: RiskRuleType
  currency?: string | null
  threshold_amount?: string | null
  window_seconds?: number | null
  max_count_in_window?: number | null
  score_weight: string
  action_on_hit: RuleActionOnHit
  config?: Record<string, unknown>
  activate?: boolean
}

export interface BlacklistEntryRecord {
  id: string
  tenant_id: string
  entity_type: BlacklistEntityType
  entity_value: string
  reason: string
  severity: BlacklistSeverity
  is_active: boolean
  created_by: string
  created_at: string
}

export interface BlacklistEntryCreatePayload {
  entity_type: BlacklistEntityType
  entity_value: string
  reason: string
  severity: BlacklistSeverity
}

export interface MatchedRuleHit {
  rule_code: string
  version?: number
  rule_type?: string
  score_weight?: string
  action_on_hit?: string
  reason?: string
}

export interface TransactionEvaluationRecord {
  id: string
  tenant_id: string
  idempotency_key?: string | null
  idempotent_replay: boolean
  transaction_ref: string
  customer_code: string
  counterparty_code: string
  counterparty_country: string
  currency: string
  amount: string
  channel: string
  risk_score: string
  decision: TransactionDecision
  matched_rules: MatchedRuleHit[]
  credit_limit_id?: string | null
  alert_id?: string | null
  case_id?: string | null
  evaluated_by: string
  trace_id: string
  evaluated_at: string
}

export interface TransactionEvaluatePayload {
  transaction_ref: string
  customer_code: string
  counterparty_code: string
  counterparty_country: string
  currency: string
  amount: string
  channel: string
  account_no?: string
  idempotency_key?: string
  metadata?: Record<string, unknown>
}

export type AlertStatus = 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED'

export interface RiskAlertRecord {
  id: string
  tenant_id: string
  alert_number: string
  alert_type: string
  severity: RiskRating
  status: AlertStatus
  transaction_eval_id?: string | null
  customer_code: string
  currency: string
  amount: string
  message: string
  detected_at: string
  resolved_at?: string | null
}

export type CaseStatus =
  | 'OPEN'
  | 'INVESTIGATING'
  | 'PENDING_APPROVAL'
  | 'APPROVED_RELEASE'
  | 'BLOCKED_CONFIRMED'
  | 'CLOSED'

export type ReceiptType = 'INTERCEPT_RECEIPT' | 'WRITE_OFF_RECEIPT' | 'RELEASE_APPROVAL_RECEIPT'
export type CaseDispositionAction = 'BLOCK_CONFIRMED' | 'WRITE_OFF' | 'OVERRIDE_RELEASE'

export interface RiskCaseRecord {
  id: string
  tenant_id: string
  case_number: string
  transaction_eval_id?: string | null
  alert_id?: string | null
  customer_code: string
  currency: string
  amount: string
  risk_score: string
  severity: RiskRating
  status: CaseStatus
  disposition_action?: CaseDispositionAction | null
  receipt_type?: ReceiptType | null
  receipt_reference?: string | null
  receipt_verified: boolean
  receipt_payload?: Record<string, unknown> | null
  requires_approval: boolean
  approval_request_id?: string | null
  approval_snapshot_sha256?: string | null
  submitted_by?: string | null
  approved_by?: string | null
  approved_at?: string | null
  resolution_notes: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface CaseAttachReceiptPayload {
  receipt_type: ReceiptType
  receipt_reference: string
  receipt_currency: string
  receipt_amount: string
  issuer_system: string
  receipt_sha256: string
  notes?: string
}

export type AIAssessmentTargetType = 'CREDIT_LIMIT' | 'TRANSACTION' | 'CASE' | 'CUSTOMER'
export type AIAssessmentType = 'ANTI_FRAUD' | 'CREDIT_REVIEW' | 'AML_COMPLIANCE' | 'EXPOSURE_AUDIT'
export type ComplianceStatus = 'COMPLIANT' | 'REVIEW_REQUIRED' | 'NON_COMPLIANT'
export type AISourceMode = 'MODEL_GATEWAY' | 'DETERMINISTIC_FALLBACK' | string

export interface AIAssessmentRecord {
  id: string
  tenant_id: string
  target_type: AIAssessmentTargetType
  target_id: string
  assessment_type: AIAssessmentType
  severity: RiskRating
  risk_score: string
  compliance_status: ComplianceStatus
  source_mode: AISourceMode
  model_used: string
  redacted_prompt_summary: string
  assessment_summary: string
  compliance_report: {
    assessment_type?: string
    compliance_status?: string
    findings?: string[]
    controls_checked?: string[]
    [key: string]: unknown
  }
  recommendations: string[]
  metrics_snapshot: Record<string, unknown>
  created_by: string
  trace_id: string
  created_at: string
}

export interface AIAssessmentCreatePayload {
  target_type: AIAssessmentTargetType
  target_id: string
  assessment_type: AIAssessmentType
  context_notes?: string
  extra_signals?: Record<string, unknown>
  use_model_gateway?: boolean
}

export interface HealthReadyResponse {
  status: string
  service?: string
  checks?: Record<string, unknown>
}
