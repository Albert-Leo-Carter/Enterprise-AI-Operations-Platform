import { dataClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  AssetCreatePayload,
  AssetUpdatePayload,
  AssetVersionRecord,
  ClassificationPolicyCreatePayload,
  ClassificationPolicyRecord,
  ConnectorCreatePayload,
  ConnectorRecord,
  CrossTenantSharePolicyCreatePayload,
  CrossTenantSharePolicyRecord,
  DataHealthReady,
  GovernanceAuditEventRecord,
  LineageAnalysisResult,
  LineageEdgeCreatePayload,
  LineageEdgeRecord,
  LineageNodeCreatePayload,
  LineageNodeRecord,
  MaskingPreviewPayload,
  MaskingPreviewResult,
  MaskingRuleCreatePayload,
  MaskingRuleRecord,
  MetadataAssetRecord,
  QualityProfileExecutePayload,
  QualityRuleCreatePayload,
  QualityRuleRecord,
  QualityRunLogRecord,
  ShareEvaluatePayload,
  ShareEvaluateResult,
  SyncExecutePayload,
  SyncJobRunRecord,
} from '@/types/dataPlatform'

export function generateDataIdempotencyKey(prefix = 'sync'): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export async function checkDataPlatformHealthApi(): Promise<DataHealthReady> {
  const { data } = await dataClient.get<DataHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

// ---------- 1. Data Integration (/api/v1/data/integrations/*) ----------
export async function listConnectorsApi(connectorType?: string): Promise<ConnectorRecord[]> {
  const { data } = await dataClient.get<ApiResponse<ConnectorRecord[]>>('/api/v1/data/integrations/connectors', {
    params: connectorType ? { connector_type: connectorType } : undefined,
  })
  return data.data
}

export async function getConnectorApi(connectorId: string): Promise<ConnectorRecord> {
  const { data } = await dataClient.get<ApiResponse<ConnectorRecord>>(
    `/api/v1/data/integrations/connectors/${encodeURIComponent(connectorId)}`
  )
  return data.data
}

export async function createConnectorApi(payload: ConnectorCreatePayload): Promise<ConnectorRecord> {
  const { data } = await dataClient.post<ApiResponse<ConnectorRecord>>(
    '/api/v1/data/integrations/connectors',
    payload
  )
  return data.data
}

export async function triggerConnectorSyncApi(
  connectorId: string,
  payload: SyncExecutePayload
): Promise<SyncJobRunRecord> {
  const idempotencyKey = payload.idempotency_key?.trim() || generateDataIdempotencyKey('sync')
  const { data } = await dataClient.post<ApiResponse<SyncJobRunRecord>>(
    `/api/v1/data/integrations/connectors/${encodeURIComponent(connectorId)}/sync`,
    {
      ...payload,
      idempotency_key: idempotencyKey,
    },
    {
      headers: {
        'Idempotency-Key': idempotencyKey,
      },
    }
  )
  return data.data
}

export async function listSyncRunsApi(connectorId?: string): Promise<SyncJobRunRecord[]> {
  const { data } = await dataClient.get<ApiResponse<SyncJobRunRecord[]>>('/api/v1/data/integrations/sync-runs', {
    params: connectorId ? { connector_id: connectorId } : undefined,
  })
  return data.data
}

// ---------- 2. Unified Metadata (/api/v1/data/metadata/*) ----------
export async function searchMetadataAssetsApi(params?: {
  keyword?: string
  domain?: string
  pii_level?: string
  business_owner?: string
}): Promise<MetadataAssetRecord[]> {
  const cleaned: Record<string, string> = {}
  if (params?.keyword?.trim()) cleaned.keyword = params.keyword.trim()
  if (params?.domain?.trim()) cleaned.domain = params.domain.trim()
  if (params?.pii_level?.trim()) cleaned.pii_level = params.pii_level.trim()
  if (params?.business_owner?.trim()) cleaned.business_owner = params.business_owner.trim()
  const { data } = await dataClient.get<ApiResponse<MetadataAssetRecord[]>>('/api/v1/data/metadata/assets', {
    params: Object.keys(cleaned).length > 0 ? cleaned : undefined,
  })
  return data.data
}

export async function getMetadataAssetApi(assetId: string): Promise<MetadataAssetRecord> {
  const { data } = await dataClient.get<ApiResponse<MetadataAssetRecord>>(
    `/api/v1/data/metadata/assets/${encodeURIComponent(assetId)}`
  )
  return data.data
}

export async function createMetadataAssetApi(payload: AssetCreatePayload): Promise<MetadataAssetRecord> {
  const { data } = await dataClient.post<ApiResponse<MetadataAssetRecord>>('/api/v1/data/metadata/assets', payload)
  return data.data
}

export async function updateMetadataAssetApi(
  assetId: string,
  payload: AssetUpdatePayload
): Promise<MetadataAssetRecord> {
  const { data } = await dataClient.put<ApiResponse<MetadataAssetRecord>>(
    `/api/v1/data/metadata/assets/${encodeURIComponent(assetId)}`,
    payload
  )
  return data.data
}

export async function listMetadataAssetVersionsApi(assetId: string): Promise<AssetVersionRecord[]> {
  const { data } = await dataClient.get<ApiResponse<AssetVersionRecord[]>>(
    `/api/v1/data/metadata/assets/${encodeURIComponent(assetId)}/versions`
  )
  return data.data
}

// ---------- 3. Data Governance (/api/v1/data/governance/*) ----------
export async function listClassificationPoliciesApi(): Promise<ClassificationPolicyRecord[]> {
  const { data } = await dataClient.get<ApiResponse<ClassificationPolicyRecord[]>>(
    '/api/v1/data/governance/classification-policies'
  )
  return data.data
}

export async function createClassificationPolicyApi(
  payload: ClassificationPolicyCreatePayload
): Promise<ClassificationPolicyRecord> {
  const { data } = await dataClient.post<ApiResponse<ClassificationPolicyRecord>>(
    '/api/v1/data/governance/classification-policies',
    payload
  )
  return data.data
}

export async function createMaskingRuleApi(payload: MaskingRuleCreatePayload): Promise<MaskingRuleRecord> {
  const { data } = await dataClient.post<ApiResponse<MaskingRuleRecord>>(
    '/api/v1/data/governance/masking-rules',
    payload
  )
  return data.data
}

export async function previewMaskingApi(payload: MaskingPreviewPayload): Promise<MaskingPreviewResult> {
  const { data } = await dataClient.post<ApiResponse<MaskingPreviewResult>>(
    '/api/v1/data/governance/masking/preview',
    payload
  )
  return data.data
}

export async function createSharePolicyApi(
  payload: CrossTenantSharePolicyCreatePayload
): Promise<CrossTenantSharePolicyRecord> {
  const { data } = await dataClient.post<ApiResponse<CrossTenantSharePolicyRecord>>(
    '/api/v1/data/governance/share-policies',
    payload
  )
  return data.data
}

export async function evaluateShareAccessApi(payload: ShareEvaluatePayload): Promise<ShareEvaluateResult> {
  const { data } = await dataClient.post<ApiResponse<ShareEvaluateResult>>(
    '/api/v1/data/governance/share-policies/evaluate',
    payload
  )
  return data.data
}

export async function listGovernanceAuditEventsApi(): Promise<GovernanceAuditEventRecord[]> {
  const { data } = await dataClient.get<ApiResponse<GovernanceAuditEventRecord[]>>(
    '/api/v1/data/governance/audit-events'
  )
  return data.data
}

// ---------- 4. Data Quality (/api/v1/data/quality/*) ----------
export async function listQualityRulesApi(assetQualifiedName?: string): Promise<QualityRuleRecord[]> {
  const { data } = await dataClient.get<ApiResponse<QualityRuleRecord[]>>('/api/v1/data/quality/rules', {
    params: assetQualifiedName?.trim() ? { asset_qualified_name: assetQualifiedName.trim() } : undefined,
  })
  return data.data
}

export async function createQualityRuleApi(payload: QualityRuleCreatePayload): Promise<QualityRuleRecord> {
  const { data } = await dataClient.post<ApiResponse<QualityRuleRecord>>('/api/v1/data/quality/rules', payload)
  return data.data
}

export async function executeQualityProfileApi(payload: QualityProfileExecutePayload): Promise<QualityRunLogRecord> {
  const { data } = await dataClient.post<ApiResponse<QualityRunLogRecord>>('/api/v1/data/quality/evaluate', payload)
  return data.data
}

export async function listQualityRunsApi(assetQualifiedName?: string): Promise<QualityRunLogRecord[]> {
  const { data } = await dataClient.get<ApiResponse<QualityRunLogRecord[]>>('/api/v1/data/quality/runs', {
    params: assetQualifiedName?.trim() ? { asset_qualified_name: assetQualifiedName.trim() } : undefined,
  })
  return data.data
}

// ---------- 5. Data Lineage (/api/v1/data/lineage/*) ----------
export async function registerLineageNodeApi(payload: LineageNodeCreatePayload): Promise<LineageNodeRecord> {
  const { data } = await dataClient.post<ApiResponse<LineageNodeRecord>>('/api/v1/data/lineage/nodes', payload)
  return data.data
}

export async function registerLineageEdgeApi(payload: LineageEdgeCreatePayload): Promise<LineageEdgeRecord> {
  const { data } = await dataClient.post<ApiResponse<LineageEdgeRecord>>('/api/v1/data/lineage/edges', payload)
  return data.data
}

export async function queryLineageImpactApi(nodeId: string, maxDepth = 10): Promise<LineageAnalysisResult> {
  const { data } = await dataClient.get<ApiResponse<LineageAnalysisResult>>(
    `/api/v1/data/lineage/nodes/${encodeURIComponent(nodeId)}/impact`,
    { params: { max_depth: maxDepth } }
  )
  return data.data
}

export async function queryLineageProvenanceApi(nodeId: string, maxDepth = 10): Promise<LineageAnalysisResult> {
  const { data } = await dataClient.get<ApiResponse<LineageAnalysisResult>>(
    `/api/v1/data/lineage/nodes/${encodeURIComponent(nodeId)}/provenance`,
    { params: { max_depth: maxDepth } }
  )
  return data.data
}
