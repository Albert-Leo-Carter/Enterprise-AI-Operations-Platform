export type AssetType = 'FIXED' | 'INTANGIBLE'
export type AssetStatus = 'IN_USE' | 'IDLE' | 'MAINTENANCE' | 'DISPOSED'
export type DepreciationMethod = 'STRAIGHT_LINE' | 'DOUBLE_DECLINING'
export type OrderStatus = 'DRAFT' | 'PENDING_APPROVAL' | 'APPROVED' | 'REJECTED' | 'COMPLETED'
export type DisposalType = 'SCRAP' | 'SALE' | 'WRITE_OFF'
export type DiscrepancyType = 'MATCHED' | 'SURPLUS' | 'SHORTAGE' | 'DAMAGED'
export type AIInsightTargetType = 'ASSET' | 'PORTFOLIO'
export type AIInsightType = 'UTILIZATION_AND_RESIDUAL' | 'IDLE_OPTIMIZATION' | 'REPLACEMENT_PLANNING'
export type UtilizationRating = 'OPTIMAL' | 'UNDERUTILIZED' | 'IDLE_RISK' | 'END_OF_LIFE'

export interface HealthReadyPayload {
  status: string
  service?: string
  checks?: Record<string, unknown>
}

export interface EnterpriseAsset {
  id: string
  tenant_id: string
  asset_code: string
  barcode: string
  asset_name: string
  asset_type: AssetType
  asset_category: string
  department_code: string
  location: string
  custodian_name: string
  custodian_email: string
  custodian_phone: string
  currency: string
  acquisition_cost: string
  salvage_rate: string
  salvage_value: string
  useful_life_months: number
  depreciation_method: DepreciationMethod
  accumulated_depreciation: string
  net_book_value: string
  status: AssetStatus
  disposal_reason: string
  disposed_by: string | null
  disposed_at: string | null
  version: number
  metadata: Record<string, unknown>
  created_by: string
  updated_by: string
  created_at: string
  updated_at: string
}

export interface AssetAssignment {
  id: string
  tenant_id: string
  asset_id: string
  asset_code: string
  department_code: string
  custodian_name: string
  custodian_email: string
  purpose: string
  status: string
  assigned_by: string
  assigned_at: string
  returned_at: string | null
}

export interface AssetCreatePayload {
  asset_code: string
  barcode: string
  asset_name: string
  asset_type: AssetType
  asset_category: string
  department_code: string
  location?: string
  custodian_name?: string
  custodian_email?: string
  custodian_phone?: string
  currency: string
  acquisition_cost: string
  salvage_rate: string
  useful_life_months: number
  depreciation_method: DepreciationMethod
  status?: 'IN_USE' | 'IDLE' | 'MAINTENANCE'
}

export interface AssetTransitionPayload {
  target_status: AssetStatus
  reason?: string
}

export interface AssetAssignPayload {
  department_code: string
  custodian_name: string
  custodian_email?: string
  purpose?: string
}

export interface DepreciationEntry {
  id: string
  tenant_id: string
  run_id: string
  asset_id: string
  asset_code: string
  fiscal_period: string
  depreciation_method: DepreciationMethod
  currency: string
  opening_nbv: string
  depreciation_amount: string
  accumulated_depreciation: string
  closing_nbv: string
  idempotency_key: string
  created_by: string
  trace_id: string
  created_at: string
}

export interface DepreciationRunResult {
  id: string
  tenant_id: string
  fiscal_period: string
  idempotency_key: string
  payload_sha256: string
  method_filter: DepreciationMethod | null
  assets_processed: number
  totals_by_currency: Record<string, string>
  status: string
  idempotent_replay: boolean
  entries: DepreciationEntry[]
  created_by: string
  trace_id: string
  created_at: string
}

export interface DepreciationRunPayload {
  fiscal_period: string
  method_filter?: DepreciationMethod | null
  asset_ids?: string[] | null
  idempotency_key?: string | null
}

export interface AssetTransfer {
  id: string
  tenant_id: string
  transfer_number: string
  asset_id: string
  asset_code: string
  from_department: string
  to_department: string
  from_custodian: string
  to_custodian: string
  reason: string
  asset_nbv_snapshot: string
  currency: string
  requires_group_approval: boolean
  status: OrderStatus
  submitted_by: string | null
  submitted_at: string | null
  approval_request_id: string | null
  approval_snapshot_sha256: string | null
  approved_by: string | null
  approved_at: string | null
  approval_decision_notes: string
  handover_receipt_ref: string
  handover_receipt_sha256: string
  handover_receipt_verified: boolean
  handover_verified_by: string | null
  handover_verified_at: string | null
  completed_by: string | null
  completed_at: string | null
  completion_notes: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface TransferCreatePayload {
  transfer_number: string
  asset_id: string
  to_department: string
  to_custodian?: string
  reason?: string
  force_group_approval?: boolean
}

export interface ApprovalDecisionPayload {
  decision: 'APPROVED' | 'REJECTED'
  expected_snapshot_sha256: string
  notes?: string
}

export interface ReceiptAttachPayload {
  receipt_ref: string
  receipt_sha256: string
}

export interface OrderCompletePayload {
  completion_notes?: string
}

export interface AssetDisposal {
  id: string
  tenant_id: string
  disposal_number: string
  asset_id: string
  asset_code: string
  disposal_type: DisposalType
  disposal_reason: string
  net_book_value_snapshot: string
  proceeds_amount: string
  gain_loss_amount: string
  currency: string
  requires_group_approval: boolean
  status: OrderStatus
  submitted_by: string | null
  submitted_at: string | null
  approval_request_id: string | null
  approval_snapshot_sha256: string | null
  approved_by: string | null
  approved_at: string | null
  approval_decision_notes: string
  disposal_receipt_ref: string
  disposal_receipt_sha256: string
  disposal_receipt_verified: boolean
  disposal_verified_by: string | null
  disposal_verified_at: string | null
  completed_by: string | null
  completed_at: string | null
  completion_notes: string
  created_by: string
  created_at: string
  updated_at: string
}

export interface DisposalCreatePayload {
  disposal_number: string
  asset_id: string
  disposal_type: DisposalType
  disposal_reason: string
  proceeds_amount: string
  proceeds_currency?: string | null
  requires_group_approval: boolean
}

export interface InventoryCount {
  id: string
  tenant_id: string
  count_number: string
  fiscal_period: string
  location: string
  asset_id: string | null
  asset_code: string
  barcode: string
  expected_status: string
  observed_status: string
  discrepancy_type: DiscrepancyType
  book_value: string
  currency: string
  notes: string
  reconciled: boolean
  counted_by: string
  counted_at: string
  reconciled_by: string | null
  reconciled_at: string | null
  created_at: string
}

export interface InventoryCountCreatePayload {
  count_number: string
  fiscal_period: string
  location: string
  asset_id?: string | null
  asset_code?: string
  barcode?: string
  expected_status?: string
  observed_status?: string
  discrepancy_type: DiscrepancyType
  book_value?: string
  currency?: string
  notes?: string
}

export interface AIInsight {
  id: string
  tenant_id: string
  target_type: AIInsightTargetType
  target_id: string
  insight_type: AIInsightType
  utilization_rating: UtilizationRating | string
  estimated_residual_value: string
  currency: string
  confidence_score: string
  source_mode: 'MODEL_GATEWAY' | 'DETERMINISTIC_FALLBACK' | string
  model_used: string
  redacted_prompt_summary: string
  insight_summary: string
  analysis_report: Record<string, unknown>
  recommendations: string[]
  asset_snapshot: Record<string, unknown>
  created_by: string
  trace_id: string
  created_at: string
}

export interface AIInsightCreatePayload {
  target_type: AIInsightTargetType
  target_id: string
  insight_type: AIInsightType
  context_notes?: string
  extra_signals?: Record<string, unknown>
  use_model_gateway?: boolean
}
