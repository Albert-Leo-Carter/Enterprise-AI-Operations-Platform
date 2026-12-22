<template>
  <div class="kb-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          企业知识库中心
          <ContractBadge kind="NOT_CONNECTED" text="M6 RAG Engine 待交付" />
        </h1>
        <p class="eaop-page-subtitle">
          对接 <code>ai/knowledge-base/</code> 与 <code>ai/rag-engine/</code> · 预留 BM25、向量检索、混合检索、RRF、Reranker、MilvusAdapter 与后端租户硬过滤。
        </p>
      </div>
      <el-button size="small" type="primary" disabled>新建知识库（M6 开放）</el-button>
    </div>

    <GlassCard variant="ai">
      <div class="pipeline-bar">
        <div v-for="(step, idx) in ingestionSteps" :key="step.code" class="pipe-step">
          <div class="pipe-num font-mono-code">0{{ idx + 1 }}</div>
          <div>
            <div class="pipe-title">{{ step.title }}</div>
            <div class="pipe-desc">{{ step.desc }}</div>
          </div>
        </div>
      </div>
    </GlassCard>

    <GlassCard>
      <el-tabs v-model="activeTab">
        <el-tab-pane label="知识库与文档管线" name="kbs">
          <el-table :data="[]" border empty-text="M6 RAG Engine 后端尚未接入；当前租户暂无已入库知识库文档（严禁展示虚构切片或向量数据）">
            <el-table-column label="知识库名称" min-width="180" />
            <el-table-column label="访问权限范围" width="140" />
            <el-table-column label="向量后端" width="140" />
            <el-table-column label="文档数" width="90" />
            <el-table-column label="Chunk 切片数" width="120" />
            <el-table-column label="Embedding / 索引状态" width="170" />
          </el-table>

          <div class="upload-placeholder">
            <div>
              <strong>文件上传入口（PDF / DOCX / XLSX / MD / TXT）</strong>
              <p>入库前自动执行 SHA-256 去重与 PG16 <code>FORCE RLS</code> 租户打标，待 M6 后端就绪后激活上传。</p>
            </div>
            <el-button size="small" disabled>选择文档上传（M6 开放）</el-button>
          </div>
        </el-tab-pane>

        <el-tab-pane label="混合检索与引用溯源测试台" name="playground">
          <div class="rag-split">
            <el-form :model="queryForm" label-position="top" class="rag-form">
              <el-form-item label="检索测试语句">
                <el-input
                  v-model="queryForm.query"
                  type="textarea"
                  :rows="3"
                  placeholder="输入业务制度、对账规则或 SOP 查询语句（例如：超过 5 万元异常需要几级审批？）"
                />
              </el-form-item>

              <div class="form-row-2">
                <el-form-item label="检索策略">
                  <el-select v-model="queryForm.retrieval_mode" style="width: 100%">
                    <el-option label="混合检索 + RRF (HYBRID_RRF)" value="HYBRID_RRF" />
                    <el-option label="BM25 词法精确检索" value="BM25" />
                    <el-option label="稠密向量语义检索" value="VECTOR" />
                  </el-select>
                </el-form-item>
                <el-form-item label="向量后端适配">
                  <el-select v-model="queryForm.vector_backend" style="width: 100%">
                    <el-option label="PG16 混合检索引擎 (默认零增量)" value="PG_HYBRID" />
                    <el-option label="MilvusAdapter (Milvus 2.6.25)" value="MILVUS_ADAPTER" />
                  </el-select>
                </el-form-item>
              </div>

              <div class="form-row-3">
                <el-form-item label="Top-K">
                  <el-input-number v-model="queryForm.top_k" :min="1" :max="20" style="width: 100%" />
                </el-form-item>
                <el-form-item label="启用 RRF 融合">
                  <el-switch v-model="queryForm.enable_rrf" />
                </el-form-item>
                <el-form-item label="启用 Reranker 重排">
                  <el-switch v-model="queryForm.enable_reranker" />
                </el-form-item>
              </div>

              <el-button type="primary" plain @click="handleTestQuery">校验检索契约</el-button>
            </el-form>

            <div class="rag-result-pane">
              <div class="result-head">
                <strong>引用溯源输出区（Citation Provenance）</strong>
                <ContractBadge kind="NOT_CONNECTED" text="待 M6 后端返回" />
              </div>
              <el-alert
                v-if="contractHint"
                :title="contractHint"
                type="info"
                show-icon
                :closable="false"
                style="margin-bottom: 12px"
              />
              <pre class="eaop-code-block">{{ JSON.stringify(previewRequestPayload, null, 2) }}</pre>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane label="RAG & Memory 接口契约" name="contracts">
          <ApiContractTable
            title="企业知识库、RAG 检索与五层记忆契约（M6）"
            description="强制后端前置过滤租户与知识库 ACL，禁止全量检索后再于前端过滤。"
            :contracts="contracts"
          />
        </el-tab-pane>
      </el-tabs>
    </GlassCard>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import ApiContractTable from '@/components/ApiContractTable.vue'
import { RAG_MEMORY_CONTRACTS } from '@/api/contracts'
import { useAuthStore } from '@/stores/auth'
import type { RagQueryConfigContract } from '@/types/console'

const auth = useAuthStore()
const activeTab = ref('kbs')
const contracts = RAG_MEMORY_CONTRACTS
const contractHint = ref('')

const ingestionSteps = [
  { code: 'parse', title: '文档解析', desc: 'PDF / DOCX / XLSX / MD 锚点提取' },
  { code: 'chunk', title: '结构化 Chunk', desc: '标题感知与重叠窗口切片' },
  { code: 'embed', title: 'Embedding 向量化', desc: 'BGE / OpenAI 可插拔模型' },
  { code: 'index', title: '双路混合索引', desc: 'BM25 + PG16 / MilvusAdapter' },
  { code: 'rerank', title: 'RRF & Reranker', desc: '租户前置过滤 + 强引用溯源' },
] as const

const queryForm = reactive<RagQueryConfigContract>({
  kb_ids: [],
  query: '',
  retrieval_mode: 'HYBRID_RRF',
  top_k: 5,
  bm25_weight: 0.45,
  vector_weight: 0.55,
  enable_rrf: true,
  enable_reranker: true,
  vector_backend: 'PG_HYBRID',
})

const previewRequestPayload = computed(() => ({
  endpoint: 'POST /ai-api/api/v1/ai/rag/query',
  enforced_tenant_context: auth.profile?.tenant_code || 'resolved-from-jwt-server-side',
  payload: { ...queryForm },
}))

function handleTestQuery(): void {
  contractHint.value =
    '当前处于 M2 门户建设阶段，M6 RAG Engine 后端接口尚未启动；上方已校验标准请求契约（绝不返回虚构检索命中结果）。'
}
</script>

<style scoped>
.kb-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.pipeline-bar {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
}

.pipe-step {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  background: rgba(3, 7, 18, 0.46);
  border: 1px solid var(--eaop-border-subtle);
}

.pipe-num {
  font-size: 12px;
  font-weight: 700;
  color: var(--eaop-cyan);
  background: var(--eaop-cyan-soft);
  padding: 2px 6px;
  border-radius: 4px;
}

.pipe-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.pipe-desc {
  font-size: 11px;
  color: var(--eaop-text-muted);
  margin-top: 2px;
}

.upload-placeholder {
  margin-top: 16px;
  padding: 16px;
  border: 1px dashed rgba(56, 189, 248, 0.34);
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.42);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.upload-placeholder p {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.rag-split {
  display: grid;
  grid-template-columns: 1fr 1fr;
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

.rag-result-pane {
  border: 1px solid var(--eaop-border-subtle);
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.45);
  padding: 14px;
}

.result-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
  gap: 8px;
}

@media (max-width: 980px) {
  .rag-split {
    grid-template-columns: 1fr;
  }
}
</style>
