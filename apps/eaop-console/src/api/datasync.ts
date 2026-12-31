import { datasyncClient } from './client'
import type {
  DataSyncBatchLog,
  DataSyncConnector,
  DataSyncHealthReady,
  DataSyncPipeline,
  DataSyncRun,
  DataSyncRunDetailResponse,
  DataSyncTriggerRunPayload,
} from '@/types/datasync'

export function generateDataSyncIdempotencyKey(prefix = 'ds-run'): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export async function checkDataSyncHealthApi(): Promise<DataSyncHealthReady> {
  const { data } = await datasyncClient.get<DataSyncHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

export async function listDataSyncConnectorsApi(): Promise<DataSyncConnector[]> {
  const { data } = await datasyncClient.get<{ items: DataSyncConnector[]; count: number }>(
    '/api/v1/datasync/connectors'
  )
  return Array.isArray(data?.items) ? data.items : []
}

export async function testDataSyncConnectorApi(connectorId: string): Promise<{
  connector_id: string
  protocol: string
  status: string
}> {
  const { data } = await datasyncClient.post<{
    connector_id: string
    protocol: string
    status: string
  }>(`/api/v1/datasync/connectors/${encodeURIComponent(connectorId)}/test`)
  return data
}

export async function listDataSyncPipelinesApi(): Promise<DataSyncPipeline[]> {
  const { data } = await datasyncClient.get<{ items: DataSyncPipeline[]; count: number }>(
    '/api/v1/datasync/pipelines'
  )
  return Array.isArray(data?.items) ? data.items : []
}

export async function triggerDataSyncPipelineRunApi(
  pipelineId: string,
  payload?: DataSyncTriggerRunPayload
): Promise<DataSyncRun> {
  const idempotencyKey = payload?.idempotency_key?.trim() || generateDataSyncIdempotencyKey('ds-run')
  const { data } = await datasyncClient.post<DataSyncRun>(
    `/api/v1/datasync/pipelines/${encodeURIComponent(pipelineId)}/runs`,
    {
      pipeline_id: pipelineId,
      idempotency_key: idempotencyKey,
      resume_from_checkpoint: payload?.resume_from_checkpoint?.trim() || undefined,
      max_payload_bytes_override: payload?.max_payload_bytes_override,
    },
    {
      headers: {
        'Idempotency-Key': idempotencyKey,
      },
    }
  )
  return data
}

export async function listDataSyncRunsApi(pipelineId?: string): Promise<DataSyncRun[]> {
  const { data } = await datasyncClient.get<{ items: DataSyncRun[]; count: number }>(
    '/api/v1/datasync/sync-runs',
    {
      params: pipelineId?.trim() ? { pipeline_id: pipelineId.trim() } : undefined,
    }
  )
  return Array.isArray(data?.items) ? data.items : []
}

export async function getDataSyncRunDetailApi(runId: string): Promise<DataSyncRunDetailResponse> {
  const { data } = await datasyncClient.get<{
    run: DataSyncRun
    batches: DataSyncBatchLog[]
  }>(`/api/v1/datasync/sync-runs/${encodeURIComponent(runId)}`)
  return {
    run: data.run,
    batches: Array.isArray(data.batches) ? data.batches : [],
  }
}
