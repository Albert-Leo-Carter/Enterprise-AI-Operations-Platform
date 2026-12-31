import { indxHttpClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  AIDiagnostic,
  AIDiagnosticCreatePayload,
  AlertActionPayload,
  AnomalyAlert,
  CompletionReceiptAttachPayload,
  EquipmentAsset,
  EquipmentCreatePayload,
  EquipmentTransitionPayload,
  HealthReadyResponse,
  ListEnvelope,
  MaintenanceWorkOrder,
  ProductionLine,
  ProductionLineCreatePayload,
  SparePartItemPayload,
  TelemetryIngestPayload,
  TelemetryRecord,
  TelemetryRule,
  TelemetryRuleCreatePayload,
  WorkOrderApprovalDecisionPayload,
  WorkOrderClosePayload,
  WorkOrderCreatePayload,
} from '@/types/indx'

// --- Health Probe ---

export async function checkIndxHealthReadyApi(): Promise<HealthReadyResponse> {
  const { data } = await indxHttpClient.get<HealthReadyResponse>('/health/ready')
  return data
}

// --- Domain 1: Production Lines & Equipment Asset Ledger ---

export async function listProductionLinesApi(params?: { limit?: number }): Promise<ListEnvelope<ProductionLine>> {
  const { data } = await indxHttpClient.get<ApiResponse<ListEnvelope<ProductionLine>>>('/api/v1/indx/equipment/lines', {
    params,
  })
  return data.data
}

export async function createProductionLineApi(payload: ProductionLineCreatePayload): Promise<ProductionLine> {
  const { data } = await indxHttpClient.post<ApiResponse<ProductionLine>>('/api/v1/indx/equipment/lines', payload)
  return data.data
}

export async function listEquipmentApi(params?: {
  status?: string
  line_id?: string
  limit?: number
}): Promise<ListEnvelope<EquipmentAsset>> {
  const { data } = await indxHttpClient.get<ApiResponse<ListEnvelope<EquipmentAsset>>>('/api/v1/indx/equipment', {
    params,
  })
  return data.data
}

export async function createEquipmentApi(payload: EquipmentCreatePayload): Promise<EquipmentAsset> {
  const { data } = await indxHttpClient.post<ApiResponse<EquipmentAsset>>('/api/v1/indx/equipment', payload)
  return data.data
}

export async function getEquipmentApi(equipmentId: string, signal?: AbortSignal): Promise<EquipmentAsset> {
  const { data } = await indxHttpClient.get<ApiResponse<EquipmentAsset>>(`/api/v1/indx/equipment/${equipmentId}`, {
    signal,
  })
  return data.data
}

export async function transitionEquipmentApi(
  equipmentId: string,
  payload: EquipmentTransitionPayload
): Promise<EquipmentAsset> {
  const { data } = await indxHttpClient.post<ApiResponse<EquipmentAsset>>(
    `/api/v1/indx/equipment/${equipmentId}/transition`,
    payload
  )
  return data.data
}

// --- Domain 2: Industrial Telemetry & Anomaly Alerts ---

export async function listTelemetryRulesApi(params?: {
  metric_type?: string
  active_only?: boolean
  limit?: number
}): Promise<ListEnvelope<TelemetryRule>> {
  const { data } = await indxHttpClient.get<ApiResponse<ListEnvelope<TelemetryRule>>>('/api/v1/indx/telemetry/rules', {
    params,
  })
  return data.data
}

export async function createTelemetryRuleApi(payload: TelemetryRuleCreatePayload): Promise<TelemetryRule> {
  const { data } = await indxHttpClient.post<ApiResponse<TelemetryRule>>('/api/v1/indx/telemetry/rules', payload)
  return data.data
}

export async function ingestTelemetryApi(
  payload: TelemetryIngestPayload,
  idempotencyKey?: string
): Promise<TelemetryRecord> {
  const headers = idempotencyKey?.trim() ? { 'Idempotency-Key': idempotencyKey.trim() } : undefined
  const { data } = await indxHttpClient.post<ApiResponse<TelemetryRecord>>('/api/v1/indx/telemetry/ingest', payload, {
    headers,
  })
  return data.data
}

export async function listTelemetryRecordsApi(
  params?: {
    equipment_id?: string
    metric_type?: string
    anomaly_only?: boolean
    limit?: number
  },
  signal?: AbortSignal
): Promise<ListEnvelope<TelemetryRecord>> {
  const { data } = await indxHttpClient.get<ApiResponse<ListEnvelope<TelemetryRecord>>>('/api/v1/indx/telemetry', {
    params,
    signal,
  })
  return data.data
}

export async function listAlertsApi(params?: {
  status?: string
  severity?: string
  equipment_id?: string
  limit?: number
}): Promise<ListEnvelope<AnomalyAlert>> {
  const { data } = await indxHttpClient.get<ApiResponse<ListEnvelope<AnomalyAlert>>>('/api/v1/indx/alerts', {
    params,
  })
  return data.data
}

export async function acknowledgeAlertApi(alertId: string, payload: AlertActionPayload): Promise<AnomalyAlert> {
  const { data } = await indxHttpClient.post<ApiResponse<AnomalyAlert>>(
    `/api/v1/indx/alerts/${alertId}/acknowledge`,
    payload
  )
  return data.data
}

export async function resolveAlertApi(alertId: string, payload: AlertActionPayload): Promise<AnomalyAlert> {
  const { data } = await indxHttpClient.post<ApiResponse<AnomalyAlert>>(
    `/api/v1/indx/alerts/${alertId}/resolve`,
    payload
  )
  return data.data
}

// --- Domain 3: Predictive Maintenance Work Orders & Group Approval ---

export async function listWorkOrdersApi(params?: {
  status?: string
  equipment_id?: string
  limit?: number
}): Promise<ListEnvelope<MaintenanceWorkOrder>> {
  const { data } = await indxHttpClient.get<ApiResponse<ListEnvelope<MaintenanceWorkOrder>>>(
    '/api/v1/indx/work-orders',
    { params }
  )
  return data.data
}

export async function createWorkOrderApi(payload: WorkOrderCreatePayload): Promise<MaintenanceWorkOrder> {
  const { data } = await indxHttpClient.post<ApiResponse<MaintenanceWorkOrder>>('/api/v1/indx/work-orders', payload)
  return data.data
}

export async function getWorkOrderApi(workOrderId: string, signal?: AbortSignal): Promise<MaintenanceWorkOrder> {
  const { data } = await indxHttpClient.get<ApiResponse<MaintenanceWorkOrder>>(
    `/api/v1/indx/work-orders/${workOrderId}`,
    { signal }
  )
  return data.data
}

export async function addSparePartApi(
  workOrderId: string,
  payload: SparePartItemPayload
): Promise<MaintenanceWorkOrder> {
  const { data } = await indxHttpClient.post<ApiResponse<MaintenanceWorkOrder>>(
    `/api/v1/indx/work-orders/${workOrderId}/spare-parts`,
    payload
  )
  return data.data
}

export async function submitWorkOrderApi(workOrderId: string): Promise<MaintenanceWorkOrder> {
  const { data } = await indxHttpClient.post<ApiResponse<MaintenanceWorkOrder>>(
    `/api/v1/indx/work-orders/${workOrderId}/submit`
  )
  return data.data
}

export async function decideWorkOrderApprovalApi(
  workOrderId: string,
  payload: WorkOrderApprovalDecisionPayload
): Promise<MaintenanceWorkOrder> {
  const { data } = await indxHttpClient.post<ApiResponse<MaintenanceWorkOrder>>(
    `/api/v1/indx/work-orders/${workOrderId}/approval-decision`,
    payload
  )
  return data.data
}

export async function startWorkOrderApi(workOrderId: string): Promise<MaintenanceWorkOrder> {
  const { data } = await indxHttpClient.post<ApiResponse<MaintenanceWorkOrder>>(
    `/api/v1/indx/work-orders/${workOrderId}/start`
  )
  return data.data
}

export async function attachCompletionReceiptApi(
  workOrderId: string,
  payload: CompletionReceiptAttachPayload
): Promise<MaintenanceWorkOrder> {
  const { data } = await indxHttpClient.post<ApiResponse<MaintenanceWorkOrder>>(
    `/api/v1/indx/work-orders/${workOrderId}/attach-completion-receipt`,
    payload
  )
  return data.data
}

export async function closeWorkOrderApi(
  workOrderId: string,
  payload: WorkOrderClosePayload
): Promise<MaintenanceWorkOrder> {
  const { data } = await indxHttpClient.post<ApiResponse<MaintenanceWorkOrder>>(
    `/api/v1/indx/work-orders/${workOrderId}/close`,
    payload
  )
  return data.data
}

// --- Domain 4: AI Industrial Fault Root-Cause Diagnostics ---

export async function listAIDiagnosticsApi(params?: {
  target_type?: string
  severity?: string
  limit?: number
}): Promise<ListEnvelope<AIDiagnostic>> {
  const { data } = await indxHttpClient.get<ApiResponse<ListEnvelope<AIDiagnostic>>>('/api/v1/indx/ai-diagnostics', {
    params,
  })
  return data.data
}

export async function createAIDiagnosticApi(payload: AIDiagnosticCreatePayload): Promise<AIDiagnostic> {
  const { data } = await indxHttpClient.post<ApiResponse<AIDiagnostic>>('/api/v1/indx/ai-diagnostics', payload)
  return data.data
}
