import { apiClient } from './client'
import type {
  ApiResponse,
  CarryoverSummary,
  CrossPeriodCarryover,
  PaginatedData,
} from '@/types/api'

export async function listCarryoversApi(params?: {
  status?: string
  rule_id?: string
  business_key?: string
  overdue_only?: boolean
  page?: number
  page_size?: number
}): Promise<PaginatedData<CrossPeriodCarryover>> {
  const { data } = await apiClient.get<ApiResponse<PaginatedData<CrossPeriodCarryover>>>('/carryovers', {
    params,
  })
  return data.data
}

export async function getCarryoverSummaryApi(): Promise<CarryoverSummary> {
  const { data } = await apiClient.get<ApiResponse<CarryoverSummary>>('/carryovers/summary')
  return data.data
}

export async function reopenCarryoverApi(
  carryoverId: string,
  reason: string
): Promise<CrossPeriodCarryover> {
  const { data } = await apiClient.post<ApiResponse<CrossPeriodCarryover>>(
    `/carryovers/${carryoverId}/reopen`,
    { reason }
  )
  return data.data
}
