<template>
  <div class="rag-panel">
    <el-alert
      v-if="!canQueryRag"
      title="当前账号缺少 ai:rag:query 权限，无法执行混合检索（后端前置 ACL 强制校验）。"
      type="warning"
      show-icon
      :closable="false"
    />

    <div class="rag-split">
      <!-- Left: Query Configuration Form -->
      <el-form :model="queryForm" label-position="top" class="rag-form">
        <el-form-item label="检索查询语句 (Query)" required>
          <el-input
            v-model="queryForm.query"
            type="textarea"
            :rows="4"
            placeholder="输入业务制度、对账规则或 SOP 查询语句（例如：超过 5 万元异常需要几级审批？）"
            :disabled="!canQueryRag"
          />
        </el-form-item>

        <el-form-item label="限定知识库范围（留空则自动检索全部有权限的知识库）">
          <el-select
            v-model="queryForm.kb_ids"
            multiple
            collapse-tags
            clearable
            placeholder="全部已授权知识库"
            style="width: 100%"
            :disabled="!canQueryRag"
          >
            <el-option
              v-for="kb in knowledgeBases"
              :key="kb.id"
              :label="`${kb.name} (${kb.code})`"
              :value="kb.id"
            />
          </el-select>
        </el-form-item>

        <div class="form-row-3">
          <el-form-item label="Top-K (1-20)">
            <el-input-number v-model="queryForm.top_k" :min="1" :max="20" style="width: 100%" :disabled="!canQueryRag" />
          </el-form-item>
          <el-form-item label="BM25 词法权重">
            <el-input-number
              v-model="queryForm.bm25_weight"
              :min="0"
              :max="5"
              :step="0.2"
              :precision="1"
              style="width: 100%"
              :disabled="!canQueryRag"
            />
          </el-form-item>
          <el-form-item label="向量语义权重">
            <el-input-number
              v-model="queryForm.vector_weight"
              :min="0"
              :max="5"
              :step="0.2"
              :precision="1"
              style="width: 100%"
              :disabled="!canQueryRag"
            />
          </el-form-item>
        </div>

        <div class="form-row-2">
          <el-form-item label="启用 M3 Reranker 精排">
            <el-switch v-model="queryForm.use_rerank" :disabled="!canQueryRag" />
          </el-form-item>
          <el-form-item label="指定 Rerank 模型（可选）">
            <el-input
              v-model="queryForm.rerank_model"
              placeholder="默认走租户路由模型"
              :disabled="!canQueryRag || !queryForm.use_rerank"
            />
          </el-form-item>
        </div>

        <div class="rag-form-actions">
          <el-button
            type="primary"
            :loading="querying"
            :disabled="!canQueryRag || !queryForm.query.trim()"
            @click="handleRunQuery"
          >
            执行 Hybrid RAG 检索
          </el-button>
          <el-button
            v-if="canReadAudits"
            plain
            :loading="loadingAudits"
            @click="openAuditsDrawer"
          >
            检索审计日志
          </el-button>
        </div>
      </el-form>

      <!-- Right: Structured Citation Provenance Output -->
      <div class="rag-result-pane">
        <div class="result-head">
          <strong>结构化引用溯源结果（Citation Provenance）</strong>
          <div v-if="result" class="telemetry-pills font-mono-code tabular-num">
            <span class="t-pill">{{ result.latency_ms }} ms</span>
            <span class="t-pill">{{ result.vector_backend }}</span>
            <span class="t-pill">Rerank: {{ result.rerank_used ? 'ON' : 'OFF' }}</span>
            <span class="t-pill">命中 {{ result.citations.length }} 条</span>
          </div>
        </div>

        <el-empty
          v-if="!result && !querying"
          description="输入查询语句并执行检索，结果将展示完整文档锚点、RRF/Rerank 评分与高亮命中片段"
          :image-size="68"
        />

        <div v-else-if="result && result.citations.length === 0" class="empty-citations">
          <el-empty
            description="在当前租户与 ACL 授权知识库范围内未检索到匹配切片（授权知识库数: 0 或无命中）"
            :image-size="60"
          />
        </div>

        <div v-else-if="result" class="citation-list">
          <div v-for="cit in result.citations" :key="cit.citation_id" class="citation-card">
            <div class="citation-top">
              <div class="citation-title">
                <span class="cit-badge font-mono-code">[{{ cit.citation_id }}]</span>
                <strong>{{ cit.filename }}</strong>
                <span class="cit-kb">{{ cit.kb_name }}</span>
              </div>
              <span class="cit-score font-mono-code tabular-num">Score {{ cit.score.toFixed(4) }}</span>
            </div>

            <div class="citation-anchors font-mono-code tabular-num">
              <span>
                章节:
                <template v-for="(seg, idx) in highlightSegments(cit.section_title || '正文', result.query)" :key="`sec-${idx}`">
                  <mark v-if="seg.matched" class="rag-highlight">{{ seg.text }}</mark>
                  <span v-else>{{ seg.text }}</span>
                </template>
              </span>
              <span>锚点: {{ cit.page_anchor || `chunk#${cit.chunk_index}` }}</span>
              <span>RRF: {{ cit.rrf_score.toFixed(4) }}</span>
              <span v-if="cit.bm25_rank !== null">BM25 #{{ cit.bm25_rank }}</span>
              <span v-if="cit.vector_rank !== null">Vec #{{ cit.vector_rank }}</span>
              <span v-if="cit.rerank_score !== null">Rerank: {{ cit.rerank_score.toFixed(4) }}</span>
            </div>

            <p class="citation-snippet">
              <template v-for="(seg, idx) in highlightSegments(cit.snippet, result.query)" :key="idx">
                <mark v-if="seg.matched" class="rag-highlight">{{ seg.text }}</mark>
                <span v-else>{{ seg.text }}</span>
              </template>
            </p>
          </div>
        </div>
      </div>
    </div>

    <!-- RAG Audits Drawer -->
    <el-drawer v-model="auditsDrawerVisible" title="RAG 混合检索合规审计（Append-Only 脱敏记录）" size="720px">
      <el-table :data="audits" v-loading="loadingAudits" border empty-text="暂无检索审计记录">
        <el-table-column prop="query_redacted" label="脱敏检索语句" min-width="200" show-overflow-tooltip />
        <el-table-column prop="authorized_kb_count" label="授权库" width="80" />
        <el-table-column prop="result_count" label="命中数" width="80" />
        <el-table-column prop="vector_backend" label="向量引擎" width="110" />
        <el-table-column label="延迟" width="90">
          <template #default="{ row }">
            <span class="font-mono-code tabular-num">{{ row.latency_ms }} ms</span>
          </template>
        </el-table-column>
        <el-table-column label="时间" width="165">
          <template #default="{ row }">
            <span class="font-mono-code tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { extractErrorMessage } from '@/api/client'
import { executeRagQueryApi, listRagAuditsApi } from '@/api/ragMemory'
import type { KnowledgeBaseRecord, RagAuditRecord, RagQueryResult } from '@/types/ragMemory'
import { formatDateTime } from '@/utils/format'

defineProps<{
  knowledgeBases: KnowledgeBaseRecord[]
  canQueryRag: boolean
  canReadAudits: boolean
}>()

const queryForm = reactive({
  query: '',
  kb_ids: [] as string[],
  top_k: 5,
  bm25_weight: 1.0,
  vector_weight: 1.0,
  use_rerank: true,
  rerank_model: '',
})

const querying = ref(false)
const result = ref<RagQueryResult | null>(null)

const auditsDrawerVisible = ref(false)
const audits = ref<RagAuditRecord[]>([])
const loadingAudits = ref(false)

interface TextSegment {
  text: string
  matched: boolean
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function highlightSegments(snippet: string, query: string): TextSegment[] {
  if (!snippet) return []
  const rawTerms = query
    .split(/[\s,，。；;、?？!！:：()（）]+/)
    .map((t) => t.trim())
    .filter((t) => t.length >= 2)
  const expanded = new Set<string>()
  for (const term of rawTerms) {
    expanded.add(term)
    // Allow "5万元" to also match "5 万元" and "万元"
    const subParts = term.match(/[a-zA-Z0-9._-]+|[\u4e00-\u9fff]+/g)
    if (subParts && subParts.length > 1) {
      for (const p of subParts) {
        if (p.length >= 2) expanded.add(p)
      }
    }
  }
  const terms = Array.from(expanded)
    .sort((a, b) => b.length - a.length)
    .slice(0, 12)
  if (terms.length === 0) return [{ text: snippet, matched: false }]
  const patternParts = terms.map((t) => escapeRegExp(t).replace(/([0-9])([\u4e00-\u9fff])/g, '$1\\s*$2'))
  const regex = new RegExp(`(${patternParts.join('|')})`, 'gi')
  const segments: TextSegment[] = []
  let lastIndex = 0
  for (const match of snippet.matchAll(regex)) {
    const idx = match.index ?? 0
    if (idx > lastIndex) {
      segments.push({ text: snippet.slice(lastIndex, idx), matched: false })
    }
    if (match[0].length > 0) {
      segments.push({ text: match[0], matched: true })
    }
    lastIndex = idx + match[0].length
  }
  if (lastIndex < snippet.length) {
    segments.push({ text: snippet.slice(lastIndex), matched: false })
  }
  return segments.length > 0 ? segments : [{ text: snippet, matched: false }]
}

async function handleRunQuery(): Promise<void> {
  if (!queryForm.query.trim()) return
  querying.value = true
  try {
    result.value = await executeRagQueryApi({
      query: queryForm.query.trim(),
      kb_ids: queryForm.kb_ids.length > 0 ? queryForm.kb_ids : null,
      top_k: queryForm.top_k,
      bm25_weight: queryForm.bm25_weight,
      vector_weight: queryForm.vector_weight,
      use_rerank: queryForm.use_rerank,
      rerank_model: queryForm.rerank_model.trim() || null,
    })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行 Hybrid RAG 检索失败'))
  } finally {
    querying.value = false
  }
}

async function openAuditsDrawer(): Promise<void> {
  auditsDrawerVisible.value = true
  loadingAudits.value = true
  try {
    audits.value = await listRagAuditsApi(50)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载 RAG 审计日志失败'))
  } finally {
    loadingAudits.value = false
  }
}
</script>

<style scoped>
.rag-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rag-split {
  display: grid;
  grid-template-columns: 1fr 1.25fr;
  gap: 16px;
}

.form-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.form-row-3 {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 12px;
}

.rag-form-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.rag-result-pane {
  border: 1px solid var(--eaop-border-subtle);
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.45);
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.result-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.telemetry-pills {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.t-pill {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 4px;
  background: rgba(56, 189, 248, 0.14);
  color: var(--eaop-primary);
  border: 1px solid rgba(56, 189, 248, 0.24);
}

.citation-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.citation-card {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(11, 21, 44, 0.65);
}

.citation-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.citation-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 13px;
}

.cit-badge {
  color: var(--eaop-cyan);
  font-weight: 700;
}

.cit-kb {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.cit-score {
  font-size: 12px;
  color: var(--eaop-success);
  font-weight: 600;
}

.citation-anchors {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 11px;
  color: var(--eaop-text-muted);
  margin-bottom: 8px;
}

.citation-snippet {
  margin: 0;
  font-size: 13px;
  line-height: 1.65;
  color: var(--eaop-text-primary);
  white-space: pre-wrap;
  word-break: break-word;
}

.rag-highlight {
  background: rgba(34, 211, 238, 0.24);
  color: #e0f2fe;
  padding: 0 3px;
  border-radius: 3px;
}

@media (max-width: 980px) {
  .rag-split {
    grid-template-columns: 1fr;
  }
}
</style>
