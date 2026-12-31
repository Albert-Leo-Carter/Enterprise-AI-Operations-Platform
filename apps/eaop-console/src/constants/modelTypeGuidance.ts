import type { GatewayModelType, GatewayProviderType, ModelCapabilities } from '@/types/aiGateway'

export interface ModelTypeMeta {
  type: GatewayModelType
  code: 'chat' | 'embedding' | 'rerank'
  badgeLabel: string
  shortLabel: string
  chineseName: string
  tagType: 'primary' | 'success' | 'warning'
  cssClass: string
  businessScope: string
  usageDescription: string
  protocolWarning: string
  missingImpact: string
  examples: string[]
  modelNamePlaceholder: string
  displayNamePlaceholder: string
  defaultContextWindow: number
  defaultMaxOutputTokens: number
  defaultCapabilities: ModelCapabilities
}

export interface ProviderModelTypeGuidance {
  providerType: GatewayProviderType
  supportedTypes: GatewayModelType[]
  summary: string
}

export const MODEL_TYPE_ORDER: GatewayModelType[] = ['CHAT', 'EMBEDDING', 'RERANK']

export const MODEL_TYPE_META: Record<GatewayModelType, ModelTypeMeta> = {
  CHAT: {
    type: 'CHAT',
    code: 'chat',
    badgeLabel: '大语言模型 (Chat)',
    shortLabel: '大语言模型 / LLM',
    chineseName: '大语言模型',
    tagType: 'primary',
    cssClass: 'eaop-model-type--chat',
    businessScope: 'Agent 推理 · 多 Agent 编排 · 业务智能归因与研判',
    usageDescription:
      '用于 Agent 推理、多 Agent 编排、ReconcileX / SupplyChainX / FinanceX / IndustrialX / AssetX 智能归因与研判',
    protocolWarning:
      '用于对话补全、流式输出（SSE）、工具调用与结构化输出；Rerank / Embedding 与大语言模型协议不同，请按实际模型能力选择。',
    missingImpact: '未配置 Chat LLM 时，业务系统将自动降级为确定性规则引擎',
    examples: ['deepseek-chat', 'qwen-max', 'gpt-4o', 'claude-3-5-sonnet', 'gemini-2.5-pro'],
    modelNamePlaceholder: '例如：deepseek-chat / qwen-max / gpt-4o / claude-3-5-sonnet / gemini-2.5-pro',
    displayNamePlaceholder: '例如：DeepSeek Chat 主力推理 / Qwen Max',
    defaultContextWindow: 128000,
    defaultMaxOutputTokens: 4096,
    defaultCapabilities: {
      chat: true,
      streaming: true,
      embedding: false,
      reranking: false,
      vision: false,
      tool_calling: true,
      structured_output: true,
    },
  },
  EMBEDDING: {
    type: 'EMBEDDING',
    code: 'embedding',
    badgeLabel: '向量模型 (Embedding)',
    shortLabel: '向量模型 / Embedding',
    chineseName: '向量模型',
    tagType: 'success',
    cssClass: 'eaop-model-type--embedding',
    businessScope: 'M6 知识库切片向量化 · Hybrid RAG 语义召回 · 五层记忆检索',
    usageDescription:
      '专用于 M6 知识库切片向量化、Hybrid RAG 语义召回与五层记忆检索，不可与大语言模型或 Rerank 混用',
    protocolWarning:
      'Rerank / Embedding 与大语言模型协议不同：Embedding 仅返回文本向量，不可用于对话或重排打分，请勿填入普通对话模型。',
    missingImpact: '未配置 Embedding 模型时，M6 知识库语义召回与五层记忆向量检索将不可用',
    examples: ['text-embedding-3-small', 'text-embedding-v3', 'bge-m3'],
    modelNamePlaceholder: '例如：text-embedding-3-small / text-embedding-v3 / bge-m3',
    displayNamePlaceholder: '例如：通义向量 v3 / BGE-M3 语义检索模型',
    defaultContextWindow: 8192,
    defaultMaxOutputTokens: 0,
    defaultCapabilities: {
      chat: false,
      streaming: false,
      embedding: true,
      reranking: false,
      vision: false,
      tool_calling: false,
      structured_output: false,
    },
  },
  RERANK: {
    type: 'RERANK',
    code: 'rerank',
    badgeLabel: '重排模型 (Rerank)',
    shortLabel: '重排模型 / Rerank',
    chineseName: '重排模型',
    tagType: 'warning',
    cssClass: 'eaop-model-type--rerank',
    businessScope: 'M6 Hybrid RAG 召回结果二次精排打分',
    usageDescription:
      '专用于 M6 Hybrid RAG 召回结果二次精排打分，与大语言模型/向量模型协议不同，请勿填入普通对话模型',
    protocolWarning:
      'Rerank / Embedding 与大语言模型协议不同：Rerank 专用于 Query-Document 相关性打分精排，请按实际模型能力选择，切勿填入普通对话模型。',
    missingImpact: '未配置 Rerank 模型时，Hybrid RAG 将自动跳过重排仅保留 RRF 融合',
    examples: ['bge-reranker-v2-m3', 'gte-rerank', 'jina-reranker-v2'],
    modelNamePlaceholder: '例如：bge-reranker-v2-m3 / gte-rerank / jina-reranker-v2',
    displayNamePlaceholder: '例如：BGE Reranker v2-m3 二次精排模型',
    defaultContextWindow: 8192,
    defaultMaxOutputTokens: 0,
    defaultCapabilities: {
      chat: false,
      streaming: false,
      embedding: false,
      reranking: true,
      vision: false,
      tool_calling: false,
      structured_output: false,
    },
  },
}

export const MODEL_TYPE_LIST: ModelTypeMeta[] = MODEL_TYPE_ORDER.map((t) => MODEL_TYPE_META[t])

export const PROVIDER_MODEL_TYPE_GUIDANCE: Record<GatewayProviderType, ProviderModelTypeGuidance> = {
  openai: {
    providerType: 'openai',
    supportedTypes: ['CHAT', 'EMBEDDING'],
    summary: '支持大语言模型（gpt-4o 等）与向量模型（text-embedding-3-small 等）；原生不提供 Rerank。',
  },
  openai_compatible: {
    providerType: 'openai_compatible',
    supportedTypes: ['CHAT', 'EMBEDDING', 'RERANK'],
    summary: '兼容多类型聚合网关（如 SiliconFlow / OneAPI / LiteLLM 等），可按上游能力同时接入 Chat、Embedding 与 Rerank。',
  },
  qwen: {
    providerType: 'qwen',
    supportedTypes: ['CHAT', 'EMBEDDING', 'RERANK'],
    summary: '通义千问 DashScope 支持全三类模型：Chat（qwen-max）、Embedding（text-embedding-v3）、Rerank（gte-rerank）。',
  },
  deepseek: {
    providerType: 'deepseek',
    supportedTypes: ['CHAT'],
    summary: 'DeepSeek 主攻大语言模型（deepseek-chat / deepseek-reasoner），不提供原生 Embedding 或 Rerank。',
  },
  gemini: {
    providerType: 'gemini',
    supportedTypes: ['CHAT', 'EMBEDDING'],
    summary: 'Google Gemini 支持大语言模型（gemini-2.5-pro 等）与向量模型（text-embedding-004）。',
  },
  claude: {
    providerType: 'claude',
    supportedTypes: ['CHAT'],
    summary: 'Anthropic Claude 主攻大语言模型（claude-3-5-sonnet 等），不提供原生 Embedding 或 Rerank。',
  },
  vllm: {
    providerType: 'vllm',
    supportedTypes: ['CHAT', 'EMBEDDING', 'RERANK'],
    summary: '私有化 vLLM 支持部署多类型开源模型（Chat LLM / bge-m3 / bge-reranker-v2-m3）。',
  },
  ollama: {
    providerType: 'ollama',
    supportedTypes: ['CHAT', 'EMBEDDING', 'RERANK'],
    summary: 'Ollama 本地服务支持 Chat LLM 与 Embedding（bge-m3 等），结合重排服务可支持多类型。',
  },
  mock: {
    providerType: 'mock',
    supportedTypes: ['CHAT', 'EMBEDDING', 'RERANK'],
    summary: '离线 Mock 适配器，可用于无外网环境联调验证 Chat / Embedding / Rerank 三类模型。',
  },
}

export function normalizeModelType(raw?: string | null): GatewayModelType {
  const upper = String(raw || 'CHAT').toUpperCase()
  if (upper === 'EMBEDDING') return 'EMBEDDING'
  if (upper === 'RERANK') return 'RERANK'
  return 'CHAT'
}

export function getModelTypeMeta(raw?: string | null): ModelTypeMeta {
  return MODEL_TYPE_META[normalizeModelType(raw)]
}

export function getProviderModelTypeGuidance(providerType: GatewayProviderType): ProviderModelTypeGuidance {
  return PROVIDER_MODEL_TYPE_GUIDANCE[providerType]
}

export function inferModelTypeFromTaskType(taskType?: string | null): GatewayModelType | null {
  const normalized = String(taskType || '').trim().toLowerCase()
  if (!normalized) return null
  if (normalized.includes('rerank') || normalized.includes('重排') || normalized.includes('精排')) {
    return 'RERANK'
  }
  if (
    normalized.includes('embed') ||
    normalized.includes('vector') ||
    normalized.includes('向量') ||
    normalized.includes('chunk')
  ) {
    return 'EMBEDDING'
  }
  return 'CHAT'
}
