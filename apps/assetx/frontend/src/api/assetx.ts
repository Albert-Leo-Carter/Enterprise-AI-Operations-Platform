import { assetxHttpClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  AIInsight,
  AIInsightCreatePayload,
  ApprovalDecisionPayload,
  AssetAssignPayload,
  AssetAssignment,
  AssetCreatePayload,
  AssetDisposal,
  AssetTransfer,
  AssetTransitionPayload,
  DepreciationEntry,
  DepreciationRunPayload,
  DepreciationRunResult,
  DisposalCreatePayload,
  EnterpriseAsset,
  HealthReadyPayload,
  InventoryCount,
  InventoryCountCreatePayload,
  OrderCompletePayload,
  ReceiptAttachPayload,
  TransferCreatePayload,
} from '@/types/assetx'

// ---------- Health ----------
export async function checkAssetXHealthReadyApi(): Promise<HealthReadyPayload> {
  const { data } = await assetxHttpClient.get<HealthReadyPayload>('/health/ready')
  return data
}

// ---------- Domain 1: Fixed & Intangible Assets ----------
export async function listAssetsApi(params?: {
  status?: string
  asset_type?: string
  department_code?: string
  currency?: string
  limit?: number
}): Promise<EnterpriseAsset[]> {
  const { data } = await assetxHttpClient.get<ApiResponse<EnterpriseAsset[]>>('/api/v1/assetx/assets', {
    params,
  })
  return data.data
}

export async function getAssetApi(assetId: string, signal?: AbortSignal): Promise<EnterpriseAsset> {
  const { data } = await assetxHttpClient.get<ApiResponse<EnterpriseAsset>>(`/api/v1/assetx/assets/${assetId}`, {
    signal,
  })
  return data.data
}

export async function createAssetApi(payload: AssetCreatePayload): Promise<EnterpriseAsset> {
  const { data } = await assetxHttpClient.post<ApiResponse<EnterpriseAsset>>('/api/v1/assetx/assets', payload)
  return data.data
}

export async function transitionAssetApi(
  assetId: string,
  payload: AssetTransitionPayload
): Promise<EnterpriseAsset> {
  const { data } = await assetxHttpClient.post<ApiResponse<EnterpriseAsset>>(
    `/api/v1/assetx/assets/${assetId}/transition`,
    payload
  )
  return data.data
}

export async function assignAssetApi(assetId: string, payload: AssetAssignPayload): Promise<AssetAssignment> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetAssignment>>(
    `/api/v1/assetx/assets/${assetId}/assign`,
    payload
  )
  return data.data
}

export async function listAssetAssignmentsApi(
  assetId: string,
  signal?: AbortSignal
): Promise<AssetAssignment[]> {
  const { data } = await assetxHttpClient.get<ApiResponse<AssetAssignment[]>>(
    `/api/v1/assetx/assets/${assetId}/assignments`,
    { signal }
  )
  return data.data
}

// ---------- Domain 2: Deterministic Depreciation Engine ----------
export async function runDepreciationApi(
  payload: DepreciationRunPayload,
  idempotencyKey?: string
): Promise<DepreciationRunResult> {
  const headers: Record<string, string> = {}
  if (idempotencyKey && idempotencyKey.trim()) {
    headers['Idempotency-Key'] = idempotencyKey.trim()
  }
  const { data } = await assetxHttpClient.post<ApiResponse<DepreciationRunResult>>(
    '/api/v1/assetx/depreciation/run',
    payload,
    { headers }
  )
  return data.data
}

export async function listDepreciationEntriesApi(
  params?: { fiscal_period?: string; currency?: string; limit?: number },
  signal?: AbortSignal
): Promise<DepreciationEntry[]> {
  const { data } = await assetxHttpClient.get<ApiResponse<DepreciationEntry[]>>(
    '/api/v1/assetx/depreciation/entries',
    { params, signal }
  )
  return data.data
}

// ---------- Domain 3A: Cross-Department Transfers ----------
export async function listTransfersApi(params?: {
  status?: string
  limit?: number
}): Promise<AssetTransfer[]> {
  const { data } = await assetxHttpClient.get<ApiResponse<AssetTransfer[]>>('/api/v1/assetx/transfers', {
    params,
  })
  return data.data
}

export async function getTransferApi(transferId: string, signal?: AbortSignal): Promise<AssetTransfer> {
  const { data } = await assetxHttpClient.get<ApiResponse<AssetTransfer>>(
    `/api/v1/assetx/transfers/${transferId}`,
    { signal }
  )
  return data.data
}

export async function createTransferApi(payload: TransferCreatePayload): Promise<AssetTransfer> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetTransfer>>('/api/v1/assetx/transfers', payload)
  return data.data
}

export async function submitTransferApi(transferId: string): Promise<AssetTransfer> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetTransfer>>(
    `/api/v1/assetx/transfers/${transferId}/submit`,
    {}
  )
  return data.data
}

export async function decideTransferApprovalApi(
  transferId: string,
  payload: ApprovalDecisionPayload
): Promise<AssetTransfer> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetTransfer>>(
    `/api/v1/assetx/transfers/${transferId}/approval-decision`,
    payload
  )
  return data.data
}

export async function attachTransferReceiptApi(
  transferId: string,
  payload: ReceiptAttachPayload
): Promise<AssetTransfer> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetTransfer>>(
    `/api/v1/assetx/transfers/${transferId}/handover-receipt`,
    payload
  )
  return data.data
}

export async function completeTransferApi(
  transferId: string,
  payload: OrderCompletePayload
): Promise<AssetTransfer> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetTransfer>>(
    `/api/v1/assetx/transfers/${transferId}/complete`,
    payload
  )
  return data.data
}

// ---------- Domain 3B: Asset Disposals ----------
export async function listDisposalsApi(params?: {
  status?: string
  limit?: number
}): Promise<AssetDisposal[]> {
  const { data } = await assetxHttpClient.get<ApiResponse<AssetDisposal[]>>('/api/v1/assetx/disposals', {
    params,
  })
  return data.data
}

export async function getDisposalApi(disposalId: string, signal?: AbortSignal): Promise<AssetDisposal> {
  const { data } = await assetxHttpClient.get<ApiResponse<AssetDisposal>>(
    `/api/v1/assetx/disposals/${disposalId}`,
    { signal }
  )
  return data.data
}

export async function createDisposalApi(payload: DisposalCreatePayload): Promise<AssetDisposal> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetDisposal>>('/api/v1/assetx/disposals', payload)
  return data.data
}

export async function submitDisposalApi(disposalId: string): Promise<AssetDisposal> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetDisposal>>(
    `/api/v1/assetx/disposals/${disposalId}/submit`,
    {}
  )
  return data.data
}

export async function decideDisposalApprovalApi(
  disposalId: string,
  payload: ApprovalDecisionPayload
): Promise<AssetDisposal> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetDisposal>>(
    `/api/v1/assetx/disposals/${disposalId}/approval-decision`,
    payload
  )
  return data.data
}

export async function attachDisposalReceiptApi(
  disposalId: string,
  payload: ReceiptAttachPayload
): Promise<AssetDisposal> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetDisposal>>(
    `/api/v1/assetx/disposals/${disposalId}/disposal-receipt`,
    payload
  )
  return data.data
}

export async function completeDisposalApi(
  disposalId: string,
  payload: OrderCompletePayload
): Promise<AssetDisposal> {
  const { data } = await assetxHttpClient.post<ApiResponse<AssetDisposal>>(
    `/api/v1/assetx/disposals/${disposalId}/complete`,
    payload
  )
  return data.data
}

// ---------- Domain 4A: Physical Inventory Counts ----------
export async function listInventoriesApi(params?: {
  fiscal_period?: string
  discrepancy_type?: string
  limit?: number
}): Promise<InventoryCount[]> {
  const { data } = await assetxHttpClient.get<ApiResponse<InventoryCount[]>>('/api/v1/assetx/inventories', {
    params,
  })
  return data.data
}

export async function createInventoryApi(payload: InventoryCountCreatePayload): Promise<InventoryCount> {
  const { data } = await assetxHttpClient.post<ApiResponse<InventoryCount>>(
    '/api/v1/assetx/inventories',
    payload
  )
  return data.data
}

export async function reconcileInventoryApi(countId: string): Promise<InventoryCount> {
  const { data } = await assetxHttpClient.post<ApiResponse<InventoryCount>>(
    `/api/v1/assetx/inventories/${countId}/reconcile`,
    {}
  )
  return data.data
}

// ---------- Domain 4B: AI Utilization & Residual Value Insights ----------
export async function listAIInsightsApi(params?: {
  target_type?: string
  utilization_rating?: string
  limit?: number
}): Promise<AIInsight[]> {
  const { data } = await assetxHttpClient.get<ApiResponse<AIInsight[]>>('/api/v1/assetx/ai-insights', {
    params,
  })
  return data.data
}

export async function createAIInsightApi(payload: AIInsightCreatePayload): Promise<AIInsight> {
  const { data } = await assetxHttpClient.post<ApiResponse<AIInsight>>('/api/v1/assetx/ai-insights', payload)
  return data.data
}
