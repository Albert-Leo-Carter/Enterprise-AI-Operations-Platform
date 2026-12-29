<template>
  <div class="data-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          数据资产中心
          <ContractBadge kind="PLANNED" text="集团数据平台 · 规划演进中" />
        </h1>
        <p class="eaop-page-subtitle">
          对应第二层 <code>data/</code>（integration / governance / quality / metadata / lineage）与 M6 知识/工具资产底座 · 明确区分已上线能力与集团级规划能力。
        </p>
      </div>
    </div>

    <!-- Live M6 Knowledge & Tool Registry Assets Entry -->
    <GlassCard variant="ai">
      <div class="reconcilex-bridge">
        <div>
          <div class="bridge-title">
            <StatusPulse
              :tone="m6Online ? 'live' : 'warning'"
              :label="m6Online ? 'M6 知识与工具资产在线' : 'M6 资产服务暂未连接'"
            />
            <strong>M6 企业知识库、五层记忆与统一工具目录（/rag-api）</strong>
          </div>
          <p class="bridge-desc">
            已交付的 AI 知识资产与工具目录底座（PG16 9 表 <code>FORCE RLS</code> 租户隔离、SHA-256 文档切片、Hybrid RAG 溯源与零信任 MCP/OpenAPI 工具目录）。
            <template v-if="m6Online">
              当前租户实时统计：已授权知识库 <strong class="font-mono-code tabular-num">{{ kbCount }}</strong> 个 ·
              已登记工具 <strong class="font-mono-code tabular-num">{{ toolCount }}</strong> 个。
            </template>
            <template v-else>
              当前未检测到 M6 运行实例，统计数字暂不可用（严禁虚构资产数）。
            </template>
          </p>
        </div>
        <div class="bridge-actions">
          <el-button type="primary" plain @click="router.push({ path: '/knowledge', query: { tab: 'kbs' } })">
            知识库资产
          </el-button>
          <el-button plain @click="router.push({ path: '/knowledge', query: { tab: 'memories' } })">
            五层记忆治理
          </el-button>
          <el-button type="primary" @click="router.push({ path: '/knowledge', query: { tab: 'tools' } })">
            统一工具目录
          </el-button>
        </div>
      </div>
    </GlassCard>

    <GlassCard variant="highlight">
      <div class="reconcilex-bridge">
        <div>
          <div class="bridge-title">
            <StatusPulse tone="live" label="已上线子系统数据能力" />
            <strong>ReconcileX 自动化数据接入与冷归档（V1.2.1）</strong>
          </div>
          <p class="bridge-desc">
            当前集团内唯一已投产的业务数据连接器（SFTP 定时拉取 / HTTP API 分页 / HMAC Webhook / ZSTD Parquet 冷归档与 DuckDB 三重校验）运行于独立业务应用 <code>apps/reconcilex/</code> 内，遵循三层架构不将业务连接器表迁移至门户。
          </p>
        </div>
        <el-button
          type="primary"
          plain
          :disabled="!auth.hasAppEnabled('reconcilex')"
          @click="openReconcileX"
        >
          {{ auth.hasAppEnabled('reconcilex') ? '前往 ReconcileX 管理连接器' : '当前租户未开通 ReconcileX' }}
        </el-button>
      </div>
    </GlassCard>

    <div class="domain-grid">
      <GlassCard v-for="domain in dataDomains" :key="domain.code" hoverable>
        <div class="domain-head">
          <div>
            <code class="eaop-code-pill">{{ domain.path }}</code>
            <h3 class="domain-name">{{ domain.name }}</h3>
          </div>
          <ContractBadge kind="PLANNED" text="PLANNED" />
        </div>
        <p class="domain-desc">{{ domain.desc }}</p>
        <div class="domain-items">
          <span v-for="cap in domain.items" :key="cap" class="domain-chip">{{ cap }}</span>
        </div>
      </GlassCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import { EXTERNAL_PORTALS } from '@/api/contracts'
import { checkRagEngineHealthApi, listKnowledgeBasesApi, listToolsApi } from '@/api/ragMemory'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()

const m6Online = ref(false)
const kbCount = ref<number | string>('—')
const toolCount = ref<number | string>('—')

const dataDomains = [
  {
    code: 'integration',
    path: 'data/integration/',
    name: '集团数据源与连接器中心',
    desc: '未来将 ReconcileX 多协议连接器抽象为集团级数据接入底座，统一纳管 SFTP、REST、Webhook、CDC 与对象存储。',
    items: ['数据源管理', '数据连接器', '数据同步任务', 'MultiFernet 凭据托管'],
  },
  {
    code: 'metadata',
    path: 'data/metadata/',
    name: '统一元数据与数据集目录',
    desc: '构建跨业务应用的数据集、数据表 Schema 版本注册与业务口径字典，供 AI Agent 与分析系统安全检索。',
    items: ['数据集目录', '数据表 Schema', '业务指标口径', '租户资产权限'],
  },
  {
    code: 'quality',
    path: 'data/quality/',
    name: '数据质量监测中心',
    desc: '建立跨系统完整性、唯一性、及时性与金额守恒校验规则集，输出真实数据质量评分与异常告警。',
    items: ['质量规则库', '空值/重复监控', '异常波动告警', '质量报告'],
  },
  {
    code: 'lineage',
    path: 'data/lineage/',
    name: '端到端数据血缘与治理',
    desc: '追踪原始账单/业务流从接入、标准化、计算到冷归档与 AI 知识切片的全链路字段级血缘与合规生命周期。',
    items: ['表级/字段级血缘', '冷热分层策略', '合规归档治理', 'ClickHouse 扩展口'],
  },
] as const

function openReconcileX(): void {
  window.open(EXTERNAL_PORTALS.reconcilexUrl, '_blank', 'noopener,noreferrer')
}

async function loadM6Summary(): Promise<void> {
  try {
    const h = await checkRagEngineHealthApi()
    m6Online.value = h.status === 'ready' || h.status === 'ok' || h.status === 'alive'
  } catch {
    m6Online.value = false
    return
  }
  if (!m6Online.value) return
  if (auth.hasPermission('ai:kb:read')) {
    try {
      const kbs = await listKnowledgeBasesApi()
      kbCount.value = kbs.length
    } catch {
      kbCount.value = '—'
    }
  }
  if (auth.hasPermission('ai:tool:read')) {
    try {
      const tools = await listToolsApi()
      toolCount.value = tools.length
    } catch {
      toolCount.value = '—'
    }
  }
}

onMounted(() => {
  void loadM6Summary()
})
</script>

<style scoped>
.data-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.reconcilex-bridge {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}

.bridge-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.bridge-title {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 6px;
}

.bridge-desc {
  margin: 0;
  font-size: 13px;
  color: var(--eaop-text-secondary);
  max-width: 780px;
  line-height: 1.6;
}

.domain-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: 16px;
}

.domain-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}

.domain-name {
  margin: 8px 0 0;
  font-size: 15px;
  color: var(--eaop-text-primary);
}

.domain-desc {
  margin: 10px 0 12px;
  font-size: 13px;
  color: var(--eaop-text-secondary);
  line-height: 1.6;
}

.domain-items {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.domain-chip {
  font-size: 11px;
  padding: 3px 8px;
  border-radius: 6px;
  background: rgba(3, 7, 18, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  color: var(--eaop-text-secondary);
}
</style>
