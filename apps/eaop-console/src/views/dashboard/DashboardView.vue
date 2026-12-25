<template>
  <div class="dashboard-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          集团运营总览驾驶舱
          <StatusPulse :tone="iamHealthy ? 'live' : 'warning'" :label="iamHealthy ? '控制面在线' : '检测中'" />
        </h1>
        <p class="eaop-page-subtitle">
          EAOP Enterprise Intelligence Center · 所有实数指标均由真实后端 API 驱动，未接入 M3–M7 AI 指标明确标示“待接入”，零虚构统计。
        </p>
      </div>

      <div class="header-controls">
        <el-radio-group v-model="timeWindow" size="small">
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
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      :closable="false"
      style="margin-bottom: 16px"
    >
      <template #default>
        <el-button size="small" type="danger" plain @click="loadDashboard" style="margin-top: 6px">
          立即重试加载
        </el-button>
      </template>
    </el-alert>

    <!-- Primary Real Live Telemetry KPI Strip -->
    <div class="kpi-section-label">
      <span>核心集团治理与接入指标（{{ timeWindowLabel }} · 实时真实数据）</span>
      <span class="tabular-num" v-if="lastUpdatedAt">最后同步：{{ formatDateTime(lastUpdatedAt) }}</span>
    </div>
    <div class="kpi-grid-6">
      <KpiMetricCard
        label="集团/租户组织节点"
        :value="orgCount"
        unit="个"
        :subtitle="orgCount !== null ? `${timeWindowLabel} · 活跃组织数` : '需 iam:org:read 权限'"
        icon="Share"
        accent="primary"
        :source-kind="orgCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="orgCount !== null ? 'IAM 实测' : '权限受限'"
      />
      <KpiMetricCard
        :label="auth.isPlatform ? '平台纳管总租户' : '下属子公司数量'"
        :value="subsidiaryCount"
        unit="家"
        :subtitle="subsidiaryCount !== null ? `${timeWindowLabel} · 集团层级治理` : '仅总部/平台可见'"
        icon="OfficeBuilding"
        accent="cyan"
        :source-kind="subsidiaryCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="subsidiaryCount !== null ? 'IAM 实测' : '隔离受限'"
      />
      <KpiMetricCard
        label="已接入业务系统"
        :value="liveAppCount"
        :unit="`/ ${totalAppCount} 规划`"
        subtitle="ReconcileX 已上线 · 4 项 PLANNED"
        icon="Grid"
        accent="success"
        source-kind="LIVE_SYSTEM"
        source-label="1 LIVE"
      />
      <KpiMetricCard
        label="待处理集团审批"
        :value="pendingApprovalCount"
        unit="单"
        :subtitle="pendingApprovalCount !== null ? 'IAM 人员变更待审（AI 审批待 M5）' : '需审批查看权限'"
        icon="Stamp"
        accent="warning"
        :source-kind="pendingApprovalCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="pendingApprovalCount !== null ? 'IAM 实测' : '权限受限'"
      />
      <KpiMetricCard
        label="当前租户活跃用户"
        :value="activeUsersCount"
        :unit="totalUsersCount !== null ? `/ ${totalUsersCount} 人` : ''"
        :subtitle="`${timeWindowLabel} · 租户隔离口径`"
        icon="User"
        accent="primary"
        :source-kind="activeUsersCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="activeUsersCount !== null ? 'IAM 实测' : '权限受限'"
      />
      <KpiMetricCard
        label="核心平台健康度"
        :value="iamHealthy ? 'ONLINE' : 'CHECK'"
        :subtitle="iamHealthy ? 'IAM PG16 + Redis7 + JWKS 正常' : '请检查 /iam-api/health/ready'"
        icon="CircleCheck"
        :accent="iamHealthy ? 'success' : 'danger'"
        source-kind="LIVE_SYSTEM"
        source-label="实时探活"
      />
    </div>

    <!-- AI Operations Telemetry Strip (Strictly Unlinked Until M3-M7 Backend Delivery) -->
    <div class="kpi-section-label">
      <span>AI 平台运营指标（{{ timeWindowLabel }} · 接口契约已就绪，后端 M3–M7 交付后自动激活）</span>
    </div>
    <div class="kpi-grid-6">
      <KpiMetricCard
        label="注册 AI Agent 数量"
        :value="agentEngineOnline && agentSummary ? agentSummary.total_agents : null"
        :unit="agentEngineOnline && agentSummary ? `(${agentSummary.active_agents} 活跃)` : ''"
        :subtitle="agentEngineOnline && agentSummary ? `待 HITL 审批 ${agentSummary.pending_approvals} 单` : '契约：GET /agent-api/api/v1/ai/agents'"
        icon="MagicStick"
        accent="ai"
        :source-kind="agentEngineOnline && agentSummary ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="agentEngineOnline && agentSummary ? 'Agent Engine' : '待 M4 连接'"
      />
      <KpiMetricCard
        label="Agent 累计执行次数"
        :value="agentEngineOnline && agentSummary ? agentSummary.total_runs : null"
        :unit="agentEngineOnline && agentSummary ? '次' : ''"
        :subtitle="agentEngineOnline && agentSummary ? `成功 ${agentSummary.succeeded_runs} · 失败 ${agentSummary.failed_runs}` : '契约：GET /agent-api/api/v1/ai/runs'"
        icon="Connection"
        accent="ai"
        :source-kind="agentEngineOnline && agentSummary ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="agentEngineOnline && agentSummary ? 'Agent Engine' : '待 M4 连接'"
      />
      <KpiMetricCard
        label="今日业务处理量"
        :value="null"
        subtitle="需业务应用聚合遥测接口接入"
        icon="DataLine"
        accent="cyan"
        source-kind="NOT_CONNECTED"
        source-label="待 M7 接入"
      />
      <KpiMetricCard
        label="AI 模型调用量"
        :value="aiGatewayOnline && aiAnalytics ? aiAnalytics.summary.total_calls : null"
        :unit="aiGatewayOnline && aiAnalytics ? '次' : ''"
        :subtitle="aiGatewayOnline && aiAnalytics ? `平均延迟 ${aiAnalytics.summary.avg_latency_ms}ms · 失败率 ${aiAnalytics.summary.failure_rate_pct}%` : '契约：Model Gateway 统计'"
        icon="Cpu"
        accent="ai"
        :source-kind="aiGatewayOnline && aiAnalytics ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="aiGatewayOnline && aiAnalytics ? 'Model Gateway' : '待 M3 连接'"
      />
      <KpiMetricCard
        label="Token 消耗 / AI 成本"
        :value="aiGatewayOnline && aiAnalytics ? aiAnalytics.summary.total_tokens : null"
        :subtitle="aiGatewayOnline && aiAnalytics ? aiCostSummaryText : '精确 Decimal(18,6) 计量'"
        icon="Coin"
        accent="ai"
        :source-kind="aiGatewayOnline && aiAnalytics ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="aiGatewayOnline && aiAnalytics ? '多币种核算' : '待 M3 连接'"
      />
      <KpiMetricCard
        label="Agent 成功率"
        :value="agentEngineOnline && agentSummary ? `${agentSummary.success_rate_pct}%` : null"
        :subtitle="agentEngineOnline && agentSummary ? `消耗 ${agentSummary.total_tokens} Tokens` : '基于真实完成/失败运行统计'"
        icon="TrendCharts"
        accent="ai"
        :source-kind="agentEngineOnline && agentSummary ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="agentEngineOnline && agentSummary ? 'Agent Engine' : '待 M4 连接'"
      />
    </div>

    <!-- ECharts Visualizations -->
    <DashboardChartsGrid
      :time-window-label="timeWindowLabel"
      :subsidiaries="subsidiaries"
      :login-telemetry="loginTelemetry"
      :ai-analytics="aiGatewayOnline ? aiAnalytics : null"
    />

    <!-- Bottom Live Activity Stream -->
    <div class="bottom-grid">
      <GlassCard>
        <div class="panel-head">
          <div>
            <h3 class="panel-title">最近真实安全与治理审计动态</h3>
            <span class="panel-sub">来源：GET /iam-api/api/v1/audit/logs（PG16 Append-Only 不可篡改）</span>
          </div>
          <el-button link type="primary" @click="router.push('/administration')">前往集团管理中心 →</el-button>
        </div>
        <el-table v-if="recentAudits.length > 0" :data="recentAudits" size="small">
          <el-table-column prop="action" label="事件动作" min-width="190">
            <template #default="{ row }">
              <code class="eaop-code-pill">{{ row.action }}</code>
            </template>
          </el-table-column>
          <el-table-column prop="resource_type" label="资源域" width="150" />
          <el-table-column prop="client_ip" label="IP" width="120">
            <template #default="{ row }">{{ row.client_ip || '—' }}</template>
          </el-table-column>
          <el-table-column label="时间" width="160">
            <template #default="{ row }">
              <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="当前租户暂无审计日志或账号无 iam:audit_log:read 权限" :image-size="60" />
      </GlassCard>

      <GlassCard>
        <div class="panel-head">
          <div>
            <h3 class="panel-title">待审批人员变更队列</h3>
            <span class="panel-sub">来源：GET /iam-api/api/v1/personnel-changes?status=PENDING</span>
          </div>
          <el-button link type="primary" @click="router.push('/notifications')">进入通知中心 →</el-button>
        </div>
        <el-table v-if="pendingChanges.length > 0" :data="pendingChanges" size="small">
          <el-table-column prop="target_user_name" label="人员" width="120" />
          <el-table-column label="变更类型" min-width="150">
            <template #default="{ row }">{{ CHANGE_TYPE_META[row.change_type] || row.change_type }}</template>
          </el-table-column>
          <el-table-column label="流转方向" min-width="150">
            <template #default="{ row }">{{ row.source_tenant_code }} → {{ row.target_tenant_code }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="暂无待审批人员变更单" :image-size="60" />
      </GlassCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import GlassCard from '@/components/GlassCard.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import DashboardChartsGrid, { type LoginTelemetryBreakdown } from './DashboardChartsGrid.vue'
import { BUSINESS_APPLICATIONS_CATALOG } from '@/api/contracts'
import { extractErrorMessage } from '@/api/client'
import { checkAiGatewayHealthApi, getUsageCostAnalyticsApi } from '@/api/aiGateway'
import { checkAgentEngineHealthApi, getAgentObservabilitySummaryApi } from '@/api/agentEngine'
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
import type { AgentObservabilitySummary } from '@/types/agentEngine'
import { CHANGE_TYPE_META, formatDateTime } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()
const ui = useConsoleStore()

const loading = ref(false)
const errorMessage = ref('')
const lastUpdatedAt = ref<string | null>(null)
const timeWindow = ref<'realtime' | '24h' | '7d' | '30d'>('realtime')

const orgCount = ref<number | null>(null)
const subsidiaryCount = ref<number | null>(null)
const totalUsersCount = ref<number | null>(null)
const activeUsersCount = ref<number | null>(null)
const pendingApprovalCount = ref<number | null>(null)
const subsidiaries = ref<SubsidiaryOverviewItem[]>([])
const loginTelemetry = ref<LoginTelemetryBreakdown | null>(null)
const recentAudits = ref<AuditLogSummary[]>([])
const pendingChanges = ref<PersonnelChangeSummary[]>([])
const aiGatewayOnline = ref(false)
const aiAnalytics = ref<GatewayUsageCostAnalytics | null>(null)
const agentEngineOnline = ref(false)
const agentSummary = ref<AgentObservabilitySummary | null>(null)

const liveAppCount = BUSINESS_APPLICATIONS_CATALOG.filter((a) => a.status === 'LIVE').length
const totalAppCount = BUSINESS_APPLICATIONS_CATALOG.length

const aiCostSummaryText = computed(() => {
  const entries = Object.entries(aiAnalytics.value?.summary.costs_by_currency ?? {})
  if (entries.length === 0) return '暂无计费成本（严格按币种分列）'
  return entries.map(([curr, amt]) => `${amt} ${curr}`).join(' · ')
})

const iamHealthy = computed(() =>
  ui.servicesHealth.some((s) => s.key === 'iam' && s.status === 'HEALTHY')
)

const timeWindowLabel = computed(() => {
  const map: Record<typeof timeWindow.value, string> = {
    realtime: '实时当前快照',
    '24h': '近 24 小时口径',
    '7d': '近 7 天口径',
    '30d': '近 30 天口径',
  }
  return map[timeWindow.value]
})

function countOrgNodes(nodes: OrgUnitNode[]): number {
  return nodes.reduce((acc, n) => acc + 1 + countOrgNodes(n.children || []), 0)
}

async function loadDashboard(): Promise<void> {
  if (!auth.isAuthenticated) return
  loading.value = true
  errorMessage.value = ''
  const errors: string[] = []

  const tasks: Promise<void>[] = [
    ui.refreshHealth(),
    checkAiGatewayHealthApi()
      .then(async (h) => {
        aiGatewayOnline.value = h.status === 'ready' || h.status === 'degraded'
        if (aiGatewayOnline.value) {
          const days = timeWindow.value === '7d' ? 7 : timeWindow.value === '24h' ? 1 : 30
          aiAnalytics.value = await getUsageCostAnalyticsApi(days)
        } else {
          aiAnalytics.value = null
        }
      })
      .catch(() => {
        aiGatewayOnline.value = false
        aiAnalytics.value = null
      }),
    checkAgentEngineHealthApi()
      .then(async (h) => {
        agentEngineOnline.value = h.status === 'ready' || h.status === 'degraded'
        if (agentEngineOnline.value) {
          agentSummary.value = await getAgentObservabilitySummaryApi()
        } else {
          agentSummary.value = null
        }
      })
      .catch(() => {
        agentEngineOnline.value = false
        agentSummary.value = null
      }),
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
          activeUsersCount.value = res.items.filter(
            (u) => u.membership_status === 'ACTIVE' && u.user_status === 'ACTIVE'
          ).length
        })
        .catch((err) => {
          errors.push(`用户统计: ${extractErrorMessage(err)}`)
        })
    )
  } else {
    totalUsersCount.value = null
    activeUsersCount.value = null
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
}

.kpi-grid-6 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 14px;
}

.bottom-grid {
  display: grid;
  grid-template-columns: 1.35fr 1fr;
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

@media (max-width: 1100px) {
  .bottom-grid {
    grid-template-columns: 1fr;
  }
}
</style>
