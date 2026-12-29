import {
  apiClient,
  clearScopedIdempotencyKey,
  getOrCreateScopedIdempotencyKey,
} from './client'
import type {
  AnalyticsOverview,
  ApiResponse,
  AuditLogItem,
  DataSource,
  ImportBatch,
  ImportRowError,
  MappingPreviewResponse,
  MappingTemplate,
  PaginatedData,
  StandardizedTransaction,
} from '@/types/api'

export async function listDataSourcesApi(includeInactive = false): Promise<DataSource[]> {
  const { data } = await apiClient.get<ApiResponse<DataSource[]>>('/data-sources', {
    params: includeInactive ? { include_inactive: true } : undefined,
  })
  return data.data
}

export async function createDataSourceApi(payload: {
  code: string
  name: string
  system_type: 'ORDER' | 'PAYMENT' | 'ERP'
  ingest_mode?: 'FILE' | 'API' | 'SFTP'
  timezone: string
  default_currency: string
}): Promise<DataSource> {
  const { data } = await apiClient.post<ApiResponse<DataSource>>('/data-sources', payload)
  return data.data
}

export async function updateDataSourceApi(
  sourceId: string,
  payload: {
    name?: string
    ingest_mode?: 'FILE' | 'API' | 'SFTP'
    timezone?: string
    default_currency?: string
    is_active?: boolean
  }
): Promise<DataSource> {
  const { data } = await apiClient.patch<ApiResponse<DataSource>>(`/data-sources/${sourceId}`, payload)
  return data.data
}

export async function listMappingTemplatesApi(
  dataSourceId?: string,
  includeInactive = false
): Promise<MappingTemplate[]> {
  const params: Record<string, unknown> = {}
  if (dataSourceId) params.data_source_id = dataSourceId
  if (includeInactive) params.include_inactive = true
  const { data } = await apiClient.get<ApiResponse<MappingTemplate[]>>('/mapping-templates', {
    params: Object.keys(params).length > 0 ? params : undefined,
  })
  return data.data
}

export async function updateMappingTemplateApi(
  templateId: string,
  payload: { name?: string; is_active?: boolean }
): Promise<MappingTemplate> {
  const { data } = await apiClient.patch<ApiResponse<MappingTemplate>>(
    `/mapping-templates/${templateId}`,
    payload
  )
  return data.data
}

export async function getAnalyticsOverviewApi(days = 30): Promise<AnalyticsOverview> {
  const { data } = await apiClient.get<ApiResponse<AnalyticsOverview>>('/analytics/overview', {
    params: { days },
  })
  return data.data
}

export async function createMappingTemplateApi(payload: {
  data_source_id: string
  name: string
  file_format: 'CSV' | 'XLSX' | 'JSON'
  header_row_index: number
  column_mappings: Record<string, string>
  status_mappings: Record<string, string>
  sign_rules: Record<string, unknown>
}): Promise<MappingTemplate> {
  const { data } = await apiClient.post<ApiResponse<MappingTemplate>>('/mapping-templates', payload)
  return data.data
}

export async function previewMappingApi(templateId: string, file: File): Promise<MappingPreviewResponse> {
  const form = new FormData()
  form.append('file', file)
  const { data } = await apiClient.post<ApiResponse<MappingPreviewResponse>>(
    `/mapping-templates/${templateId}/preview`,
    form
  )
  return data.data
}

export async function listImportBatchesApi(
  dataSourceId?: string,
  limit?: number
): Promise<ImportBatch[]> {
  const params: Record<string, unknown> = {}
  if (dataSourceId) params.data_source_id = dataSourceId
  if (limit) params.limit = limit
  const { data } = await apiClient.get<ApiResponse<ImportBatch[]>>('/imports', {
    params: Object.keys(params).length > 0 ? params : undefined,
  })
  return data.data
}

export async function uploadImportBatchApi(payload: {
  data_source_id: string
  mapping_template_id: string
  business_date_start: string
  business_date_end: string
  import_mode: 'NORMAL' | 'FORCE_REIMPORT'
  file: File
  idempotencyKey?: string
}): Promise<ImportBatch> {
  const form = new FormData()
  form.append('data_source_id', payload.data_source_id)
  form.append('mapping_template_id', payload.mapping_template_id)
  form.append('business_date_start', payload.business_date_start)
  form.append('business_date_end', payload.business_date_end)
  form.append('import_mode', payload.import_mode)
  form.append('file', payload.file)

  const scopeKey = `import:${payload.data_source_id}:${payload.mapping_template_id}:${payload.business_date_start}:${payload.business_date_end}:${payload.import_mode}:${payload.file.name}:${payload.file.size}:${payload.file.lastModified}`
  const idemKey = payload.idempotencyKey || getOrCreateScopedIdempotencyKey(scopeKey)
  const { data } = await apiClient.post<ApiResponse<ImportBatch>>('/imports/upload', form, {
    headers: { 'Idempotency-Key': idemKey },
  })
  clearScopedIdempotencyKey(scopeKey)
  return data.data
}

export async function listBatchTransactionsApi(
  batchId: string,
  params?: { duplicate_only?: boolean; page?: number; page_size?: number }
): Promise<PaginatedData<StandardizedTransaction>> {
  const { data } = await apiClient.get<ApiResponse<PaginatedData<StandardizedTransaction>>>(
    `/imports/${batchId}/transactions`,
    { params }
  )
  return data.data
}

export async function listBatchErrorsApi(
  batchId: string,
  params?: { page?: number; page_size?: number }
): Promise<PaginatedData<ImportRowError>> {
  const { data } = await apiClient.get<ApiResponse<PaginatedData<ImportRowError>>>(
    `/imports/${batchId}/errors`,
    { params }
  )
  return data.data
}

export async function listAuditLogsApi(params?: {
  action?: string
  actor_type?: string
  resource_type?: string
  search?: string
  page?: number
  page_size?: number
}): Promise<PaginatedData<AuditLogItem>> {
  const { data } = await apiClient.get<ApiResponse<PaginatedData<AuditLogItem>>>('/audit-logs', {
    params,
  })
  return data.data
}
