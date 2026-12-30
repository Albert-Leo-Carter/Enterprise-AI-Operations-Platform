export type SupplierStatus =
  | 'PENDING_REVIEW'
  | 'ACTIVE'
  | 'SUSPENDED'
  | 'BLACKLISTED'
  | 'DEACTIVATED'

export type RiskTier = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'

export interface SupplierItem {
  id: string
  tenant_id: string
  supplier_code: string
  name: string
  category: string
  status: SupplierStatus
  qualification_score: string
  risk_tier: RiskTier
  country_code: string
  default_currency: string
  contact_name: string
  contact_email: string
  contact_phone: string
  blacklist_reason: string | null
  blacklisted_at: string | null
  deactivated_at: string | null
  metadata_json: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface SupplierCreatePayload {
  supplier_code: string
  name: string
  category: string
  status: 'PENDING_REVIEW' | 'ACTIVE'
  qualification_score: string
  risk_tier: RiskTier
  country_code: string
  default_currency: string
  contact_name: string
  contact_email: string
  contact_phone: string
  bank_account: string
  metadata_json?: Record<string, unknown>
}

export interface SupplierQualificationPayload {
  qualification_score: string
  risk_tier?: RiskTier
  reason: string
}

export interface SupplierStatusTransitionPayload {
  target_status: SupplierStatus
  reason: string
}

export type PurchaseOrderStatus =
  | 'DRAFT'
  | 'PENDING_APPROVAL'
  | 'APPROVED'
  | 'REJECTED'
  | 'PARTIALLY_RECEIVED'
  | 'RECEIVED'

export interface POLineItem {
  id: string
  line_no: number
  sku_code: string
  item_name: string
  currency: string
  ordered_qty: string
  received_qty: string
  unit_price: string
  tax_rate: string
  line_subtotal: string
  line_tax: string
  line_total: string
}

export interface PurchaseOrderItem {
  id: string
  tenant_id: string
  po_number: string
  supplier_id: string
  currency: string
  subtotal_amount: string
  tax_amount: string
  total_amount: string
  status: PurchaseOrderStatus
  idempotency_key: string
  requires_approval: boolean
  approval_request_id: string | null
  approval_snapshot_sha256: string
  approved_by: string | null
  approved_at: string | null
  rejection_reason: string | null
  expected_delivery_date: string | null
  notes: string
  created_by: string
  created_at: string
  updated_at: string
  lines: POLineItem[]
}

export interface PurchaseOrderListData {
  items: PurchaseOrderItem[]
  totals_by_currency: Record<string, string>
}

export interface POLineCreatePayload {
  sku_code: string
  item_name: string
  currency?: string
  ordered_qty: string
  unit_price: string
  tax_rate: string
}

export interface PurchaseOrderCreatePayload {
  po_number: string
  supplier_id: string
  currency: string
  expected_delivery_date?: string | null
  notes: string
  submit_immediately: boolean
  lines: POLineCreatePayload[]
}

export interface PurchaseOrderApprovalPayload {
  action: 'APPROVE' | 'REJECT'
  snapshot_sha256: string
  comment: string
}

export interface ReceiptLineItem {
  id: string
  po_line_id: string
  sku_code: string
  received_qty: string
  unit_price: string
  tax_rate: string
  line_total: string
}

export interface ReceiptItem {
  id: string
  tenant_id: string
  receipt_number: string
  po_id: string
  warehouse_code: string
  currency: string
  invoice_number: string
  invoice_amount: string
  receipt_subtotal: string
  receipt_tax: string
  receipt_total: string
  match_status: 'MATCHED' | 'AMOUNT_VARIANCE' | 'QUANTITY_VARIANCE' | string
  variance_amount: string
  match_details_json: Record<string, unknown>
  received_by: string
  received_at: string
  lines: ReceiptLineItem[]
}

export interface ReceiptCreatePayload {
  receipt_number: string
  po_id: string
  warehouse_code: string
  currency: string
  invoice_number: string
  invoice_amount: string
  lines: Array<{
    po_line_id: string
    received_qty: string
  }>
}

export interface WarehouseItem {
  id: string
  tenant_id: string
  warehouse_code: string
  name: string
  region: string
  status: string
  created_at: string
}

export interface WarehouseCreatePayload {
  warehouse_code: string
  name: string
  region: string
}

export interface InventoryBalanceItem {
  id: string
  tenant_id: string
  warehouse_code: string
  sku_code: string
  item_name: string
  on_hand_qty: string
  reserved_qty: string
  available_qty: string
  safety_stock_qty: string
  reorder_point_qty: string
  version: number
  last_movement_at: string
  updated_at: string
}

export type MovementType =
  | 'INBOUND_RECEIPT'
  | 'OUTBOUND_DEDUCT'
  | 'RESERVE'
  | 'RELEASE'
  | 'ADJUSTMENT'

export interface InventoryMovementPayload {
  warehouse_code: string
  sku_code: string
  movement_type: MovementType
  quantity: string
  reference_type: string
  reference_id: string
}

export interface InventoryThresholdPayload {
  warehouse_code: string
  sku_code: string
  item_name: string
  safety_stock_qty: string
  reorder_point_qty: string
  initial_inbound_qty: string
}

export interface InventoryLedgerItem {
  id: string
  tenant_id: string
  warehouse_code: string
  sku_code: string
  movement_type: MovementType | string
  qty_delta: string
  balance_after: string
  reference_type: string
  reference_id: string
  actor_id: string
  trace_id: string
  created_at: string
}

export interface InventoryMovementResult {
  balance: InventoryBalanceItem
  ledger_entry: InventoryLedgerItem
}

export type AlertType = 'STOCKOUT' | 'BELOW_SAFETY_STOCK' | 'SLOW_MOVING'
export type AlertStatus = 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED'

export interface InventoryAlertItem {
  id: string
  tenant_id: string
  warehouse_code: string
  sku_code: string
  alert_type: AlertType | string
  severity: 'CRITICAL' | 'WARNING' | 'INFO' | string
  current_qty: string
  threshold_qty: string
  days_since_movement: number
  status: AlertStatus | string
  message: string
  detected_at: string
  resolved_at: string | null
}

export interface AlertScanResult {
  scanned_balances: number
  new_alerts_count: number
  new_alerts: InventoryAlertItem[]
}

export type RiskTargetType = 'SUPPLIER' | 'PURCHASE_ORDER' | 'WAREHOUSE_SKU'
export type RiskEventCategory =
  | 'DELIVERY_DELAY'
  | 'SUPPLY_DISRUPTION'
  | 'QUALITY_DEFECT'
  | 'PRICE_VOLATILITY'

export interface RiskAssessmentItem {
  id: string
  tenant_id: string
  target_type: RiskTargetType | string
  target_id: string
  event_category: RiskEventCategory | string
  severity: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL' | string
  risk_score: string
  source_mode: 'MODEL_GATEWAY' | 'DETERMINISTIC_FALLBACK' | string
  model_used: string
  redacted_prompt_summary: string
  attribution_summary: string
  recommendations: string[]
  metrics_snapshot: Record<string, unknown>
  created_by: string
  trace_id: string
  created_at: string
}

export interface RiskAssessmentCreatePayload {
  target_type: RiskTargetType
  target_id: string
  event_category: RiskEventCategory
  delay_days: number
  defect_rate_pct: number
  context_notes: string
  extra_signals?: Record<string, unknown>
  use_model_gateway: boolean
}

export interface HealthReadyStatus {
  status: string
  service?: string
  checks?: Record<string, unknown>
  database?: string
  redis?: string
}
