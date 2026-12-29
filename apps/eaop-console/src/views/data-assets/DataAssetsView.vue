<template>
  <div class="data-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          企业统一数据平台与资产中心
          <StatusPulse v-if="dataOnline" tone="live" label="Phase 4 统一数据平台在线" />
          <ContractBadge v-else kind="NOT_CONNECTED" text="数据平台引擎暂未连接" />
        </h1>
        <p class="eaop-page-subtitle">
          对接第二层 <code>data/</code>（<code>/data-api</code> · 端口 8093 · PG16 13 表 <code>FORCE RLS</code>）五大数据子域（数据集成 / 统一元数据 / 数据治理 / DuckDB 数据质量 / 血缘图谱）与 M6 知识工具底座。
        </p>
      </div>

      <div class="header-actions">
        <el-button size="small" plain :loading="checkingHealth" @click="bootstrapDataPlatform">
          刷新状态
        </el-button>
        <span class="scope-pill">租户：{{ auth.profile?.tenant_code || '—' }}</span>
      </div>
    </div>

    <el-alert
      v-if="isReadonly"
      class="hq-supervisory-banner"
      title="当前处于集团总部只读监管视角（GROUP_HQ_SUPERVISORY_VIEW）：可跨子公司只读查看连接器、元数据目录、治理策略与审计流水、质量探查趋势及血缘溯源，所有写操作（登记连接器/触发同步/登记或更新资产/新建治理策略/新建质量规则/执行探查/登记血缘节点与边）已强制禁用并由后端 RLS 双重拦截。"
      type="warning"
      show-icon
      :closable="false"
    />

    <el-alert
      v-if="!dataOnline && !checkingHealth"
      title="Phase 4 企业统一数据平台后端暂未连接（/data-api/health/ready 不可达）。当前不展示任何虚构连接器、资产或质量评分；启动 eaop-data-platform-api (:8093) 后点击「刷新状态」即可接入。"
      type="info"
      show-icon
      :closable="false"
    />

    <!-- Real KPI Cards -->
    <div class="data-kpi-grid">
      <KpiMetricCard
        label="已登记连接器"
        :value="dataOnline ? integrationSummary.connectorsTotal : null"
        unit="个"
        :subtitle="dataOnline ? `历史同步任务 ${integrationSummary.syncRunsTotal} 次` : 'SFTP / HTTP / DB + SSRF 防护'"
        icon="Connection"
        accent="primary"
        :source-kind="dataOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="dataOnline ? 'Data 实测' : '未连接'"
      />
      <KpiMetricCard
        label="统一元数据资产"
        :value="dataOnline ? metadataSummary.assetsTotal : null"
        unit="张"
        :subtitle="dataOnline ? `RESTRICTED_PII 资产 ${metadataSummary.restrictedPiiCount} 张` : '库/表/字段目录与版本快照'"
        icon="Coin"
        accent="cyan"
        :source-kind="dataOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="dataOnline ? 'Data 实测' : '未连接'"
      />
      <KpiMetricCard
        label="治理策略与审计"
        :value="dataOnline ? governanceSummary.policiesTotal : null"
        unit="条"
        :subtitle="dataOnline ? `不可变治理审计流水 ${governanceSummary.auditEventsTotal} 条` : '分级脱敏 + 跨租户共享评估'"
        icon="Lock"
        accent="warning"
        :source-kind="dataOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="dataOnline ? 'Data 实测' : '未连接'"
      />
      <KpiMetricCard
        label="最新质量综合评分"
        :value="dataOnline && qualitySummary.latestScore !== null ? `${(Number(qualitySummary.latestScore) * 100).toFixed(1)}%` : null"
        unit=""
        :subtitle="dataOnline ? `已配置规则 ${qualitySummary.rulesTotal} 条 · 探查 ${qualitySummary.runsTotal} 次` : 'DuckDB 实时探查 · 5 类规则'"
        icon="DataAnalysis"
        accent="ai"
        :source-kind="dataOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="dataOnline ? 'DuckDB 实测' : '未连接'"
      />
    </div>

    <!-- Main 5-Subdomain Enterprise Data Platform Workbench -->
    <GlassCard>
      <el-tabs v-model="activeTab">
        <el-tab-pane label="数据集成" name="integration">
          <DataIntegrationPanel
            v-if="dataOnline"
            ref="integrationPanelRef"
            :is-readonly="isReadonly"
            :can-manage="canManageIntegration"
            :can-execute="canExecuteIntegration"
            @summary-updated="onIntegrationSummary"
          />
          <el-empty
            v-else
            description="数据平台后端暂未在线，当前无实时连接器与同步任务数据（严禁伪造假数据）"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="统一元数据" name="metadata">
          <DataMetadataPanel
            v-if="dataOnline"
            ref="metadataPanelRef"
            :is-readonly="isReadonly"
            :can-manage="canManageMetadata"
            @summary-updated="onMetadataSummary"
          />
          <el-empty
            v-else
            description="数据平台后端暂未在线，无法检索库/表/字段目录与 PII 敏感分级"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="数据治理" name="governance">
          <DataGovernancePanel
            v-if="dataOnline"
            ref="governancePanelRef"
            :is-readonly="isReadonly"
            :can-manage="canManageGovernance"
            @summary-updated="onGovernanceSummary"
          />
          <el-empty
            v-else
            description="数据平台后端暂未在线，无法加载分级脱敏策略、共享评估与不可变治理审计流水"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="数据质量" name="quality">
          <DataQualityPanel
            v-if="dataOnline"
            ref="qualityPanelRef"
            :is-readonly="isReadonly"
            :can-manage="canManageQuality"
            :can-execute="canExecuteQuality"
            @summary-updated="onQualitySummary"
          />
          <el-empty
            v-else
            description="数据平台后端暂未在线，无法加载质量规则与 DuckDB 探查评分趋势"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="血缘图谱" name="lineage">
          <DataLineagePanel
            v-if="dataOnline"
            :is-readonly="isReadonly"
            :can-manage="canManageLineage"
          />
          <el-empty
            v-else
            description="数据平台后端暂未在线，无法登记或追踪表/字段级血缘图谱"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="接口契约（/data-api）" name="contracts" lazy>
          <ApiContractTable
            title="Phase 4 企业统一数据平台接口契约（/data-api · :8093）"
            description="全部接口由 eaop-data-platform-api 基于 RS256 JWKS 与 PG16 13 表 FORCE RLS 强制租户隔离，治理审计与质量探查日志启用 Append-Only 触发器，Redis (eaop:data:) 默认 Fail-Closed。"
            :contracts="contracts"
          />
        </el-tab-pane>
      </el-tabs>
    </GlassCard>

    <!-- Preserved Live M6 Knowledge & Tool Registry Assets Entry -->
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
            已投产的业务数据连接器（SFTP 定时拉取 / HTTP API 分页 / HMAC Webhook / ZSTD Parquet 冷归档与 DuckDB 三重校验）运行于独立业务应用 <code>apps/reconcilex/</code> 内，遵循三层架构不将业务连接器表迁移至门户。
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
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import ApiContractTable from '@/components/ApiContractTable.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import GlassCard from '@/components/GlassCard.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import DataGovernancePanel from './components/DataGovernancePanel.vue'
import DataIntegrationPanel from './components/DataIntegrationPanel.vue'
import DataLineagePanel from './components/DataLineagePanel.vue'
import DataMetadataPanel from './components/DataMetadataPanel.vue'
import DataQualityPanel from './components/DataQualityPanel.vue'
import { DATA_PLATFORM_CONTRACTS, EXTERNAL_PORTALS } from '@/api/contracts'
import { checkDataPlatformHealthApi } from '@/api/dataPlatform'
import { checkRagEngineHealthApi, listKnowledgeBasesApi, listToolsApi } from '@/api/ragMemory'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()
const contracts = DATA_PLATFORM_CONTRACTS

const activeTab = ref<'integration' | 'metadata' | 'governance' | 'quality' | 'lineage' | 'contracts'>('integration')
const checkingHealth = ref(false)
const dataOnline = ref(false)

const integrationPanelRef = ref<InstanceType<typeof DataIntegrationPanel> | null>(null)
const metadataPanelRef = ref<InstanceType<typeof DataMetadataPanel> | null>(null)
const governancePanelRef = ref<InstanceType<typeof DataGovernancePanel> | null>(null)
const qualityPanelRef = ref<InstanceType<typeof DataQualityPanel> | null>(null)

const integrationSummary = reactive({ connectorsTotal: 0, syncRunsTotal: 0 })
const metadataSummary = reactive({ assetsTotal: 0, restrictedPiiCount: 0 })
const governanceSummary = reactive({ policiesTotal: 0, auditEventsTotal: 0 })
const qualitySummary = reactive<{ rulesTotal: number; runsTotal: number; latestScore: string | null }>({
  rulesTotal: 0,
  runsTotal: 0,
  latestScore: null,
})

const m6Online = ref(false)
const kbCount = ref<number | string>('—')
const toolCount = ref<number | string>('—')

const ADMIN_ROLES = ['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN', 'DATA_PLATFORM_ADMIN']
const STEWARD_ROLES = ['DATA_STEWARD', 'DATA_GOVERNANCE_OFFICER']
const ENGINEER_ROLES = ['DATA_ENGINEER', 'DATA_OPERATOR', 'TENANT_OPERATOR', 'BUSINESS_OPERATOR']
const ANALYST_ROLES = ['DATA_ANALYST', 'SYSTEM_AI_AGENT']

const isReadonly = computed(
  () => auth.isSupervisory || (auth.profile?.roles ?? []).includes('GROUP_HQ_SUPERVISORY_VIEW')
)
const userRoles = computed(() => auth.profile?.roles ?? [])

const canManageIntegration = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('data:integration:manage') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || ENGINEER_ROLES.includes(r))
  )
})

const canExecuteIntegration = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('data:integration:execute') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || ENGINEER_ROLES.includes(r))
  )
})

const canManageMetadata = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('data:metadata:manage') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || STEWARD_ROLES.includes(r) || ENGINEER_ROLES.includes(r))
  )
})

const canManageGovernance = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('data:governance:manage') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || STEWARD_ROLES.includes(r))
  )
})

const canManageQuality = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('data:quality:manage') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || STEWARD_ROLES.includes(r) || ENGINEER_ROLES.includes(r))
  )
})

const canExecuteQuality = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('data:quality:execute') ||
    userRoles.value.some(
      (r) => ADMIN_ROLES.includes(r) || STEWARD_ROLES.includes(r) || ENGINEER_ROLES.includes(r) || ANALYST_ROLES.includes(r)
    )
  )
})

const canManageLineage = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('data:lineage:manage') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || STEWARD_ROLES.includes(r) || ENGINEER_ROLES.includes(r))
  )
})

function onIntegrationSummary(payload: { connectorsTotal: number; syncRunsTotal: number }): void {
  integrationSummary.connectorsTotal = payload.connectorsTotal
  integrationSummary.syncRunsTotal = payload.syncRunsTotal
}

function onMetadataSummary(payload: { assetsTotal: number; restrictedPiiCount: number }): void {
  metadataSummary.assetsTotal = payload.assetsTotal
  metadataSummary.restrictedPiiCount = payload.restrictedPiiCount
}

function onGovernanceSummary(payload: { policiesTotal: number; auditEventsTotal: number }): void {
  governanceSummary.policiesTotal = payload.policiesTotal
  governanceSummary.auditEventsTotal = payload.auditEventsTotal
}

function onQualitySummary(payload: { rulesTotal: number; runsTotal: number; latestScore: string | null }): void {
  qualitySummary.rulesTotal = payload.rulesTotal
  qualitySummary.runsTotal = payload.runsTotal
  qualitySummary.latestScore = payload.latestScore
}

function openReconcileX(): void {
  window.open(EXTERNAL_PORTALS.reconcilexUrl, '_blank', 'noopener,noreferrer')
}

async function bootstrapDataPlatform(): Promise<void> {
  checkingHealth.value = true
  try {
    const h = await checkDataPlatformHealthApi()
    dataOnline.value = h.status === 'ready' || h.status === 'ok' || h.status === 'degraded' || h.status === 'alive'
  } catch {
    dataOnline.value = false
    integrationSummary.connectorsTotal = 0
    integrationSummary.syncRunsTotal = 0
    metadataSummary.assetsTotal = 0
    metadataSummary.restrictedPiiCount = 0
    governanceSummary.policiesTotal = 0
    governanceSummary.auditEventsTotal = 0
    qualitySummary.rulesTotal = 0
    qualitySummary.runsTotal = 0
    qualitySummary.latestScore = null
  } finally {
    checkingHealth.value = false
  }

  if (dataOnline.value) {
    await Promise.all([
      integrationPanelRef.value?.refreshAll(),
      metadataPanelRef.value?.loadAssets(),
      governancePanelRef.value?.refreshAll(),
      qualityPanelRef.value?.refreshAll(),
    ])
  }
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
  void bootstrapDataPlatform()
  void loadM6Summary()
})
</script>

<style scoped>
.data-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.scope-pill {
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 6px;
  background: rgba(15, 28, 56, 0.72);
  border: 1px solid var(--eaop-border-subtle);
  color: var(--eaop-text-secondary);
}

.data-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 14px;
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
</style>
