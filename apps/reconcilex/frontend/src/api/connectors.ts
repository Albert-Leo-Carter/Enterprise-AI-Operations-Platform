import {
  apiClient,
  clearScopedIdempotencyKey,
  getOrCreateScopedIdempotencyKey,
} from './client'
import type {
  ApiResponse,
  ConnectorRun,
  ConnectorTestResult,
  DataConnector,
  PaginatedData,
} from '@/types/api'

export async function listConnectorsApi(includeInactive = false): Promise<DataConnector[]> {
  const { data } = await apiClient.get<ApiResponse<DataConnector[]>>('/connectors', {
    params: includeInactive ? { include_inactive: true } : undefined,
  })
  return data.data
}

export async function createConnectorApi(payload: {
  data_source_id: string
  mapping_template_id: string
  name: string
  connector_type: 'SFTP' | 'HTTP_API' | 'WEBHOOK'
  config_json: Record<string, unknown>
  credentials: Record<string, unknown>
  schedule_cron?: string | null
  schedule_enabled: boolean
}): Promise<DataConnector> {
  const { data } = await apiClient.post<ApiResponse<DataConnector>>('/connectors', payload)
  return data.data
}

export async function updateConnectorApi(
  connectorId: string,
  payload: {
    name?: string
    mapping_template_id?: string
    config_json?: Record<string, unknown>
    credentials?: Record<string, unknown>
    rotate_webhook_secret?: boolean
    schedule_cron?: string | null
    schedule_enabled?: boolean
    is_active?: boolean
  }
): Promise<DataConnector> {
  const { data } = await apiClient.patch<ApiResponse<DataConnector>>(
    `/connectors/${connectorId}`,
    payload
  )
  return data.data
}

export async function testConnectorApi(connectorId: string): Promise<ConnectorTestResult> {
  const { data } = await apiClient.post<ApiResponse<ConnectorTestResult>>(
    `/connectors/${connectorId}/test`
  )
  return data.data
}

export async function triggerConnectorApi(
  connectorId: string,
  payload?: {
    business_date_start?: string
    business_date_end?: string
    resume_from_run_id?: string
    idempotencyKey?: string
  }
): Promise<ConnectorRun> {
  const { idempotencyKey, ...body } = payload ?? {}
  const scopeKey = `connector_trigger:${connectorId}:${body.business_date_start ?? ''}:${body.business_date_end ?? ''}:${body.resume_from_run_id ?? ''}`
  const idemKey = idempotencyKey || getOrCreateScopedIdempotencyKey(scopeKey)
  const { data } = await apiClient.post<ApiResponse<ConnectorRun>>(
    `/connectors/${connectorId}/trigger`,
    body,
    { headers: { 'Idempotency-Key': idemKey } }
  )
  clearScopedIdempotencyKey(scopeKey)
  return data.data
}

export async function listConnectorRunsApi(
  connectorId: string,
  params?: { page?: number; page_size?: number }
): Promise<PaginatedData<ConnectorRun>> {
  const { data } = await apiClient.get<ApiResponse<PaginatedData<ConnectorRun>>>(
    `/connectors/${connectorId}/runs`,
    { params }
  )
  return data.data
}
