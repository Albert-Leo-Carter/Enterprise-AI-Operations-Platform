import { scxHttpClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  AlertScanResult,
  HealthReadyStatus,
  InventoryAlertItem,
  InventoryBalanceItem,
  InventoryLedgerItem,
  InventoryMovementPayload,
  InventoryMovementResult,
  InventoryThresholdPayload,
  PurchaseOrderApprovalPayload,
  PurchaseOrderCreatePayload,
  PurchaseOrderItem,
  PurchaseOrderListData,
  ReceiptCreatePayload,
  ReceiptItem,
  RiskAssessmentCreatePayload,
  RiskAssessmentItem,
  SupplierCreatePayload,
  SupplierItem,
  SupplierQualificationPayload,
  SupplierStatusTransitionPayload,
  WarehouseCreatePayload,
  WarehouseItem,
} from '@/types/scx'

// Health readiness
export async function checkScxHealthReadyApi(): Promise<HealthReadyStatus> {
  const { data } = await scxHttpClient.get<HealthReadyStatus>('/health/ready')
  return data
}

// Domain 1: Suppliers
export async function listSuppliersApi(params?: {
  status?: string
  risk_tier?: string
  limit?: number
}): Promise<SupplierItem[]> {
  const { data } = await scxHttpClient.get<ApiResponse<SupplierItem[]>>('/api/v1/scx/suppliers', { params })
  return data.data
}

export async function getSupplierApi(supplierId: string, signal?: AbortSignal): Promise<SupplierItem> {
  const { data } = await scxHttpClient.get<ApiResponse<SupplierItem>>(`/api/v1/scx/suppliers/${supplierId}`, {
    signal,
  })
  return data.data
}

export async function createSupplierApi(payload: SupplierCreatePayload): Promise<SupplierItem> {
  const { data } = await scxHttpClient.post<ApiResponse<SupplierItem>>('/api/v1/scx/suppliers', payload)
  return data.data
}

export async function updateSupplierQualificationApi(
  supplierId: string,
  payload: SupplierQualificationPayload
): Promise<SupplierItem> {
  const { data } = await scxHttpClient.patch<ApiResponse<SupplierItem>>(
    `/api/v1/scx/suppliers/${supplierId}/qualification`,
    payload
  )
  return data.data
}

export async function transitionSupplierStatusApi(
  supplierId: string,
  payload: SupplierStatusTransitionPayload
): Promise<SupplierItem> {
  const { data } = await scxHttpClient.post<ApiResponse<SupplierItem>>(
    `/api/v1/scx/suppliers/${supplierId}/status`,
    payload
  )
  return data.data
}

// Domain 2: Purchase Orders & 3-Way Match Receipts
export async function listPurchaseOrdersApi(params?: {
  status?: string
  currency?: string
  limit?: number
}): Promise<PurchaseOrderListData> {
  const { data } = await scxHttpClient.get<ApiResponse<PurchaseOrderListData>>('/api/v1/scx/purchase-orders', {
    params,
  })
  return data.data
}

export async function getPurchaseOrderApi(poId: string, signal?: AbortSignal): Promise<PurchaseOrderItem> {
  const { data } = await scxHttpClient.get<ApiResponse<PurchaseOrderItem>>(`/api/v1/scx/purchase-orders/${poId}`, {
    signal,
  })
  return data.data
}

export async function createPurchaseOrderApi(
  payload: PurchaseOrderCreatePayload,
  idempotencyKey?: string
): Promise<PurchaseOrderItem> {
  const headers = idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined
  const { data } = await scxHttpClient.post<ApiResponse<PurchaseOrderItem>>(
    '/api/v1/scx/purchase-orders',
    payload,
    { headers }
  )
  return data.data
}

export async function submitPurchaseOrderApi(poId: string): Promise<PurchaseOrderItem> {
  const { data } = await scxHttpClient.post<ApiResponse<PurchaseOrderItem>>(
    `/api/v1/scx/purchase-orders/${poId}/submit`
  )
  return data.data
}

export async function decidePurchaseOrderApprovalApi(
  poId: string,
  payload: PurchaseOrderApprovalPayload
): Promise<PurchaseOrderItem> {
  const { data } = await scxHttpClient.post<ApiResponse<PurchaseOrderItem>>(
    `/api/v1/scx/purchase-orders/${poId}/approval-decision`,
    payload
  )
  return data.data
}

export async function listReceiptsApi(params?: {
  po_id?: string
  match_status?: string
}): Promise<ReceiptItem[]> {
  const { data } = await scxHttpClient.get<ApiResponse<ReceiptItem[]>>('/api/v1/scx/receipts', { params })
  return data.data
}

export async function createReceiptApi(payload: ReceiptCreatePayload): Promise<ReceiptItem> {
  const { data } = await scxHttpClient.post<ApiResponse<ReceiptItem>>('/api/v1/scx/receipts', payload)
  return data.data
}

// Domain 3: Multi-Warehouse Inventory & Alerts
export async function listWarehousesApi(): Promise<WarehouseItem[]> {
  const { data } = await scxHttpClient.get<ApiResponse<WarehouseItem[]>>('/api/v1/scx/inventory/warehouses')
  return data.data
}

export async function createWarehouseApi(payload: WarehouseCreatePayload): Promise<WarehouseItem> {
  const { data } = await scxHttpClient.post<ApiResponse<WarehouseItem>>('/api/v1/scx/inventory/warehouses', payload)
  return data.data
}

export async function listInventoryBalancesApi(params?: {
  warehouse_code?: string
  sku_code?: string
}): Promise<InventoryBalanceItem[]> {
  const { data } = await scxHttpClient.get<ApiResponse<InventoryBalanceItem[]>>('/api/v1/scx/inventory', { params })
  return data.data
}

export async function upsertInventoryThresholdApi(
  payload: InventoryThresholdPayload
): Promise<InventoryBalanceItem> {
  const { data } = await scxHttpClient.post<ApiResponse<InventoryBalanceItem>>(
    '/api/v1/scx/inventory/thresholds',
    payload
  )
  return data.data
}

export async function executeInventoryMovementApi(
  payload: InventoryMovementPayload,
  idempotencyKey?: string
): Promise<InventoryMovementResult> {
  const headers = idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined
  const { data } = await scxHttpClient.post<ApiResponse<InventoryMovementResult>>(
    '/api/v1/scx/inventory/movements',
    payload,
    { headers }
  )
  return data.data
}

export async function listInventoryLedgerApi(
  params?: {
    warehouse_code?: string
    sku_code?: string
    limit?: number
  },
  signal?: AbortSignal
): Promise<InventoryLedgerItem[]> {
  const { data } = await scxHttpClient.get<ApiResponse<InventoryLedgerItem[]>>('/api/v1/scx/inventory/ledger', {
    params,
    signal,
  })
  return data.data
}

export async function scanInventoryAlertsApi(payload: {
  warehouse_code?: string | null
  slow_moving_days?: number | null
}): Promise<AlertScanResult> {
  const { data } = await scxHttpClient.post<ApiResponse<AlertScanResult>>('/api/v1/scx/alerts/scan', payload)
  return data.data
}

export async function listAlertsApi(params?: {
  status?: string
  alert_type?: string
}): Promise<InventoryAlertItem[]> {
  const { data } = await scxHttpClient.get<ApiResponse<InventoryAlertItem[]>>('/api/v1/scx/alerts', { params })
  return data.data
}

export async function updateAlertStatusApi(
  alertId: string,
  status: 'ACKNOWLEDGED' | 'RESOLVED'
): Promise<InventoryAlertItem> {
  const { data } = await scxHttpClient.patch<ApiResponse<InventoryAlertItem>>(`/api/v1/scx/alerts/${alertId}`, {
    status,
  })
  return data.data
}

// Domain 4: Supply Chain Risk & AI Attribution
export async function listRiskAssessmentsApi(params?: {
  target_type?: string
  severity?: string
  limit?: number
}): Promise<RiskAssessmentItem[]> {
  const { data } = await scxHttpClient.get<ApiResponse<RiskAssessmentItem[]>>('/api/v1/scx/risk-assessments', {
    params,
  })
  return data.data
}

export async function createRiskAssessmentApi(
  payload: RiskAssessmentCreatePayload
): Promise<RiskAssessmentItem> {
  const { data } = await scxHttpClient.post<ApiResponse<RiskAssessmentItem>>('/api/v1/scx/risk-assessments', payload)
  return data.data
}
