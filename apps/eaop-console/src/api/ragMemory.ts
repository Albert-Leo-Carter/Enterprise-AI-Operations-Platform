import { ragClient } from './client'
import type { ApiResponse } from '@/types/iam'
import type {
  DocumentChunkRecord,
  DocumentIngestPayload,
  KnowledgeBaseCreatePayload,
  KnowledgeBaseRecord,
  KnowledgeBaseUpdatePayload,
  KnowledgeDocumentRecord,
  MemoryAuditRecord,
  MemoryCleanupResult,
  MemoryErasePayload,
  MemoryEraseResult,
  MemoryRecord,
  MemoryRetrievePayload,
  MemoryWritePayload,
  RagAuditRecord,
  RagEngineHealthReady,
  RagQueryPayload,
  RagQueryResult,
  ToolAuditRecord,
  ToolGrantCreatePayload,
  ToolGrantRecord,
  ToolInvokePayload,
  ToolInvokeResult,
  ToolRecord,
  ToolRegisterPayload,
  ToolUpdatePayload,
} from '@/types/ragMemory'

export async function checkRagEngineHealthApi(): Promise<RagEngineHealthReady> {
  const { data } = await ragClient.get<RagEngineHealthReady>('/health/ready', { timeout: 4000 })
  return data
}

// --- Knowledge Base & Documents ---

export async function listKnowledgeBasesApi(): Promise<KnowledgeBaseRecord[]> {
  const { data } = await ragClient.get<ApiResponse<KnowledgeBaseRecord[]>>('/api/v1/ai/knowledge-bases')
  return data.data
}

export async function getKnowledgeBaseApi(kbId: string): Promise<KnowledgeBaseRecord> {
  const { data } = await ragClient.get<ApiResponse<KnowledgeBaseRecord>>(`/api/v1/ai/knowledge-bases/${kbId}`)
  return data.data
}

export async function createKnowledgeBaseApi(payload: KnowledgeBaseCreatePayload): Promise<KnowledgeBaseRecord> {
  const { data } = await ragClient.post<ApiResponse<KnowledgeBaseRecord>>('/api/v1/ai/knowledge-bases', payload)
  return data.data
}

export async function updateKnowledgeBaseApi(
  kbId: string,
  payload: KnowledgeBaseUpdatePayload
): Promise<KnowledgeBaseRecord> {
  const { data } = await ragClient.patch<ApiResponse<KnowledgeBaseRecord>>(
    `/api/v1/ai/knowledge-bases/${kbId}`,
    payload
  )
  return data.data
}

export async function deleteKnowledgeBaseApi(kbId: string): Promise<{ deleted_kb_id: string }> {
  const { data } = await ragClient.delete<ApiResponse<{ deleted_kb_id: string }>>(
    `/api/v1/ai/knowledge-bases/${kbId}`
  )
  return data.data
}

export async function listDocumentsApi(kbId: string): Promise<KnowledgeDocumentRecord[]> {
  const { data } = await ragClient.get<ApiResponse<KnowledgeDocumentRecord[]>>(
    `/api/v1/ai/knowledge-bases/${kbId}/documents`
  )
  return data.data
}

export async function ingestDocumentApi(
  kbId: string,
  payload: DocumentIngestPayload
): Promise<KnowledgeDocumentRecord> {
  const { data } = await ragClient.post<ApiResponse<KnowledgeDocumentRecord>>(
    `/api/v1/ai/knowledge-bases/${kbId}/documents`,
    payload
  )
  return data.data
}

export async function listDocumentChunksApi(kbId: string, docId: string): Promise<DocumentChunkRecord[]> {
  const { data } = await ragClient.get<ApiResponse<DocumentChunkRecord[]>>(
    `/api/v1/ai/knowledge-bases/${kbId}/documents/${docId}/chunks`
  )
  return data.data
}

export async function deleteDocumentApi(kbId: string, docId: string): Promise<{ deleted_document_id: string }> {
  const { data } = await ragClient.delete<ApiResponse<{ deleted_document_id: string }>>(
    `/api/v1/ai/knowledge-bases/${kbId}/documents/${docId}`
  )
  return data.data
}

// --- Hybrid RAG Query & Audits ---

export async function executeRagQueryApi(payload: RagQueryPayload): Promise<RagQueryResult> {
  const { data } = await ragClient.post<ApiResponse<RagQueryResult>>('/api/v1/ai/rag/query', payload)
  return data.data
}

export async function listRagAuditsApi(limit = 50): Promise<RagAuditRecord[]> {
  const { data } = await ragClient.get<ApiResponse<RagAuditRecord[]>>('/api/v1/ai/rag/audits', {
    params: { limit },
  })
  return data.data
}

// --- 5-Layer Controlled Memory ---

export async function listMemoriesApi(params?: {
  memory_type?: string
  session_id?: string
  agent_id?: string
  app_code?: string
  business_key?: string
  limit?: number
}): Promise<MemoryRecord[]> {
  const { data } = await ragClient.get<ApiResponse<MemoryRecord[]>>('/api/v1/ai/memories', { params })
  return data.data
}

export async function writeMemoryApi(payload: MemoryWritePayload): Promise<MemoryRecord> {
  const { data } = await ragClient.post<ApiResponse<MemoryRecord>>('/api/v1/ai/memories', payload)
  return data.data
}

export async function retrieveMemoriesApi(payload: MemoryRetrievePayload): Promise<MemoryRecord[]> {
  const { data } = await ragClient.post<ApiResponse<MemoryRecord[]>>('/api/v1/ai/memories/retrieve', payload)
  return data.data
}

export async function cleanupMemoriesApi(memoryType?: string): Promise<MemoryCleanupResult> {
  const { data } = await ragClient.post<ApiResponse<MemoryCleanupResult>>(
    '/api/v1/ai/memories/cleanup',
    null,
    { params: memoryType ? { memory_type: memoryType } : undefined }
  )
  return data.data
}

export async function eraseMemoriesApi(payload: MemoryErasePayload): Promise<MemoryEraseResult> {
  const { data } = await ragClient.post<ApiResponse<MemoryEraseResult>>('/api/v1/ai/memories/erase', payload)
  return data.data
}

export async function deleteMemoryApi(memoryId: string): Promise<{ deleted_memory_id: string }> {
  const { data } = await ragClient.delete<ApiResponse<{ deleted_memory_id: string }>>(
    `/api/v1/ai/memories/${memoryId}`
  )
  return data.data
}

export async function listMemoryAuditsApi(limit = 50): Promise<MemoryAuditRecord[]> {
  const { data } = await ragClient.get<ApiResponse<MemoryAuditRecord[]>>('/api/v1/ai/memories/audits', {
    params: { limit },
  })
  return data.data
}

// --- Unified Tool Registry ---

export async function listToolsApi(): Promise<ToolRecord[]> {
  const { data } = await ragClient.get<ApiResponse<ToolRecord[]>>('/api/v1/ai/tool-registry/tools')
  return data.data
}

export async function getToolApi(toolId: string): Promise<ToolRecord> {
  const { data } = await ragClient.get<ApiResponse<ToolRecord>>(`/api/v1/ai/tool-registry/tools/${toolId}`)
  return data.data
}

export async function registerToolApi(payload: ToolRegisterPayload): Promise<ToolRecord> {
  const { data } = await ragClient.post<ApiResponse<ToolRecord>>('/api/v1/ai/tool-registry/tools', payload)
  return data.data
}

export async function updateToolApi(toolId: string, payload: ToolUpdatePayload): Promise<ToolRecord> {
  const { data } = await ragClient.patch<ApiResponse<ToolRecord>>(
    `/api/v1/ai/tool-registry/tools/${toolId}`,
    payload
  )
  return data.data
}

export async function deleteToolApi(toolId: string): Promise<{ deleted_tool_id: string }> {
  const { data } = await ragClient.delete<ApiResponse<{ deleted_tool_id: string }>>(
    `/api/v1/ai/tool-registry/tools/${toolId}`
  )
  return data.data
}

export async function listToolGrantsApi(toolId: string): Promise<ToolGrantRecord[]> {
  const { data } = await ragClient.get<ApiResponse<ToolGrantRecord[]>>(
    `/api/v1/ai/tool-registry/tools/${toolId}/grants`
  )
  return data.data
}

export async function createToolGrantApi(
  toolId: string,
  payload: ToolGrantCreatePayload
): Promise<ToolGrantRecord> {
  const { data } = await ragClient.post<ApiResponse<ToolGrantRecord>>(
    `/api/v1/ai/tool-registry/tools/${toolId}/grants`,
    payload
  )
  return data.data
}

export async function invokeToolApi(toolId: string, payload: ToolInvokePayload): Promise<ToolInvokeResult> {
  const { data } = await ragClient.post<ApiResponse<ToolInvokeResult>>(
    `/api/v1/ai/tool-registry/tools/${toolId}/invoke`,
    payload
  )
  return data.data
}

export async function listToolAuditsApi(limit = 50): Promise<ToolAuditRecord[]> {
  const { data } = await ragClient.get<ApiResponse<ToolAuditRecord[]>>('/api/v1/ai/tool-registry/audits', {
    params: { limit },
  })
  return data.data
}
