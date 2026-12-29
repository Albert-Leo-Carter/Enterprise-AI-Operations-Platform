<template>
  <div class="dashboard-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          集团运营总览驾驶舱
          <StatusPulse :tone="iamHealthy ? 'live' : 'warning'" :label="iamHealthy ? '控制面在线' : '检测中'" />
          <StatusPulse v-if="obsOnline" tone="live" label="M7 观测在线" />
          <ContractBadge v-else kind="NOT_CONNECTED" text="M7 Observability 暂未连接" />
        </h1>
        <p class="eaop-page-subtitle">
          EAOP Enterprise Intelligence Center · 融合 IAM 治理、M3 模型网关、M4 Agent 与 M7 统一 AI Observability 实时遥测，零虚构统计。
        </p>
      </div>

      <div class="header-controls">
        <el-select
          v-if="isHqSupervisory"
          v-model="selectedTargetTenantId"
          size="small"
          clearable
          placeholder="全集团跨子公司汇总（只读）"
          style="width: 220px"
          @change="loadObservabilityTelemetry"
        >
          <el-option label="全集团跨子公司汇总" value="" />
          <el-option
            v-for="sub in drilldownTenants"
            :key="sub.tenant_id"
            :label="`${sub.tenant_name} (${sub.tenant_code})`"
            :value="sub.tenant_id"
          />
        </el-select>

        <el-radio-group v-model="timeWindow" size="small" @change="handleWindowChange">
          <el-radio-button value="realtime">实时快照</el-radio-button>
          <el-radio-button value="24h">近 24 小时</el-radio-button>
          <el-radio-button value="7d">近 7 天</el-radio-button>
          <el-radio-button value="30d">近 30 天</el-radio-button>
        </el-radio-group>
        <el-button size="small" type="primary" plain :loading="loading" @click="loadDashboard">
          刷新实时遥测
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="isHqSupervisory"
      class="hq-supervisory-banner"
      title="当前处于集团总部只读监管视角（GROUP_HQ_SUPERVISORY_VIEW）：支持跨子公司只读聚合与按子公司下钻观测，所有写操作已由前端禁用并由后端强拦截（403）。"
      type="warning"
      show-icon
      :closable="false"
    />

    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      :closable="false"
    >
      <template #default>
        <el-button size="small" type="danger" plain @click="loadDashboard" style="margin-top: 6px">
          立即重试加载
        </el-button>
      </template>
    </el-alert>

    <!-- Primary Real Live Telemetry KPI Strip -->
    <div class="kpi-section-label">
      <span>核心集团治理与接入指标（当前快照 / 累计口径 · 不受时间窗口过滤）</span>
      <span class="tabular-num" v-if="lastUpdatedAt">最后同步：{{ formatDateTime(lastUpdatedAt) }}</span>
    </div>
    <div class="kpi-grid-6">
      <KpiMetricCard
        label="集团/租户组织节点"
        :value="orgCount"
        unit="个"
        :subtitle="orgCount !== null ? '当前快照 · 活跃组织数' : '需 iam:org:read 权限'"
        icon="Share"
        accent="primary"
        :source-kind="orgCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="orgCount !== null ? 'IAM 快照' : '权限受限'"
      />
      <KpiMetricCard
        :label="auth.isPlatform ? '平台纳管总租户' : '下属子公司数量'"
        :value="subsidiaryCount"
        unit="家"
        :subtitle="subsidiaryCount !== null ? '当前快照 · 集团层级治理' : '仅总部/平台可见'"
        icon="OfficeBuilding"
        accent="cyan"
        :source-kind="subsidiaryCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="subsidiaryCount !== null ? 'IAM 快照' : '隔离受限'"
      />
      <KpiMetricCard
        label="已接入业务系统"
        :value="liveAppCount"
        :unit="`/ ${totalAppCount} 规划`"
        subtitle="当前快照 · ReconcileX 已上线"
        icon="Grid"
        accent="success"
        source-kind="LIVE_SYSTEM"
        source-label="1 LIVE"
      />
      <KpiMetricCard
        label="待处理集团审批"
        :value="pendingApprovalCount"
        unit="单"
        :subtitle="pendingApprovalCount !== null ? '当前快照 · IAM 人员变更待审' : '需审批查看权限'"
        icon="Stamp"
        accent="warning"
        :source-kind="pendingApprovalCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="pendingApprovalCount !== null ? 'IAM 快照' : '权限受限'"
      />
      <KpiMetricCard
        label="当前租户活跃用户"
        :value="activeUsersDisplayValue"
        :unit="totalUsersCount !== null ? `/ ${totalUsersCount} 人` : ''"
        :subtitle="activeUsersSubtitle"
        icon="User"
        accent="primary"
        :source-kind="activeUsersDisplayValue !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="activeUsersDisplayValue !== null ? (activeUsersSampleOnly ? '首页样本' : 'IAM 快照') : '权限受限'"
      />
      <KpiMetricCard
        label="核心平台健康度"
        :value="iamHealthy ? 'ONLINE' : 'CHECK'"
        :subtitle="obsOnline ? 'IAM + M7 Observability 就绪' : (iamHealthy ? 'IAM 正常 · M7 待连接' : '请检查 /iam-api/health/ready')"
        icon="CircleCheck"
        :accent="iamHealthy ? 'success' : 'danger'"
        source-kind="LIVE_SYSTEM"
        source-label="实时探活"
      />
    </div>

    <!-- M7 Unified AI Observability KPI Strip -->
    <div class="kpi-section-label">
      <span>
        M7 统一 AI Observability 实时指标（{{ timeWindowLabel }} · 跨 M3/M4/M5/M6 聚合）
        <template v-if="obsOnline && obsOverview">
          · 覆盖 {{ obsOverview.observed_tenant_count }} 个租户 · {{ obsOverview.scope === 'HQ_CROSS_TENANT_READONLY' ? '总部跨租户只读' : '租户隔离口径' }}
        </template>
      </span>
      <el-button link type="primary" size="small" @click="router.push('/analytics')">
        进入运营分析中心 →
      </el-button>
    </div>
    <div class="kpi-grid-6">
      <KpiMetricCard
        label="跨模块 AI 请求量"
        :value="obsOnline && obsOverview ? obsOverview.total_requests : null"
        :unit="obsOnline && obsOverview ? '次' : ''"
        :subtitle="obsOnline && obsOverview ? `独立调用链 ${obsOverview.unique_traces} 条 · 模块 ${obsOverview.by_module.length} 个` : '契约：GET /obs-api/api/v1/ai/observability/overview'"
        icon="DataLine"
        accent="cyan"
        :source-kind="obsOnline && obsOverview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && obsOverview ? 'M7 实测' : 'M7 未连接'"
      />
      <KpiMetricCard
        label="AI 全局错误率"
        :value="obsOnline && obsOverview ? `${obsOverview.error_rate_pct}%` : null"
        :subtitle="obsOnline && obsOverview ? `异常 Span ${obsOverview.error_requests} 次 · 幻觉率 ${(obsOverview.avg_hallucination_rate * 100).toFixed(2)}%` : '基于 M7 Trace Span 真实统计'"
        icon="Warning"
        :accent="obsOnline && obsOverview && obsOverview.error_rate_pct > 5 ? 'danger' : 'success'"
        :source-kind="obsOnline && obsOverview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && obsOverview ? 'M7 实测' : 'M7 未连接'"
      />
      <KpiMetricCard
        label="端到端延迟 P50 / P95 / P99"
        :value="obsOnline && obsOverview ? `${obsOverview.latency_ms.p95} ms` : null"
        :subtitle="obsOnline && obsOverview ? `P50 ${obsOverview.latency_ms.p50}ms · P99 ${obsOverview.latency_ms.p99}ms · Avg ${obsOverview.latency_ms.avg}ms` : '毫秒级确定性百分位计算'"
        icon="Timer"
        accent="primary"
        :source-kind="obsOnline && obsOverview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && obsOverview ? 'M7 实测' : 'M7 未连接'"
      />
      <KpiMetricCard
        label="多币种 AI 精确成本"
        :value="obsOnline && obsOverview ? primaryCostDisplay : null"
        :subtitle="obsOnline && obsOverview ? obsCostSummaryText : 'Decimal(18,6) 严格分币种，绝不混加'"
        icon="Coin"
        accent="ai"
        :source-kind="obsOnline && obsOverview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && obsOverview ? 'Decimal(18,6)' : 'M7 未连接'"
      />
      <KpiMetricCard
        label="累计 Token 消耗"
        :value="obsOnline && obsOverview ? obsOverview.tokens.total : (aiGatewayOnline && aiAnalytics ? aiAnalytics.summary.total_tokens : null)"
        :subtitle="obsOnline && obsOverview ? `输入 ${obsOverview.tokens.input} · 输出 ${obsOverview.tokens.output} · 缓存 ${obsOverview.tokens.cached}` : '跨 M3/M4/M5/M6 Token 汇总'"
        icon="Cpu"
        accent="ai"
        :source-kind="obsOnline && obsOverview ? 'LIVE_SYSTEM' : (aiGatewayOnline && aiAnalytics ? 'LIVE_SYSTEM' : 'NOT_CONNECTED')"
        :source-label="obsOnline && obsOverview ? 'M7 实测' : (aiGatewayOnline && aiAnalytics ? 'Model Gateway' : 'M7 未连接')"
      />
      <KpiMetricCard
        label="活跃告警 / Eval 评测"
        :value="obsOnline && obsOverview ? obsOverview.alerts_triggered_count : null"
        :unit="obsOnline && obsOverview ? '条告警' : ''"
        :subtitle="obsOnline && obsOverview ? `严重 ${obsOverview.critical_alerts_count} 条 · Eval ${obsOverview.eval_runs_count} 次${obsOverview.avg_eval_accuracy !== null ? ` (准确率 ${(obsOverview.avg_eval_accuracy * 100).toFixed(1)}%)` : ''}` : '契约：GET /obs-api/api/v1/ai/observability/alerts'"
        icon="Bell"
        :accent="obsOnline && obsOverview && obsOverview.critical_alerts_count > 0 ? 'danger' : 'warning'"
        :source-kind="obsOnline && obsOverview ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="obsOnline && obsOverview ? 'M7 告警/Eval' : 'M7 未连接'"
      />
    </div>

    <!-- Multi-Currency Decimal Cost Cards (Strictly Per-Currency, Never Summed) -->
    <GlassCard v-if="obsOnline && obsOverview && obsCostEntries.length > 0" variant="ai">
      <div class="panel-head" style="margin-bottom: 10px">
        <div>
          <h3 class="panel-title">多币种 AI 成本分账卡片（Decimal(18,6) · ROUND_HALF_EVEN）</h3>
          <span class="panel-sub">严格按原始计费币种独立汇总，严禁跨币种直接相加 · 来源：GET /obs-api/api/v1/ai/observability/overview</span>
        </div>
        <ContractBadge kind="LIVE_SYSTEM" :text="`${obsCostEntries.length} 种币种`" />
      </div>
      <div class="currency-card-strip">
        <div v-for="[curr, amt] in obsCostEntries" :key="curr" class="currency-chip">
          <span class="currency-code">{{ curr }}</span>
          <strong class="currency-amount tabular-num">{{ amt }}</strong>
        </div>
      </div>
    </GlassCard>

    <!-- ECharts Visualizations -->
    <DashboardChartsGrid
      :time-window-label="timeWindowLabel"
      :subsidiaries="subsidiaries"
      :login-telemetry="loginTelemetry"
      :ai-analytics="aiGatewayOnline ? aiAnalytics : null"
      :obs-overview="obsOnline ? obsOverview : null"
      :obs-online="obsOnline"
    />

    <!-- Bottom Live Activity Stream -->
    <div class="bottom-grid-3">
      <GlassCard variant="ai">
        <div class="panel-head">
          <div>
            <h3 class="panel-title">M7 实时 AI 观测告警流水</h3>
            <span class="panel-sub">来源：GET /obs-api/api/v1/ai/observability/alerts（PG16 Append-Only）</span>
          </div>
          <el-button link type="primary" @click="router.push('/analytics')">处置与规则管理 →</el-button>
        </div>
        <el-table v-if="obsOnline && recentAlerts.length > 0" :data="recentAlerts" size="small">
          <el-table-column label="级别" width="90">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.severity === 'CRITICAL' ? 'danger' : row.severity === 'WARNING' ? 'warning' : 'info'"
              >
                {{ row.severity }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="rule_code" label="规则编码" min-width="130">
            <template #default="{ row }">
              <code class="eaop-code-pill">{{ row.rule_code }}</code>
            </template>
          </el-table-column>
          <el-table-column prop="summary_redacted" label="脱敏摘要" min-width="180" show-overflow-tooltip />
          <el-table-column label="触发时间" width="145">
            <template #default="{ row }">
              <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
            </template>
          </el-table-column>
        </el-table>
        <el-empty
          v-else
          :description="obsOnline ? '当前时间窗口暂无触发告警，系统运行平稳' : 'M7 Observability 未连接，暂无法拉取告警流水'"
          :image-size="56"
        />
      </GlassCard>

      <GlassCard>
        <div class="panel-head">
          <div>
            <h3 class="panel-title">最近真实安全与治理审计动态</h3>
            <span class="panel-sub">来源：GET /iam-api/api/v1/audit/logs（PG16 Append-Only 不可篡改）</span>
          </div>
          <el-button link type="primary" @click="router.push('/administration')">集团管理中心 →</el-button>
        </div>
        <el-table v-if="recentAudits.length > 0" :data="recentAudits" size="small">
          <el-table-column prop="action" label="事件动作" min-width="160">
            <template #default="{ row }">
              <code class="eaop-code-pill">{{ row.action }}</code>
            </template>
          </el-table-column>
          <el-table-column prop="resource_type" label="资源域" width="120" />
          <el-table-column label="时间" width="145">
            <template #default="{ row }">
              <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="当前租户暂无审计日志或账号无 iam:audit_log:read 权限" :image-size="56" />
      </GlassCard>

      <GlassCard>
        <div class="panel-head">
          <div>
            <h3 class="panel-title">待审批人员变更队列</h3>
            <span class="panel-sub">来源：GET /iam-api/api/v1/personnel-changes?status=PENDING</span>
          </div>
          <el-button link type="primary" @click="router.push('/notifications')">通知中心 →</el-button>
        </div>
        <el-table v-if="pendingChanges.length > 0" :data="pendingChanges" size="small">
          <el-table-column prop="target_user_name" label="人员" width="100" />
          <el-table-column label="变更类型" min-width="120">
            <template #default="{ row }">{{ CHANGE_TYPE_META[row.change_type] || row.change_type }}</template>
          </el-table-column>
          <el-table-column label="流转方向" min-width="130">
            <template #default="{ row }">{{ row.source_tenant_code }} → {{ row.target_tenant_code }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="暂无待审批人员变更单" :image-size="56" />
      </GlassCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import DashboardChartsGrid, { type LoginTelemetryBreakdown } from './DashboardChartsGrid.vue'
import { BUSINESS_APPLICATIONS_CATALOG } from '@/api/contracts'
import { extractErrorMessage } from '@/api/client'
import { checkAiGatewayHealthApi, getUsageCostAnalyticsApi } from '@/api/aiGateway'
import { checkObsHealthApi, getObsOverviewApi, listAlertEventsApi } from '@/api/observability'
import {
  getOrgTreeApi,
  listAuditLogsApi,
  listLoginLogsApi,
  listPersonnelChangesApi,
  listSubsidiariesApi,
  listTenantsApi,
  listUsersApi,
} from '@/api/iam'
import { useAuthStore } from '@/stores/auth'
import { useConsoleStore } from '@/stores/console'
import type { AuditLogSummary, OrgUnitNode, PersonnelChangeSummary, SubsidiaryOverviewItem } from '@/types/iam'
import type { GatewayUsageCostAnalytics } from '@/types/aiGateway'
import type { AlertEventRecord, ObsOverviewData } from '@/types/observability'
import { CHANGE_TYPE_META, formatDateTime } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()
const ui = useConsoleStore()

const loading = ref(false)
const errorMessage = ref('')
const lastUpdatedAt = ref<string | null>(null)
const timeWindow = ref<'realtime' | '24h' | '7d' | '30d'>('24h')
const selectedTargetTenantId = ref<string>('')

const orgCount = ref<number | null>(null)
const subsidiaryCount = ref<number | null>(null)
const totalUsersCount = ref<number | null>(null)
const activeUsersCount = ref<number | null>(null)
const activeUsersSampleOnly = ref(false)
const activeUsersSampleSize = ref(0)
const pendingApprovalCount = ref<number | null>(null)
const subsidiaries = ref<SubsidiaryOverviewItem[]>([])
const loginTelemetry = ref<LoginTelemetryBreakdown | null>(null)
const recentAudits = ref<AuditLogSummary[]>([])
const pendingChanges = ref<PersonnelChangeSummary[]>([])

const aiGatewayOnline = ref(false)
const aiAnalytics = ref<GatewayUsageCostAnalytics | null>(null)
const obsOnline = ref(false)
const obsOverview = ref<ObsOverviewData | null>(null)
const recentAlerts = ref<AlertEventRecord[]>([])
let obsRequestSeq = 0
let aiAnalyticsRequestSeq = 0

const activeUsersDisplayValue = computed<number | string | null>(() => {
  if (activeUsersCount.value === null) return null
  if (activeUsersSampleOnly.value) return `≥${activeUsersCount.value}`
  return activeUsersCount.value
})

const activeUsersSubtitle = computed(() => {
  if (activeUsersCount.value === null) return '需 iam:user:read 权限'
  if (activeUsersSampleOnly.value) {
    return `当前快照 · 未返回全量活跃数（仅统计前 ${activeUsersSampleSize.value} 人）`
  }
  return '当前快照 · 全量租户隔离口径'
})

const liveAppCount = BUSINESS_APPLICATIONS_CATALOG.filter((a) => a.status === 'LIVE').length
const totalAppCount = BUSINESS_APPLICATIONS_CATALOG.length

const isHqSupervisory = computed(
  () => auth.isSupervisory || (auth.profile?.roles ?? []).includes('GROUP_HQ_SUPERVISORY_VIEW')
)

const drilldownTenants = computed(() => {
  const fromProfile = (auth.profile?.available_tenants ?? []).filter((t) => t.tenant_type === 'SUBSIDIARY')
  if (fromProfile.length > 0) return fromProfile
  return subsidiaries.value.map((s) => ({
    tenant_id: s.id,
    tenant_code: s.tenant_code,
    tenant_name: s.name,
  }))
})

const obsCostEntries = computed(() => Object.entries(obsOverview.value?.cost_by_currency ?? {}))

const primaryCostDisplay = computed(() => {
  if (obsCostEntries.value.length === 0) return '0.000000'
  const [curr, amt] = obsCostEntries.value[0]
  return `${amt} ${curr}`
})

const obsCostSummaryText = computed(() => {
  if (obsCostEntries.value.length === 0) return '暂无计费流水（Decimal(18,6) 按币种独立分列）'
  return obsCostEntries.value.map(([curr, amt]) => `${curr}: ${amt}`).join(' · ')
})

const iamHealthy = computed(() =>
  ui.servicesHealth.some((s) => s.key === 'iam' && s.status === 'HEALTHY')
)

const windowHours = computed(() => {
  if (timeWindow.value === '7d') return 168
  if (timeWindow.value === '30d') return 720
  return 24
})

const timeWindowLabel = computed(() => {
  const map: Record<typeof timeWindow.value, string> = {
    realtime: '实时当前快照 (24h)',
    '24h': '近 24 小时口径',
    '7d': '近 7 天口径',
    '30d': '近 30 天口径',
  }
  return map[timeWindow.value]
})

function countOrgNodes(nodes: OrgUnitNode[]): number {
  return nodes.reduce((acc, n) => acc + 1 + countOrgNodes(n.children || []), 0)
}

async function loadObservabilityTelemetry(): Promise<void> {
  const seq = ++obsRequestSeq
  try {
    const h = await checkObsHealthApi()
    if (seq !== obsRequestSeq) return
    obsOnline.value = h.status === 'ready' || h.status === 'degraded'
    if (!obsOnline.value) {
      obsOverview.value = null
      recentAlerts.value = []
      return
    }
    const targetTid = isHqSupervisory.value && selectedTargetTenantId.value ? selectedTargetTenantId.value : undefined
    const [ov, alertRes] = await Promise.allSettled([
      getObsOverviewApi({ window_hours: windowHours.value, target_tenant_id: targetTid }),
      listAlertEventsApi({ target_tenant_id: targetTid, limit: 8 }),
    ])
    if (seq !== obsRequestSeq) return
    obsOverview.value = ov.status === 'fulfilled' ? ov.value : null
    recentAlerts.value = alertRes.status === 'fulfilled' ? alertRes.value.items : []
  } catch {
    if (seq !== obsRequestSeq) return
    obsOnline.value = false
    obsOverview.value = null
    recentAlerts.value = []
  }
}

async function loadAiGatewayAnalytics(): Promise<void> {
  const seq = ++aiAnalyticsRequestSeq
  try {
    const h = await checkAiGatewayHealthApi()
    if (seq !== aiAnalyticsRequestSeq) return
    aiGatewayOnline.value = h.status === 'ready' || h.status === 'degraded'
    if (!aiGatewayOnline.value) {
      aiAnalytics.value = null
      return
    }
    const days = timeWindow.value === '7d' ? 7 : timeWindow.value === '30d' ? 30 : 1
    const res = await getUsageCostAnalyticsApi(days)
    if (seq !== aiAnalyticsRequestSeq) return
    aiAnalytics.value = res
  } catch {
    if (seq !== aiAnalyticsRequestSeq) return
    aiGatewayOnline.value = false
    aiAnalytics.value = null
  }
}

async function handleWindowChange(): Promise<void> {
  const obsSeqBefore = obsRequestSeq + 1
  await Promise.allSettled([loadObservabilityTelemetry(), loadAiGatewayAnalytics()])
  if (obsRequestSeq === obsSeqBefore) {
    lastUpdatedAt.value = new Date().toISOString()
  }
}

async function loadDashboard(): Promise<void> {
  if (!auth.isAuthenticated) return
  loading.value = true
  errorMessage.value = ''
  const errors: string[] = []

  const tasks: Promise<void>[] = [
    ui.refreshHealth(),
    loadObservabilityTelemetry(),
    loadAiGatewayAnalytics(),
  ]

  if (auth.hasPermission('iam:org:read')) {
    tasks.push(
      getOrgTreeApi(false)
        .then((tree) => {
          orgCount.value = countOrgNodes(tree)
        })
        .catch((err) => {
          errors.push(`组织树: ${extractErrorMessage(err)}`)
        })
    )
  } else {
    orgCount.value = null
  }

  if (auth.hasPermission('iam:platform:manage_tenants')) {
    tasks.push(
      listTenantsApi({ page: 1, page_size: 1 })
        .then((res) => {
          subsidiaryCount.value = res.total
        })
        .catch((err) => {
          errors.push(`租户统计: ${extractErrorMessage(err)}`)
        })
    )
  } else if (auth.hasPermission('iam:group:switch_subsidiary') && !auth.isSupervisory) {
    tasks.push(
      listSubsidiariesApi()
        .then((subs) => {
          subsidiaries.value = subs
          subsidiaryCount.value = subs.length
        })
        .catch((err) => {
          errors.push(`子公司列表: ${extractErrorMessage(err)}`)
        })
    )
  } else {
    subsidiaries.value = []
    subsidiaryCount.value = null
  }

  if (auth.hasPermission('iam:user:read')) {
    tasks.push(
      listUsersApi({ page: 1, page_size: 100 })
        .then((res) => {
          totalUsersCount.value = res.total
          if (typeof res.active_total === 'number') {
            activeUsersCount.value = res.active_total
            activeUsersSampleOnly.value = false
            activeUsersSampleSize.value = res.total
          } else {
            const pageActive = res.items.filter(
              (u) => u.membership_status === 'ACTIVE' && u.user_status === 'ACTIVE'
            ).length
            activeUsersCount.value = pageActive
            activeUsersSampleOnly.value = res.total > res.items.length
            activeUsersSampleSize.value = res.items.length
          }
        })
        .catch((err) => {
          errors.push(`用户统计: ${extractErrorMessage(err)}`)
        })
    )
  } else {
    totalUsersCount.value = null
    activeUsersCount.value = null
    activeUsersSampleOnly.value = false
    activeUsersSampleSize.value = 0
  }

  if (auth.hasPermission('iam:personnel_change:read')) {
    tasks.push(
      listPersonnelChangesApi('PENDING')
        .then((items) => {
          pendingChanges.value = items.slice(0, 6)
          pendingApprovalCount.value = items.length
        })
        .catch((err) => {
          errors.push(`审批待办: ${extractErrorMessage(err)}`)
        })
    )
  } else {
    pendingChanges.value = []
    pendingApprovalCount.value = null
  }

  if (auth.hasPermission('iam:login_log:read')) {
    tasks.push(
      Promise.all([
        listLoginLogsApi({ event_type: 'LOGIN_SUCCESS', page: 1, page_size: 1 }),
        listLoginLogsApi({ event_type: 'LOGIN_FAILED', page: 1, page_size: 1 }),
        listLoginLogsApi({ event_type: 'TOKEN_REFRESH', page: 1, page_size: 1 }),
        listLoginLogsApi({ event_type: 'TOKEN_REUSE_ALERT', page: 1, page_size: 1 }),
        listLoginLogsApi({ event_type: 'TENANT_SWITCH', page: 1, page_size: 1 }),
      ])
        .then(([ok, failed, refresh, reuse, sw]) => {
          loginTelemetry.value = {
            success: ok.total,
            failed: failed.total,
            refresh: refresh.total,
            reuseAlert: reuse.total,
            tenantSwitch: sw.total,
          }
        })
        .catch((err) => {
          errors.push(`登录审计: ${extractErrorMessage(err)}`)
        })
    )
  } else {
    loginTelemetry.value = null
  }

  if (auth.hasPermission('iam:audit_log:read')) {
    tasks.push(
      listAuditLogsApi({ page: 1, page_size: 6 })
        .then((res) => {
          recentAudits.value = res.items
        })
        .catch((err) => {
          errors.push(`安全审计: ${extractErrorMessage(err)}`)
        })
    )
  } else {
    recentAudits.value = []
  }

  await Promise.allSettled(tasks)
  lastUpdatedAt.value = new Date().toISOString()
  if (errors.length > 0) {
    errorMessage.value = `部分真实接口拉取异常：${errors.join('；')}`
  }
  loading.value = false
}

onMounted(() => {
  void loadDashboard()
})
</script>

<style scoped>
.dashboard-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.kpi-section-label {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  font-weight: 600;
  color: var(--eaop-text-secondary);
  letter-spacing: 0.02em;
  flex-wrap: wrap;
  gap: 8px;
}

.kpi-grid-6 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 14px;
}

.currency-card-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.currency-chip {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 10px 14px;
  border-radius: var(--eaop-radius-sm);
  background: rgba(3, 7, 18, 0.5);
  border: 1px solid var(--eaop-border-ai);
}

.currency-code {
  font-size: 11px;
  font-weight: 700;
  color: var(--eaop-ai-violet);
  letter-spacing: 0.05em;
}

.currency-amount {
  font-size: 16px;
  color: var(--eaop-text-primary);
}

.bottom-grid-3 {
  display: grid;
  grid-template-columns: 1.35fr 1fr 1fr;
  gap: 16px;
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 12px;
  gap: 8px;
}

.panel-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.panel-sub {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

@media (max-width: 1280px) {
  .bottom-grid-3 {
    grid-template-columns: 1fr;
  }
}
</style>
