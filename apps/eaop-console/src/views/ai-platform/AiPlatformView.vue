<template>
  <div class="ai-platform-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          AI 智能平台 · 统一大模型网关
          <StatusPulse
            v-if="gatewayOnline"
            tone="live"
            label="Model Gateway 在线"
          />
          <ContractBadge
            v-else
            kind="NOT_CONNECTED"
            text="Model Gateway 未连接 · 请启动 /ai-api"
          />
        </h1>
        <p class="eaop-page-subtitle">
          第二层 <code>ai/model-gateway/</code> · 多厂商协议适配、MultiFernet 密钥保险库、8 种智能路由与熔断降级、Redis 滑动窗口限流与 Decimal(18,6) 多币种核算。
        </p>
      </div>
      <div class="header-actions">
        <el-tag v-if="auth.isSupervisory" size="small" type="warning" effect="plain">
          总部监管只读模式
        </el-tag>
        <el-button size="small" type="primary" plain :loading="loading" @click="loadAll">
          刷新网关数据
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="!gatewayOnline && !loading"
      title="统一模型网关 (/ai-api) 当前暂不可达"
      type="warning"
      show-icon
      :closable="false"
      description="当前环境未检测到运行中的 EAOP Model Gateway 实例；为严守零虚构数据红线，所有指标与表格保持真实空态。启动 ai/model-gateway 并配置 /ai-api 代理后点击「刷新网关数据」即可实时接管。"
    />

    <el-alert
      v-else-if="loadError"
      :title="loadError"
      type="error"
      show-icon
      :closable="false"
    />

    <!-- Live Model Gateway KPI Strip -->
    <div class="telemetry-strip">
      <KpiMetricCard
        label="模型供应商"
        :value="gatewayOnline ? providers.length : null"
        unit="家"
        subtitle="OpenAI / Qwen / DeepSeek / Gemini / Claude / vLLM / Ollama"
        icon="Connection"
        accent="ai"
        :source-kind="gatewayOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="gatewayOnline ? 'Model Gateway' : '未连接'"
      />
      <KpiMetricCard
        label="已注册活跃模型"
        :value="gatewayOnline ? activeModelsCount : null"
        :unit="gatewayOnline ? `/ ${models.length}` : ''"
        subtitle="CHAT / EMBEDDING / RERANK"
        icon="Cpu"
        accent="primary"
        :source-kind="gatewayOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="gatewayOnline ? 'Model Gateway' : '未连接'"
      />
      <KpiMetricCard
        :label="`模型调用量（近 ${analyticsDays} 天）`"
        :value="gatewayOnline && analytics ? analytics.summary.total_calls : null"
        unit="次"
        :subtitle="gatewayOnline && analytics ? `失败率 ${analytics.summary.failure_rate_pct}% · 降级 ${analytics.summary.fallback_calls} 次` : '实时调用统计'"
        icon="Odometer"
        accent="cyan"
        :source-kind="gatewayOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="gatewayOnline ? '实测统计' : '未连接'"
      />
      <KpiMetricCard
        :label="`Token 消耗（近 ${analyticsDays} 天）`"
        :value="gatewayOnline && analytics ? analytics.summary.total_tokens : null"
        :subtitle="gatewayOnline ? multiCurrencyCostSummary : 'Decimal(18,6) 按币种分列'"
        icon="Coin"
        accent="ai"
        :source-kind="gatewayOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="gatewayOnline ? '多币种核算' : '未连接'"
      />
      <KpiMetricCard
        label="平均网关响应延迟"
        :value="gatewayOnline && analytics ? analytics.summary.avg_latency_ms : null"
        unit="ms"
        :subtitle="gatewayOnline ? `路由策略 ${policies.length} 条 · 配额 ${quotas.length} 项` : '实时平均耗时'"
        icon="Timer"
        accent="success"
        :source-kind="gatewayOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="gatewayOnline ? '实时观测' : '未连接'"
      />
    </div>

    <!-- Three Model Type Readiness & Guidance Strip -->
    <section class="readiness-strip" data-testid="model-type-readiness-bar">
      <div class="readiness-head">
        <div class="readiness-title-group">
          <span class="readiness-title">三类模型接入状态与防混选指引</span>
          <span class="readiness-subtitle">
            在 Console 填一次 Key 即填即用；大语言模型（Chat）、向量模型（Embedding）与重排模型（Rerank）协议不同，请按需配齐、切勿混用。
          </span>
        </div>
        <el-button
          v-if="gatewayOnline"
          size="small"
          type="primary"
          plain
          @click="activeTab = 'models'"
        >
          前往模型注册中心
        </el-button>
      </div>

      <div class="readiness-cards">
        <div
          v-for="item in modelTypeReadiness"
          :key="item.meta.type"
          class="readiness-card"
          :class="{
            'is-missing': gatewayOnline && item.activeCount === 0,
            'is-ready': gatewayOnline && item.activeCount > 0,
          }"
          :data-testid="`readiness-card-${item.meta.code}`"
        >
          <div class="readiness-card-top">
            <ModelTypeBadge :model-type="item.meta.type" />
            <span v-if="gatewayOnline" class="readiness-count tabular-num">
              已启用 <strong>{{ item.activeCount }}</strong> 个
              <span v-if="item.totalCount > item.activeCount" class="muted-inline">
                / 共 {{ item.totalCount }}
              </span>
            </span>
            <span v-else class="readiness-count muted-inline">等待连接网关</span>
          </div>
          <p class="readiness-usage">{{ item.meta.usageDescription }}</p>
          <div v-if="gatewayOnline && item.activeCount === 0" class="readiness-impact">
            影响提示：{{ item.meta.missingImpact }}
          </div>
          <div v-else-if="gatewayOnline" class="readiness-ok">
            已就绪 · 常见示例：{{ item.meta.examples.slice(0, 3).join(' / ') }}
          </div>
          <div v-else class="readiness-examples">
            常见示例：{{ item.meta.examples.slice(0, 3).join(' / ') }}
          </div>
        </div>
      </div>
    </section>

    <GlassCard variant="ai">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="1. 供应商管理" name="providers">
          <ProvidersPanel :providers="providers" :can-manage="canManage" @refresh="loadAll" />
        </el-tab-pane>

        <el-tab-pane label="2. 模型注册中心" name="models" lazy>
          <ModelsRegistryPanel
            :models="models"
            :providers="providers"
            :can-manage="canManage"
            @refresh="loadAll"
          />
        </el-tab-pane>

        <el-tab-pane label="3. 模型路由策略" name="routing" lazy>
          <RoutingPoliciesPanel
            :policies="policies"
            :models="models"
            :can-manage="canManage"
            @refresh="loadAll"
          />
        </el-tab-pane>

        <el-tab-pane label="4. API Key 保险库" name="keys" lazy>
          <ApiKeysPanel
            :api-keys="apiKeys"
            :key-audits="keyAudits"
            :providers="providers"
            :can-manage="canManage"
            @refresh="loadAll"
          />
        </el-tab-pane>

        <el-tab-pane label="5/6. Token 与多币种成本" name="analytics" lazy>
          <AnalyticsCostPanel
            v-if="activeTab === 'analytics'"
            :analytics="analytics"
            :days="analyticsDays"
            @update:days="handleDaysChange"
            @refresh="loadAnalyticsOnly"
          />
        </el-tab-pane>

        <el-tab-pane label="7. 模型健康监控" name="health" lazy>
          <HealthMonitorPanel :snapshot="healthSnapshot" @refresh="loadHealthOnly" />
        </el-tab-pane>

        <el-tab-pane label="8. 调用日志" name="logs" lazy>
          <CallLogsPanel :logs-page="callLogs" @query="loadCallLogs" />
        </el-tab-pane>

        <el-tab-pane label="9. 租户配额管理" name="quotas" lazy>
          <QuotasPanel :quotas="quotas" :can-manage="canManage" @refresh="loadAll" />
        </el-tab-pane>

        <el-tab-pane label="在线推理 / SSE 调测" name="playground" lazy>
          <InvokePlaygroundPanel
            :models="models"
            :policies="policies"
            :can-invoke="canInvoke"
            @invoked="handlePostInvoke"
          />
        </el-tab-pane>
      </el-tabs>
    </GlassCard>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import ModelTypeBadge from './components/ModelTypeBadge.vue'
import ProvidersPanel from './components/ProvidersPanel.vue'
import ModelsRegistryPanel from './components/ModelsRegistryPanel.vue'
import RoutingPoliciesPanel from './components/RoutingPoliciesPanel.vue'
import ApiKeysPanel from './components/ApiKeysPanel.vue'
import AnalyticsCostPanel from './components/AnalyticsCostPanel.vue'
import HealthMonitorPanel from './components/HealthMonitorPanel.vue'
import CallLogsPanel from './components/CallLogsPanel.vue'
import QuotasPanel from './components/QuotasPanel.vue'
import InvokePlaygroundPanel from './components/InvokePlaygroundPanel.vue'
import {
  checkAiGatewayHealthApi,
  getHealthMonitorApi,
  getUsageCostAnalyticsApi,
  listApiKeysApi,
  listCallLogsApi,
  listKeyAccessAuditsApi,
  listModelsApi,
  listProvidersApi,
  listQuotasApi,
  listRoutingPoliciesApi,
} from '@/api/aiGateway'
import { extractErrorMessage } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import { useConsoleStore } from '@/stores/console'
import { MODEL_TYPE_LIST, normalizeModelType } from '@/constants/modelTypeGuidance'
import type {
  GatewayApiKey,
  GatewayCallLogsPage,
  GatewayHealthMonitorSnapshot,
  GatewayKeyAccessAudit,
  GatewayModel,
  GatewayProvider,
  GatewayQuota,
  GatewayRoutingPolicy,
  GatewayUsageCostAnalytics,
} from '@/types/aiGateway'

const auth = useAuthStore()
const ui = useConsoleStore()

const activeTab = ref('providers')
const loading = ref(false)
const gatewayOnline = ref(false)
const loadError = ref('')
const analyticsDays = ref(30)

const providers = ref<GatewayProvider[]>([])
const models = ref<GatewayModel[]>([])
const policies = ref<GatewayRoutingPolicy[]>([])
const apiKeys = ref<GatewayApiKey[]>([])
const keyAudits = ref<GatewayKeyAccessAudit[]>([])
const quotas = ref<GatewayQuota[]>([])
const analytics = ref<GatewayUsageCostAnalytics | null>(null)
const healthSnapshot = ref<GatewayHealthMonitorSnapshot | null>(null)
const callLogs = ref<GatewayCallLogsPage>({ items: [], total: 0, page: 1, page_size: 20 })

// UI-level permission hint mirroring backend `ai/model-gateway/app/core/iam_auth.py` (backend ALWAYS enforces final check)
const canManage = computed(() => {
  if (auth.isSupervisory) return false
  if (auth.hasPermission('ai:model:manage')) return true
  const roles = auth.profile?.roles ?? []
  return roles.some((r) => ['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN'].includes(r))
})

const canInvoke = computed(() => {
  if (auth.isSupervisory) return false
  if (auth.hasPermission('ai:model:invoke')) return true
  const roles = auth.profile?.roles ?? []
  if (roles.some((r) => ['PLATFORM_SECURITY_AUDITOR', 'GROUP_AUDITOR', 'AUDITOR'].includes(r))) return false
  return roles.length > 0
})

const activeModelsCount = computed(() => models.value.filter((m) => m.status === 'ACTIVE').length)

const modelTypeReadiness = computed(() =>
  MODEL_TYPE_LIST.map((meta) => {
    const matched = models.value.filter((m) => normalizeModelType(m.model_type) === meta.type)
    const activeCount = matched.filter((m) => m.status === 'ACTIVE').length
    return {
      meta,
      totalCount: matched.length,
      activeCount,
    }
  })
)

const multiCurrencyCostSummary = computed(() => {
  const entries = Object.entries(analytics.value?.summary.costs_by_currency ?? {})
  if (entries.length === 0) return '暂无计费成本（严格按币种分列）'
  return entries.map(([curr, amt]) => `${amt} ${curr}`).join(' · ')
})

async function loadAnalyticsOnly(): Promise<void> {
  if (!gatewayOnline.value) return
  try {
    analytics.value = await getUsageCostAnalyticsApi(analyticsDays.value)
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载 Token 与成本统计失败')
  }
}

async function loadHealthOnly(): Promise<void> {
  if (!gatewayOnline.value) return
  try {
    healthSnapshot.value = await getHealthMonitorApi()
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载模型健康监控失败')
  }
}

async function loadCallLogs(params: { status?: string; page: number }): Promise<void> {
  if (!gatewayOnline.value) return
  try {
    callLogs.value = await listCallLogsApi({
      status: params.status,
      page: params.page,
      page_size: 20,
    })
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载调用日志失败')
  }
}

async function handleDaysChange(nextDays: number): Promise<void> {
  analyticsDays.value = nextDays
  await loadAnalyticsOnly()
}

async function handlePostInvoke(): Promise<void> {
  await Promise.allSettled([
    loadAnalyticsOnly(),
    loadHealthOnly(),
    loadCallLogs({ page: 1 }),
    listKeyAccessAuditsApi(50).then((rows) => {
      keyAudits.value = rows
    }),
  ])
}

async function loadAll(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const h = await checkAiGatewayHealthApi()
    gatewayOnline.value = h.status === 'ready' || h.status === 'degraded'
  } catch {
    gatewayOnline.value = false
    providers.value = []
    models.value = []
    policies.value = []
    apiKeys.value = []
    keyAudits.value = []
    quotas.value = []
    analytics.value = null
    healthSnapshot.value = null
    callLogs.value = { items: [], total: 0, page: 1, page_size: 20 }
    loading.value = false
    return
  }

  const errors: string[] = []
  await Promise.allSettled([
    listProvidersApi()
      .then((res) => {
        providers.value = res
      })
      .catch((e) => errors.push(`供应商: ${extractErrorMessage(e)}`)),
    listModelsApi()
      .then((res) => {
        models.value = res
      })
      .catch((e) => errors.push(`模型: ${extractErrorMessage(e)}`)),
    listRoutingPoliciesApi()
      .then((res) => {
        policies.value = res
      })
      .catch((e) => errors.push(`路由: ${extractErrorMessage(e)}`)),
    listApiKeysApi()
      .then((res) => {
        apiKeys.value = res
      })
      .catch((e) => errors.push(`密钥: ${extractErrorMessage(e)}`)),
    listKeyAccessAuditsApi(50)
      .then((res) => {
        keyAudits.value = res
      })
      .catch(() => {
        keyAudits.value = []
      }),
    listQuotasApi()
      .then((res) => {
        quotas.value = res
      })
      .catch((e) => errors.push(`配额: ${extractErrorMessage(e)}`)),
    getUsageCostAnalyticsApi(analyticsDays.value)
      .then((res) => {
        analytics.value = res
      })
      .catch(() => {
        analytics.value = null
      }),
    getHealthMonitorApi()
      .then((res) => {
        healthSnapshot.value = res
      })
      .catch(() => {
        healthSnapshot.value = null
      }),
    listCallLogsApi({ page: 1, page_size: 20 })
      .then((res) => {
        callLogs.value = res
      })
      .catch(() => {
        callLogs.value = { items: [], total: 0, page: 1, page_size: 20 }
      }),
  ])

  if (errors.length > 0) {
    loadError.value = `部分模型网关接口返回异常：${errors.join('；')}`
  }
  loading.value = false
  void ui.refreshHealth()
}

onMounted(() => {
  void loadAll()
})
</script>

<style scoped>
.ai-platform-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.telemetry-strip {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 14px;
}
.readiness-strip {
  padding: 14px 16px;
  border-radius: 12px;
  background: rgba(15, 23, 42, 0.56);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.readiness-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.readiness-title-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.readiness-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}
.readiness-subtitle {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
.readiness-cards {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.readiness-card {
  padding: 12px;
  border-radius: 10px;
  background: rgba(2, 6, 23, 0.48);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.readiness-card.is-missing {
  border-color: rgba(251, 191, 36, 0.48);
  background: rgba(251, 191, 36, 0.06);
}
.readiness-card.is-ready {
  border-color: rgba(52, 211, 153, 0.32);
}
.readiness-card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.readiness-count {
  font-size: 12px;
  color: var(--eaop-text-primary);
}
.muted-inline {
  color: var(--eaop-text-muted);
}
.readiness-usage {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--eaop-text-secondary);
}
.readiness-impact {
  font-size: 11.5px;
  line-height: 1.45;
  color: #fbbf24;
  padding: 6px 8px;
  border-radius: 6px;
  background: rgba(251, 191, 36, 0.1);
  border: 1px solid rgba(251, 191, 36, 0.28);
}
.readiness-ok {
  font-size: 11.5px;
  color: #34d399;
}
.readiness-examples {
  font-size: 11.5px;
  color: var(--eaop-text-muted);
}
@media (max-width: 1024px) {
  .readiness-cards {
    grid-template-columns: 1fr;
  }
}
</style>
