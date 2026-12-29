<template>
  <div class="charts-section">
    <!-- Row 1: M7 Cross-Module Observability ECharts (Requests & Latency + Latency Percentiles & Error Rate) -->
    <div class="chart-row-2">
      <GlassCard variant="ai">
        <div class="chart-head">
          <div>
            <h3 class="chart-title">跨 M3/M4/M5/M6 AI 请求量与 P95 延迟分布</h3>
            <span class="chart-meta">统计窗口：{{ timeWindowLabel }} · 来源：GET /obs-api/api/v1/ai/observability/overview</span>
          </div>
          <ContractBadge
            :kind="hasObsModuleStats ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
            :text="hasObsModuleStats ? 'M7 实测' : (obsOnline ? '暂无调用流水' : 'M7 未连接')"
          />
        </div>
        <EChartBox
          :option="obsModuleTrendOption"
          :empty="!hasObsModuleStats"
          :empty-title="obsOnline ? '当前窗口暂无跨模块 AI 调用数据' : 'M7 Observability 暂未连接'"
          empty-description="零虚构统计：接入 M7 并上报 M3/M4/M5/M6 Span 后，自动渲染各模块真实请求量、异常数与 P95 延迟曲线。"
          height="245px"
        />
      </GlassCard>

      <GlassCard variant="ai">
        <div class="chart-head">
          <div>
            <h3 class="chart-title">跨模块 P50 / P95 / P99 延迟百分位对比</h3>
            <span class="chart-meta">统计窗口：{{ timeWindowLabel }} · 来源：GET /obs-api/api/v1/ai/observability/overview</span>
          </div>
          <ContractBadge
            :kind="hasObsModuleStats ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
            :text="hasObsModuleStats ? '毫秒级实测' : (obsOnline ? '暂无延迟样本' : 'M7 未连接')"
          />
        </div>
        <EChartBox
          :option="obsLatencyPercentileOption"
          :empty="!hasObsModuleStats"
          :empty-title="obsOnline ? '当前窗口暂无延迟百分位样本' : 'M7 Observability 暂未连接'"
          empty-description="后端按模块精确计算 P50 / P95 / P99 毫秒延迟，严禁展示模拟曲线。"
          height="245px"
        />
      </GlassCard>
    </div>

    <!-- Row 2: Real Live IAM Charts (Subsidiary / Org Distribution + Auth Telemetry) -->
    <div class="chart-row-2">
      <GlassCard>
        <div class="chart-head">
          <div>
            <h3 class="chart-title">集团组织与子公司成员分布</h3>
            <span class="chart-meta">统计窗口：{{ timeWindowLabel }} · 来源：GET /iam-api/api/v1/tenants/subsidiaries</span>
          </div>
          <ContractBadge :kind="subsidiaries.length > 0 ? 'LIVE_IAM' : 'NOT_CONNECTED'" :text="subsidiaries.length > 0 ? '真实 IAM 数据' : '仅集团总部可见'" />
        </div>
        <EChartBox
          :option="orgDistributionOption"
          :empty="subsidiaries.length === 0"
          empty-title="当前身份无子公司聚合视图"
          empty-description="子公司账号受多租户物理隔离保护，仅集团总部授权角色可查看下属子公司组织与成员分布。"
          height="235px"
        />
      </GlassCard>

      <GlassCard>
        <div class="chart-head">
          <div>
            <h3 class="chart-title">身份认证与任务安全事件分布</h3>
            <span class="chart-meta">统计窗口：{{ timeWindowLabel }} · 来源：GET /iam-api/api/v1/audit/login-logs</span>
          </div>
          <ContractBadge :kind="hasLoginStats ? 'LIVE_IAM' : 'NOT_CONNECTED'" :text="hasLoginStats ? '真实 IAM 审计' : '无日志读取权限'" />
        </div>
        <EChartBox
          :option="authEventsOption"
          :empty="!hasLoginStats"
          empty-title="暂无认证审计分布数据"
          empty-description="需具备 iam:login_log:read 权限以拉取当前租户的真实登录成功、失败与重放熔断统计。"
          height="235px"
        />
      </GlassCard>
    </div>

    <!-- Row 3: Business System Health Matrix + Token Trend -->
    <div class="chart-row-2">
      <GlassCard>
        <div class="chart-head">
          <div>
            <h3 class="chart-title">业务系统运行状态矩阵</h3>
            <span class="chart-meta">统计窗口：实时探活 · 三层架构真实状态</span>
          </div>
          <ContractBadge kind="LIVE_SYSTEM" text="真实状态" />
        </div>
        <div class="health-matrix">
          <div v-for="app in applications" :key="app.app_code" class="matrix-row">
            <div class="matrix-left">
              <strong class="matrix-name">{{ app.english_name }}</strong>
              <span class="matrix-domain">{{ app.domain }}</span>
            </div>
            <StatusPulse
              :tone="app.status === 'LIVE' ? 'live' : 'planned'"
              :pulse="app.status === 'LIVE'"
              :label="app.status === 'LIVE' ? 'LIVE · 运行中' : 'PLANNED'"
            />
          </div>
        </div>
      </GlassCard>

      <GlassCard variant="ai">
        <div class="chart-head">
          <div>
            <h3 class="chart-title">AI 模型调用与 Token 消耗趋势</h3>
            <span class="chart-meta">
              统计窗口：{{ timeWindowLabel }} · 来源：{{ hasAiTrend ? 'GET /ai-api/api/v1/ai/analytics/usage-cost' : 'GET /obs-api/api/v1/ai/observability/overview' }}
            </span>
          </div>
          <ContractBadge
            :kind="hasAiTrend || hasObsModuleTokens ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
            :text="hasAiTrend ? 'Model Gateway 实测' : (hasObsModuleTokens ? 'M7 Token 实测' : '暂无趋势流水')"
          />
        </div>
        <EChartBox
          :option="aiTokenTrendOption"
          :empty="!hasAiTrend && !hasObsModuleTokens"
          empty-title="暂无 Token 消耗流水"
          empty-description="严禁使用随机或演示曲线冒充真实模型调用量；接入 Model Gateway 或 M7 产生真实调用后自动渲染。"
          height="235px"
        />
      </GlassCard>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { EChartsOption } from 'echarts'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import EChartBox from '@/components/EChartBox.vue'
import { BUSINESS_APPLICATIONS_CATALOG } from '@/api/contracts'
import type { SubsidiaryOverviewItem } from '@/types/iam'
import type { GatewayUsageCostAnalytics } from '@/types/aiGateway'
import type { ObsOverviewData } from '@/types/observability'

export interface LoginTelemetryBreakdown {
  success: number
  failed: number
  refresh: number
  reuseAlert: number
  tenantSwitch: number
}

const props = defineProps<{
  timeWindowLabel: string
  subsidiaries: SubsidiaryOverviewItem[]
  loginTelemetry: LoginTelemetryBreakdown | null
  aiAnalytics?: GatewayUsageCostAnalytics | null
  obsOverview?: ObsOverviewData | null
  obsOnline?: boolean
}>()

const applications = BUSINESS_APPLICATIONS_CATALOG

const MODULE_LABELS: Record<string, string> = {
  model_gateway: 'M3 模型网关',
  agent_engine: 'M4 Agent',
  orchestration: 'M5 多Agent编排',
  rag_engine: 'M6 RAG检索',
  memory: 'M6 五层记忆',
  tool_registry: 'M6 工具目录',
  observability: 'M7 评测/观测',
}

function formatModuleLabel(code: string): string {
  return MODULE_LABELS[code] || code
}

const hasLoginStats = computed(() => props.loginTelemetry !== null)
const hasAiTrend = computed(() => (props.aiAnalytics?.daily_token_trend.length ?? 0) > 0)
const hasObsModuleStats = computed(() => (props.obsOverview?.by_module.length ?? 0) > 0)
const hasObsModuleTokens = computed(
  () => (props.obsOverview?.by_module ?? []).some((m) => m.total_tokens > 0)
)

const obsModuleTrendOption = computed<EChartsOption | null>(() => {
  const mods = props.obsOverview?.by_module ?? []
  if (mods.length === 0) return null
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: { bottom: 0, textStyle: { color: '#94a3b8', fontSize: 11 } },
    grid: { left: 42, right: 44, top: 18, bottom: 34 },
    xAxis: {
      type: 'category',
      data: mods.map((m) => formatModuleLabel(m.source_module)),
      axisLabel: { color: '#94a3b8', fontSize: 11 },
    },
    yAxis: [
      { type: 'value', name: '请求数', minInterval: 1, splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } } },
      { type: 'value', name: 'P95 (ms)', splitLine: { show: false } },
    ],
    series: [
      {
        name: '总请求数',
        type: 'bar',
        barMaxWidth: 24,
        itemStyle: { color: '#38bdf8', borderRadius: [4, 4, 0, 0] },
        data: mods.map((m) => m.request_count),
      },
      {
        name: '异常请求',
        type: 'bar',
        barMaxWidth: 24,
        itemStyle: { color: '#ef4444', borderRadius: [4, 4, 0, 0] },
        data: mods.map((m) => m.error_count),
      },
      {
        name: 'P95 延迟 (ms)',
        type: 'line',
        yAxisIndex: 1,
        smooth: true,
        itemStyle: { color: '#22d3ee' },
        data: mods.map((m) => m.p95_latency_ms),
      },
    ],
  }
})

const obsLatencyPercentileOption = computed<EChartsOption | null>(() => {
  const mods = props.obsOverview?.by_module ?? []
  if (mods.length === 0) return null
  return {
    tooltip: { trigger: 'axis' },
    legend: { bottom: 0, textStyle: { color: '#94a3b8', fontSize: 11 } },
    grid: { left: 46, right: 20, top: 18, bottom: 34 },
    xAxis: {
      type: 'category',
      data: mods.map((m) => formatModuleLabel(m.source_module)),
      axisLabel: { color: '#94a3b8', fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      name: 'ms',
      splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } },
    },
    series: [
      {
        name: 'P50',
        type: 'line',
        smooth: true,
        itemStyle: { color: '#10b981' },
        data: mods.map((m) => m.p50_latency_ms),
      },
      {
        name: 'P95',
        type: 'line',
        smooth: true,
        itemStyle: { color: '#f59e0b' },
        data: mods.map((m) => m.p95_latency_ms),
      },
      {
        name: 'P99',
        type: 'line',
        smooth: true,
        itemStyle: { color: '#8b5cf6' },
        data: mods.map((m) => m.p99_latency_ms),
      },
    ],
  }
})

const aiTokenTrendOption = computed<EChartsOption | null>(() => {
  const points = props.aiAnalytics?.daily_token_trend ?? []
  if (points.length > 0) {
    return {
      tooltip: { trigger: 'axis' },
      legend: { bottom: 0, textStyle: { color: '#94a3b8', fontSize: 11 } },
      grid: { left: 42, right: 36, top: 14, bottom: 32 },
      xAxis: { type: 'category', data: points.map((p) => p.date) },
      yAxis: [
        { type: 'value', name: 'Tokens', splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } } },
        { type: 'value', name: 'Calls', splitLine: { show: false } },
      ],
      series: [
        {
          name: '输入 Token',
          type: 'bar',
          stack: 'tok',
          itemStyle: { color: '#38bdf8' },
          data: points.map((p) => p.input_tokens),
        },
        {
          name: '输出 Token',
          type: 'bar',
          stack: 'tok',
          itemStyle: { color: '#8b5cf6' },
          data: points.map((p) => p.output_tokens),
        },
        {
          name: '调用量',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          itemStyle: { color: '#22d3ee' },
          data: points.map((p) => p.calls),
        },
      ],
    }
  }
  const mods = (props.obsOverview?.by_module ?? []).filter((m) => m.total_tokens > 0)
  if (mods.length === 0) return null
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 46, right: 20, top: 16, bottom: 26 },
    xAxis: { type: 'category', data: mods.map((m) => formatModuleLabel(m.source_module)) },
    yAxis: { type: 'value', name: 'Tokens', splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } } },
    series: [
      {
        name: '模块累计 Token',
        type: 'bar',
        barMaxWidth: 28,
        itemStyle: { color: '#8b5cf6', borderRadius: [4, 4, 0, 0] },
        data: mods.map((m) => m.total_tokens),
      },
    ],
  }
})

const orgDistributionOption = computed<EChartsOption | null>(() => {
  if (props.subsidiaries.length === 0) return null
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: { bottom: 0 },
    grid: { left: 16, right: 20, top: 14, bottom: 34, containLabel: true },
    xAxis: { type: 'value', minInterval: 1 },
    yAxis: {
      type: 'category',
      data: props.subsidiaries.map((s) => s.tenant_code),
    },
    series: [
      {
        name: '成员总数',
        type: 'bar',
        barMaxWidth: 18,
        itemStyle: { borderRadius: [0, 4, 4, 0], color: '#38bdf8' },
        data: props.subsidiaries.map((s) => s.user_count),
      },
      {
        name: '活跃成员',
        type: 'bar',
        barMaxWidth: 18,
        itemStyle: { borderRadius: [0, 4, 4, 0], color: '#22d3ee' },
        data: props.subsidiaries.map((s) => s.active_user_count),
      },
      {
        name: '组织节点',
        type: 'bar',
        barMaxWidth: 18,
        itemStyle: { borderRadius: [0, 4, 4, 0], color: '#8b5cf6' },
        data: props.subsidiaries.map((s) => s.org_count),
      },
    ],
  }
})

const authEventsOption = computed<EChartsOption | null>(() => {
  const t = props.loginTelemetry
  if (!t) return null
  return {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, type: 'scroll' },
    series: [
      {
        name: '真实登录审计事件',
        type: 'pie',
        radius: ['44%', '70%'],
        center: ['50%', '43%'],
        itemStyle: { borderColor: '#060d1f', borderWidth: 2, borderRadius: 4 },
        label: { color: '#cbd5e1', formatter: '{b}: {c}' },
        data: [
          { value: t.success, name: '登录成功', itemStyle: { color: '#10b981' } },
          { value: t.refresh, name: '令牌轮换', itemStyle: { color: '#38bdf8' } },
          { value: t.tenantSwitch, name: '总部监管切换', itemStyle: { color: '#8b5cf6' } },
          { value: t.failed, name: '登录失败', itemStyle: { color: '#f59e0b' } },
          { value: t.reuseAlert, name: '重放熔断告警', itemStyle: { color: '#ef4444' } },
        ],
      },
    ],
  }
})
</script>

<style scoped>
.charts-section {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.chart-row-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.chart-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 12px;
}

.chart-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.chart-meta {
  display: block;
  margin-top: 3px;
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.health-matrix {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.matrix-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 11px;
  border-radius: 8px;
  background: rgba(3, 7, 18, 0.42);
  border: 1px solid var(--eaop-border-subtle);
}

.matrix-left {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.matrix-name {
  font-size: 13px;
  color: var(--eaop-text-primary);
}

.matrix-domain {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

@media (max-width: 1200px) {
  .chart-row-2 {
    grid-template-columns: 1fr;
  }
}
</style>
