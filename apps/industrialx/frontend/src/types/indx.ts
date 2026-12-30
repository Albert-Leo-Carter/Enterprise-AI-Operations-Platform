export interface ListEnvelope<T> {
  items: T[]
  count: number
}

// --- Domain 1: Production Lines & Equipment Asset Ledger ---

export type EquipmentStatus = 'RUNNING' | 'MAINTENANCE' | 'STOPPED' | 'DECOMMISSIONED'
export type LineStatus = 'RUNNING' | 'MAINTENANCE' | 'STOPPED'

export interface ProductionLine {
  id: string
  tenant_id: string
  line_code: string
  line_name: string
  plant_code: string
  status: LineStatus | string
  oee_target_pct: string
  metadata: Record<string, unknown>
  created_by: string
  updated_by: string
  created_at: string
  updated_at: string
}

export interface ProductionLineCreatePayload {
  line_code: string
  line_name: string
  plant_code: string
  oee_target_pct: string
  metadata?: Record<string, unknown>
}

export interface EquipmentAsset {
  id: string
  tenant_id: string
  line_id: string | null
  equipment_code: string
  equipment_name: string
  asset_type: string
  manufacturer: string
  serial_number: string
  status: EquipmentStatus
  health_score: string
  decommission_reason: string | null
  decommissioned_by: string | null
  decommissioned_at: string | null
  version: number
  metadata: Record<string, unknown>
  created_by: string
  updated_by: string
  created_at: string
  updated_at: string
}

export interface EquipmentCreatePayload {
  equipment_code: string
  equipment_name: string
  line_id?: string | null
  asset_type: string
  manufacturer?: string
  serial_number?: string
  status?: 'RUNNING' | 'MAINTENANCE' | 'STOPPED'
  health_score?: string
  operator_email?: string
  operator_phone?: string
  plc_credentials_ref?: string
  metadata?: Record<string, unknown>
}

export interface EquipmentTransitionPayload {
  target_status: EquipmentStatus
  reason?: string
  health_score?: string | null
}

// --- Domain 2: Industrial Telemetry & Anomaly Alerts ---

export type MetricType = 'TEMPERATURE' | 'VIBRATION' | 'CURRENT' | 'OEE' | 'PRESSURE' | 'RPM'
export type ComparisonOp = 'GT' | 'GTE' | 'LT' | 'LTE'
export type AlertSeverity = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'
export type AlertStatus = 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED'

export interface TelemetryRule {
  id: string
  tenant_id: string
  rule_code: string
  rule_name: string
  metric_type: MetricType
  equipment_id: string | null
  asset_type: string | null
  comparison_op: ComparisonOp
  warning_threshold: string | null
  critical_threshold: string | null
  drift_pct_threshold: string | null
  severity: AlertSeverity
  is_active: boolean
  version: number
  created_by: string
  created_at: string
}

export interface TelemetryRuleCreatePayload {
  rule_code: string
  rule_name: string
  metric_type: MetricType
  equipment_id?: string | null
  asset_type?: string | null
  comparison_op: ComparisonOp
  warning_threshold?: string | null
  critical_threshold?: string | null
  drift_pct_threshold?: string | null
  severity: AlertSeverity
}

export interface TriggeredRuleHit {
  rule_id: string
  rule_code: string
  severity: string
  reason: string
}

export interface AnomalyAlert {
  id: string
  tenant_id: string
  alert_number: string
  equipment_id: string
  equipment_code: string
  telemetry_record_id: string | null
  rule_id: string | null
  metric_type: MetricType | string
  severity: AlertSeverity
  status: AlertStatus
  summary: string
  measured_value: string
  threshold_value: string | null
  acknowledged_by: string | null
  acknowledged_at: string | null
  resolved_by: string | null
  resolved_at: string | null
  created_at: string
  updated_at: string
}

export interface TelemetryRecord {
  id: string
  tenant_id: string
  equipment_id: string
  equipment_code: string
  metric_type: MetricType
  metric_value: string
  unit: string
  baseline_value: string | null
  drift_pct: string | null
  idempotency_key: string
  payload_sha256: string
  anomaly_detected: boolean
  evaluation_status: 'NORMAL' | 'WARNING' | 'CRITICAL' | 'DRIFT_ALERT' | string
  triggered_rules: TriggeredRuleHit[]
  idempotent_replay: boolean
  recorded_at: string
  ingested_by: string
  trace_id: string
  created_at: string
  generated_alerts?: AnomalyAlert[]
}

export interface TelemetryIngestPayload {
  equipment_id: string
  metric_type: MetricType
  metric_value: string
  unit?: string
  baseline_value?: string | null
  idempotency_key?: string
}

export interface AlertActionPayload {
  notes?: string
}

// --- Domain 3: Predictive Maintenance Work Orders & Group Approval ---

export type MaintenanceType = 'PREVENTIVE' | 'PREDICTIVE' | 'CORRECTIVE' | 'EMERGENCY'
export type WorkOrderPriority = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'
export type WorkOrderStatus = 'DRAFT' | 'PENDING_APPROVAL' | 'APPROVED' | 'IN_PROGRESS' | 'CLOSED' | 'REJECTED' | 'CANCELLED'
export type CostCategory = 'SPARE_PART' | 'LABOR' | 'CONTRACTOR' | 'CALIBRATION'

export interface SparePartItem {
  id: string
  work_order_id: string
  part_code: string
  part_name: string
  cost_category: CostCategory
  quantity: string
  unit_cost: string
  line_total: string
  currency: string
  created_by: string
  created_at: string
}

export interface SparePartItemPayload {
  part_code: string
  part_name: string
  cost_category: CostCategory
  quantity: string
  unit_cost: string
  currency: string
}

export interface MaintenanceWorkOrder {
  id: string
  tenant_id: string
  work_order_number: string
  equipment_id: string
  equipment_code: string
  alert_id: string | null
  title: string
  description: string
  maintenance_type: MaintenanceType
  priority: WorkOrderPriority
  requires_line_stoppage: boolean
  requires_group_approval: boolean
  status: WorkOrderStatus
  estimated_cost: string
  estimated_currency: string
  spare_parts: SparePartItem[]
  cost_totals_by_currency: Record<string, string>
  submitted_by: string | null
  submitted_at: string | null
  approval_request_id: string | null
  approval_snapshot_sha256: string | null
  approved_by: string | null
  approved_at: string | null
  approval_decision_notes: string | null
  completion_receipt_ref: string | null
  completion_receipt_sha256: string | null
  completion_receipt_verified: boolean
  completion_verified_by: string | null
  completion_verified_at: string | null
  closed_by: string | null
  closed_at: string | null
  closure_notes: string | null
  created_by: string
  created_at: string
  updated_at: string
}

export interface WorkOrderCreatePayload {
  equipment_id: string
  alert_id?: string | null
  title: string
  description?: string
  maintenance_type: MaintenanceType
  priority: WorkOrderPriority
  requires_line_stoppage: boolean
  estimated_cost: string
  estimated_currency: string
  spare_parts?: SparePartItemPayload[]
}

export interface WorkOrderApprovalDecisionPayload {
  decision: 'APPROVE' | 'REJECT'
  expected_snapshot_sha256: string
  notes?: string
}

export interface CompletionReceiptAttachPayload {
  receipt_ref: string
  receipt_sha256: string
  inspector_notes?: string
}

export interface WorkOrderClosePayload {
  closure_notes?: string
}

// --- Domain 4: AI Industrial Fault Root-Cause Diagnostics ---

export type DiagnosticTargetType = 'EQUIPMENT' | 'ALERT' | 'WORK_ORDER'
export type DiagnosticType = 'ROOT_CAUSE_ANALYSIS' | 'VIBRATION_SPECTRUM' | 'THERMAL_DRIFT' | 'OEE_LOSS_ATTRIBUTION'
export type DiagnosticSourceMode = 'MODEL_GATEWAY' | 'DETERMINISTIC_FALLBACK' | string

export interface AIDiagnostic {
  id: string
  tenant_id: string
  target_type: DiagnosticTargetType
  target_id: string
  diagnostic_type: DiagnosticType
  severity: AlertSeverity
  confidence_score: string
  root_cause_category: string
  source_mode: DiagnosticSourceMode
  model_used: string
  redacted_prompt_summary: string
  diagnostic_summary: string
  root_cause_report: Record<string, unknown>
  recommendations: string[]
  telemetry_snapshot: Record<string, unknown>
  created_by: string
  trace_id: string
  created_at: string
}

export interface AIDiagnosticCreatePayload {
  target_type: DiagnosticTargetType
  target_id: string
  diagnostic_type: DiagnosticType
  use_model_gateway: boolean
  context_notes?: string
  extra_signals?: Record<string, unknown>
}

export interface HealthReadyResponse {
  status: string
  service?: string
  checks?: Record<string, unknown>
}
