import { apiClient } from './client'
import type {
  ApiResponse,
  ColdArchiveListResponse,
  ColdArchiveRunResponse,
  ColdArchiveVerifyResponse,
  OpsHealthSnapshot,
} from '@/types/api'

export async function getOpsHealthApi(): Promise<OpsHealthSnapshot> {
  const { data } = await apiClient.get<ApiResponse<OpsHealthSnapshot>>('/archives/ops-health')
  return data.data
}

export async function listColdArchivesApi(params?: {
  status?: string
  limit?: number
  offset?: number
}): Promise<ColdArchiveListResponse> {
  const { data } = await apiClient.get<ApiResponse<ColdArchiveListResponse>>('/archives', {
    params,
  })
  return data.data
}

export async function runColdArchiveApi(payload: {
  batch_id?: string | null
  retention_days?: number | null
  dry_run?: boolean
  prune_hot_files?: boolean | null
  limit?: number
}): Promise<ColdArchiveRunResponse> {
  const { data } = await apiClient.post<ApiResponse<ColdArchiveRunResponse>>(
    '/archives/run',
    payload
  )
  return data.data
}

export async function verifyColdArchiveApi(archiveId: string): Promise<ColdArchiveVerifyResponse> {
  const { data } = await apiClient.post<ApiResponse<ColdArchiveVerifyResponse>>(
    `/archives/${archiveId}/verify`
  )
  return data.data
}
