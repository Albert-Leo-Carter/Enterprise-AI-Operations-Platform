export type DataSyncProtocol = 'HTTP_REST' | 'SFTP' | 'WEBHOOK_STREAM' | 'MOCK'
export type DataSyncRunStatus = 'RUNNING' | 'SUCCEEDED' | 'FAILED' | 'PAYLOAD_TOO_LARGE' | 'TIMED_OUT'

export interface DataSyncHealthReady {
  status: string
  service: string
  checks?: Record<string, string>
}

export interface DataSyncConnector {
  id: string
  tenant_id: string
  name: string
  protocol: DataSyncProtocol
  endpoint: string
  host_key_fingerprint_sha256?: string
  has_credentials: boolean
  config: Record<string, unknown>
  enabled: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface DataSyncPipeline {
  id: string
  tenant_id: string
  name: string
  source_connector_id: string
  target_connector_id?: string | null
  max_concurrency: number
  channel_buffer_size: number
  batch_size: number
  max_payload_bytes: number
  timeout_seconds: number
  checkpoint_field: string
  checkpoint_cursor: string
  decimal_fields: string[]
  enabled: boolean
  created_by: string
  created_at: string
  updated_at: string
}

export interface DataSyncRun {
  id: string
  tenant_id: string
  pipeline_id: string
  idempotency_key: string
  payload_hash: string
  status: DataSyncRunStatus
  start_cursor: string
  end_cursor: string
  records_processed: number
  bytes_processed: number
  batches_completed: number
  decimal_checksum: string
  error_code?: string
  error_message?: string
  triggered_by: string
  trace_id: string
  started_at: string
  finished_at?: string | null
}

export interface DataSyncBatchLog {
  id: string
  tenant_id: string
  run_id: string
  pipeline_id: string
  batch_seq: number
  records_in_batch: number
  bytes_in_batch: number
  checkpoint_cursor: string
  decimal_sum: string
  status: string
  trace_id: string
  created_at: string
}

export interface DataSyncTriggerRunPayload {
  idempotency_key?: string
  resume_from_checkpoint?: string
  max_payload_bytes_override?: number
}

export interface DataSyncRunDetailResponse {
  run: DataSyncRun
  batches: DataSyncBatchLog[]
}
