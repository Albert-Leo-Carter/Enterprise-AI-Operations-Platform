<template>
  <div class="analytics-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          运营分析中心（M7 AI Observability）
          <StatusPulse v-if="obsOnline" tone="live" label="M7 观测引擎在线" />
          <ContractBadge v-else kind="NOT_CONNECTED" text="M7 Observability 暂未连接" />
        </h1>
        <p class="eaop-page-subtitle">
          对接 <code>ai/observability/</code>（端口 8099）· 多币种 Decimal(18,6) 成本总账、跨服务 Trace/Span 追踪、阈值告警规则与 Golden Dataset Eval 基准评测。
        </p>
      </div>

      <div class="filter-bar">
        <el-select
          v-if="isReadonly"
          v-model="selectedTargetTenantId"
          size="small"
          clearable
          placeholder="全集团跨子公司汇总（只读）"
          style="width: 210px"
          @change="loadOverview"
        >
          <el-option label="全集团跨子公司汇总" value="" />
          <el-option
            v-for="sub in drilldownTenants"
            :key="sub.tenant_id"
            :label="`${sub.tenant_name} (${sub.tenant_code})`"
            :value="sub.tenant_id"
          />
        </el-select>

        <el-radio-group v-model="range" size="small" @change="loadOverview">
          <el-radio-button value="24h">近 24 小时</el-radio-button>
          <el-radio-button value="7d">近 7 天</el-radio-button>
          <el-radio-button value="30d">近 30 天</el-radio-button>
        </el-radio-group>
        <el-button size="small" plain :loading="checkingHealth || loadingOverview" @click="bootstrapM7">
          刷新 M7 指标
        </el-button>
        <span class="scope-pill">租户：{{ auth.profile?.tenant_code }}</span>
      </div>
    </div>

    <el-alert
      v-if="isReadonly"
      class="hq-supervisory-banner"
      title="当前处于集团总部只读监管视角（GROUP_HQ_SUPERVISORY_VIEW）：可跨子公司查看成本总账、调用链、告警与评测结果并导出脱敏 CSV，所有写操作（新建/修改告警规则、试触发、新建数据集与运行评测）已强制禁用并由后端强拦截。"
      type="warning"
      show-icon
      :closable="false"
    />

    <el-alert
      v-if="!obsOnline && !checkingHealth"
      title="M7 AI Observability 后端暂未连接（/obs-api/health/ready 不可达）。当前不展示任何虚构成本、调用链、告警或评测数据；启动 M7 服务后点击「刷新 M7 指标」即可接入。"
      type="info"
      show-icon
      :closable="false"
    />

    <!-- Top KPI Strip -->
    <div class="analytics-kpi-grid">
      <KpiMetricCard
        label="多币种 AI 调用成本"
        :value="obsOnline && overview ? primaryCostDisplay : null"
        :subtitle="obsOnline && overview ? allCurrenciesSubtitle : 'Decimal(18,6) · ROUND_HALF_EVEN'"
        icon="Coin"
        accent="ai"
        :source-kind="obsOnline && overview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && overview ? 'M7 成本总账' : 'M7 未连接'"
      />
      <KpiMetricCard
        label="累计 Token 消耗"
        :value="obsOnline && overview ? overview.tokens.total : null"
        :subtitle="obsOnline && overview ? `输入 ${overview.tokens.input} · 输出 ${overview.tokens.output} · 缓存 ${overview.tokens.cached}` : '跨 M3/M4/M5/M6 汇总'"
        icon="Cpu"
        accent="cyan"
        :source-kind="obsOnline && overview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && overview ? 'M7 实测' : 'M7 未连接'"
      />
      <KpiMetricCard
        label="请求总量 / 全局错误率"
        :value="obsOnline && overview ? `${overview.total_requests} (${overview.error_rate_pct}%)` : null"
        :subtitle="obsOnline && overview ? `独立 Trace ${overview.unique_traces} 条 · 异常 ${overview.error_requests} 次` : '真实调用链聚合'"
        icon="TrendCharts"
        :accent="obsOnline && overview && overview.error_rate_pct > 5 ? 'danger' : 'success'"
        :source-kind="obsOnline && overview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && overview ? 'M7 实测' : 'M7 未连接'"
      />
      <KpiMetricCard
        label="端到端 P50 / P95 / P99 延迟"
        :value="obsOnline && overview ? `${overview.latency_ms.p95} ms` : null"
        :subtitle="obsOnline && overview ? `P50 ${overview.latency_ms.p50}ms · P99 ${overview.latency_ms.p99}ms · 告警 ${overview.alerts_triggered_count} 条` : '毫秒级遥测'"
        icon="Timer"
        accent="primary"
        :source-kind="obsOnline && overview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && overview ? 'M7 实测' : 'M7 未连接'"
      />
    </div>

    <!-- 4 M7 Analytics Domains + Contracts Tabbed Workbench -->
    <GlassCard>
      <el-tabs v-model="activeTab">
        <el-tab-pane label="多币种成本总账" name="cost">
          <CostLedgerPanel
            v-if="obsOnline"
            :days="rangeDays"
            :target-tenant-id="effectiveTargetTenantId"
          />
          <el-empty
            v-else
            description="M7 Observability 未在线，当前无实时多币种成本总账数据（严禁伪造假数据）"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="跨服务 Trace 追踪" name="traces" lazy>
          <TraceExplorerPanel
            v-if="obsOnline"
            :target-tenant-id="effectiveTargetTenantId"
          />
          <el-empty
            v-else
            description="M7 Observability 未在线，无法检索跨服务 Trace 调用链"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="告警规则与流水" name="alerts" lazy>
          <AlertsPanel
            v-if="obsOnline"
            :is-readonly="isReadonly"
            :can-manage-alerts="canManageAlerts"
            :target-tenant-id="effectiveTargetTenantId"
          />
          <el-empty
            v-else
            description="M7 Observability 未在线，无法管理告警规则或查看告警流水"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="Golden Dataset 与 Eval 评测" name="evaluations" lazy>
          <EvaluationsPanel
            v-if="obsOnline"
            :is-readonly="isReadonly"
            :can-manage-eval="canManageEval"
            :target-tenant-id="effectiveTargetTenantId"
          />
          <el-empty
            v-else
            description="M7 Observability 未在线，无法查看 Golden Dataset 或 Eval Run 指标看板"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="M7 接口契约" name="contracts" lazy>
          <ApiContractTable
            title="AI Observability 分析接口契约（M7 · /obs-api）"
            description="全部接口由 M7 后端基于 RS256 JWT 与 PG16 7 表 FORCE RLS 强制租户隔离，3 张核心流水表启用 Append-Only 触发器，Redis 7 采用 Fail-Closed 策略。"
            :contracts="contracts"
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
import ApiContractTable from '@/components/ApiContractTable.vue'
import CostLedgerPanel from './components/CostLedgerPanel.vue'
import TraceExplorerPanel from './components/TraceExplorerPanel.vue'
import AlertsPanel from './components/AlertsPanel.vue'
import EvaluationsPanel from './components/EvaluationsPanel.vue'
import { OBSERVABILITY_CONTRACTS } from '@/api/contracts'
import { checkObsHealthApi, getObsOverviewApi } from '@/api/observability'
import { useAuthStore } from '@/stores/auth'
import type { ObsOverviewData } from '@/types/observability'

const auth = useAuthStore()
const contracts = OBSERVABILITY_CONTRACTS

const range = ref<'24h' | '7d' | '30d'>('7d')
const activeTab = ref<'cost' | 'traces' | 'alerts' | 'evaluations' | 'contracts'>('cost')
const selectedTargetTenantId = ref('')
const checkingHealth = ref(false)
const loadingOverview = ref(false)
const obsOnline = ref(false)
const overview = ref<ObsOverviewData | null>(null)

const isReadonly = computed(
  () => auth.isSupervisory || (auth.profile?.roles ?? []).includes('GROUP_HQ_SUPERVISORY_VIEW')
)

const drilldownTenants = computed(() =>
  (auth.profile?.available_tenants ?? []).filter((t) => t.tenant_type === 'SUBSIDIARY')
)

const effectiveTargetTenantId = computed(() =>
  isReadonly.value && selectedTargetTenantId.value ? selectedTargetTenantId.value : undefined
)

const rangeHours = computed(() => (range.value === '24h' ? 24 : range.value === '7d' ? 168 : 720))
const rangeDays = computed(() => (range.value === '24h' ? 1 : range.value === '7d' ? 7 : 30))

const canManageAlerts = computed(() => {
  if (isReadonly.value) return false
  const roles = auth.profile?.roles ?? []
  return (
    auth.hasPermission('ai:obs:alert:manage') ||
    roles.some((r) => ['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN'].includes(r))
  )
})

const canManageEval = computed(() => {
  if (isReadonly.value) return false
  const roles = auth.profile?.roles ?? []
  return (
    auth.hasPermission('ai:obs:eval:manage') ||
    roles.some((r) =>
      [
        'PLATFORM_SUPER_ADMIN',
        'GROUP_ADMIN',
        'TENANT_ADMIN',
        'FINANCE_OPERATOR',
        'BUSINESS_OPERATOR',
        'AGENT_OPERATOR',
        'TENANT_OPERATOR',
      ].includes(r)
    )
  )
})

const costEntries = computed(() => Object.entries(overview.value?.cost_by_currency ?? {}))

const primaryCostDisplay = computed(() => {
  if (costEntries.value.length === 0) return '0.000000'
  const [curr, amt] = costEntries.value[0]
  return `${amt} ${curr}`
})

const allCurrenciesSubtitle = computed(() => {
  if (costEntries.value.length === 0) return '暂无计费流水（严格按币种独立核算）'
  return costEntries.value.map(([c, v]) => `${c}: ${v}`).join(' · ')
})

async function loadOverview(): Promise<void> {
  if (!obsOnline.value) return
  loadingOverview.value = true
  try {
    overview.value = await getObsOverviewApi({
      window_hours: rangeHours.value,
      target_tenant_id: effectiveTargetTenantId.value,
    })
  } catch {
    overview.value = null
  } finally {
    loadingOverview.value = false
  }
}

async function bootstrapM7(): Promise<void> {
  checkingHealth.value = true
  try {
    const h = await checkObsHealthApi()
    obsOnline.value = h.status === 'ready' || h.status === 'degraded'
  } catch {
    obsOnline.value = false
    overview.value = null
  } finally {
    checkingHealth.value = false
  }
  if (obsOnline.value) {
    await loadOverview()
  }
}

onMounted(() => {
  void bootstrapM7()
})
</script>

<style scoped>
.analytics-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.filter-bar {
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

.analytics-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 14px;
}
</style>
