<template>
  <div class="kb-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          企业知识库、RAG、五层记忆与工具目录（M6）
          <StatusPulse v-if="m6Online" tone="live" label="M6 知识与记忆引擎在线" />
          <ContractBadge v-else kind="NOT_CONNECTED" text="M6 RAG Engine 暂未连接" />
        </h1>
        <p class="eaop-page-subtitle">
          对接 <code>ai/rag-engine/</code>（端口 8098）· 提供多租户知识库与文档切片、Hybrid RAG 混合检索与引用溯源、五层受控记忆与隐私一键擦除、统一工具目录与租户授权。
        </p>
      </div>
      <div class="header-actions">
        <el-button size="small" plain :loading="checkingHealth || loadingKbs" @click="bootstrapM6">
          刷新 M6 状态
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="isReadonly"
      title="当前处于集团总部只读监管视角：可查看知识库、文档切片、检索结果、五层记忆与工具目录，所有新建、入库、擦除与授权写操作已禁用并由后端强拦截。"
      type="warning"
      show-icon
      :closable="false"
    />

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

    <el-alert
      v-if="!m6Online && !checkingHealth"
      title="M6 RAG / Memory / Tool Registry 后端暂未连接（/rag-api/health/ready 不可达）。当前不展示任何虚构知识库、切片、记忆或工具数据；启动 M6 服务后点击「刷新 M6 状态」即可接入。"
      type="info"
      show-icon
      :closable="false"
    />

    <GlassCard>
      <el-tabs v-model="activeTab" @tab-change="handleTabChange">
        <el-tab-pane label="知识库与文档管线" name="kbs">
          <KnowledgeBasePanel
            v-if="m6Online"
            :knowledge-bases="knowledgeBases"
            :loading-kbs="loadingKbs"
            :can-read-kb="canReadKb"
            :can-manage-kb="canManageKb"
            :is-readonly="isReadonly"
            @refresh-kbs="loadKnowledgeBases"
          />
          <el-empty
            v-else
            description="M6 后端未在线，当前无实时知识库数据（严禁伪造假数据）"
            :image-size="68"
          />
        </el-tab-pane>

        <el-tab-pane label="混合检索与引用溯源" name="playground" lazy>
          <HybridRagPanel
            v-if="m6Online"
            :knowledge-bases="knowledgeBases"
            :can-query-rag="canQueryRag"
            :can-read-audits="canReadAudits"
          />
          <el-empty
            v-else
            description="M6 后端未在线，无法执行 Hybrid RAG 检索"
            :image-size="68"
          />
        </el-tab-pane>

        <el-tab-pane label="五层受控记忆与隐私治理" name="memories" lazy>
          <FiveLayerMemoryPanel
            v-if="m6Online"
            :can-read-memory="canReadMemory"
            :can-write-memory="canWriteMemory"
            :can-manage-memory="canManageMemory"
            :can-read-audits="canReadAudits"
            :is-readonly="isReadonly"
          />
          <el-empty
            v-else
            description="M6 后端未在线，无法读取五层受控记忆"
            :image-size="68"
          />
        </el-tab-pane>

        <el-tab-pane label="统一工具目录与授权" name="tools" lazy>
          <ToolRegistryPanel
            v-if="m6Online"
            :can-read-tools="canReadTools"
            :can-manage-tools="canManageTools"
            :can-invoke-tools="canInvokeTools"
            :can-read-audits="canReadAudits"
            :is-readonly="isReadonly"
          />
          <el-empty
            v-else
            description="M6 后端未在线，无法读取统一工具目录"
            :image-size="68"
          />
        </el-tab-pane>

        <el-tab-pane label="M6 接口契约" name="contracts" lazy>
          <ApiContractTable
            title="企业知识库、Hybrid RAG、五层记忆与工具目录契约（M6 · /rag-api）"
            description="全部接口由后端基于 RS256 JWT 强制前置过滤租户与 ACL，PG16 9 表开启 FORCE RLS，3 张审计表启用 Append-Only 触发器。"
            :contracts="contracts"
          />
        </el-tab-pane>
      </el-tabs>
    </GlassCard>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import ApiContractTable from '@/components/ApiContractTable.vue'
import KnowledgeBasePanel from './components/KnowledgeBasePanel.vue'
import HybridRagPanel from './components/HybridRagPanel.vue'
import FiveLayerMemoryPanel from './components/FiveLayerMemoryPanel.vue'
import ToolRegistryPanel from './components/ToolRegistryPanel.vue'
import { RAG_MEMORY_CONTRACTS } from '@/api/contracts'
import { checkRagEngineHealthApi, listKnowledgeBasesApi } from '@/api/ragMemory'
import { useAuthStore } from '@/stores/auth'
import type { KnowledgeBaseRecord } from '@/types/ragMemory'

const VALID_TABS = new Set(['kbs', 'playground', 'memories', 'tools', 'contracts'])

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const activeTab = ref<string>(resolveInitialTab())
const contracts = RAG_MEMORY_CONTRACTS

const m6Online = ref(false)
const checkingHealth = ref(false)
const knowledgeBases = ref<KnowledgeBaseRecord[]>([])
const loadingKbs = ref(false)

const isReadonly = computed(() => auth.isSupervisory)
const canReadKb = computed(() => auth.hasPermission('ai:kb:read'))
const canManageKb = computed(() => !auth.isSupervisory && auth.hasPermission('ai:kb:manage'))
const canQueryRag = computed(() => auth.hasPermission('ai:rag:query'))
const canReadMemory = computed(() => auth.hasPermission('ai:memory:read'))
const canWriteMemory = computed(() => !auth.isSupervisory && auth.hasPermission('ai:memory:write'))
const canManageMemory = computed(() => !auth.isSupervisory && auth.hasPermission('ai:memory:manage'))
const canReadTools = computed(() => auth.hasPermission('ai:tool:read'))
const canManageTools = computed(() => !auth.isSupervisory && auth.hasPermission('ai:tool:manage'))
const canInvokeTools = computed(() => !auth.isSupervisory && auth.hasPermission('ai:tool:invoke'))
const canReadAudits = computed(() => auth.hasPermission('ai:audit:read'))

const ingestionSteps = [
  { code: 'parse', title: '文档解析 & 防重', desc: 'MD/TXT/JSON/CSV/HTML/PDF/DOCX/XLSX · SHA-256' },
  { code: 'chunk', title: '结构化 Chunk', desc: '标题感知与重叠窗口切片' },
  { code: 'embed', title: 'M3 Embedding', desc: '短事务提交后调用统一模型网关' },
  { code: 'hybrid', title: 'BM25 + 向量 RRF', desc: '租户与 ACL 前置硬过滤 + Rerank 精排' },
  { code: 'gov', title: '五层记忆 & 工具目录', desc: 'PII 脱敏 / 隐私擦除 / SSRF 阻断限流' },
] as const

function resolveInitialTab(): string {
  const q = typeof route.query.tab === 'string' ? route.query.tab : ''
  return VALID_TABS.has(q) ? q : 'kbs'
}

watch(
  () => route.query.tab,
  (val) => {
    if (typeof val === 'string' && VALID_TABS.has(val) && val !== activeTab.value) {
      activeTab.value = val
    }
  }
)

function handleTabChange(name: string | number): void {
  const tabName = String(name)
  if (route.query.tab !== tabName) {
    void router.replace({ query: { ...route.query, tab: tabName } })
  }
}

async function loadKnowledgeBases(): Promise<void> {
  if (!m6Online.value || !canReadKb.value) {
    knowledgeBases.value = []
    return
  }
  loadingKbs.value = true
  try {
    knowledgeBases.value = await listKnowledgeBasesApi()
  } catch {
    knowledgeBases.value = []
  } finally {
    loadingKbs.value = false
  }
}

async function bootstrapM6(): Promise<void> {
  checkingHealth.value = true
  try {
    const h = await checkRagEngineHealthApi()
    m6Online.value = h.status === 'ready' || h.status === 'ok' || h.status === 'alive'
  } catch {
    m6Online.value = false
  } finally {
    checkingHealth.value = false
  }
  if (m6Online.value) {
    await loadKnowledgeBases()
  } else {
    knowledgeBases.value = []
  }
}

onMounted(() => {
  void bootstrapM6()
})
</script>

<style scoped>
.kb-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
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
</style>
