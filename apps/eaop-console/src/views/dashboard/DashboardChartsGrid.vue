<template>
  <div class="charts-section">
    <!-- Row 1: Real Live IAM Charts (Subsidiary / Org Distribution + Auth Telemetry) -->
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
          height="245px"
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
          height="245px"
        />
      </GlassCard>
    </div>

    <!-- Row 2: Business System Health Matrix + Unlinked AI Trend Charts (Zero Fake Data) -->
    <div class="chart-row-3">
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
            <span class="chart-meta">统计窗口：{{ timeWindowLabel }} · 契约：/ai-api/api/v1/ai/observability/trends</span>
          </div>
          <ContractBadge kind="NOT_CONNECTED" text="待 M3/M7 接入" />
        </div>
        <EChartBox
          :option="null"
          :empty="true"
          empty-title="Model Gateway 计量接口待 M3/M7 接入"
          empty-description="严禁使用随机或演示曲线冒充真实模型调用量与 Token 消耗；M3/M7 后端上线后自动呈现双轴时序图。"
          height="220px"
        />
      </GlassCard>

      <GlassCard variant="ai">
        <div class="chart-head">
          <div>
            <h3 class="chart-title">集团业务运行与 Agent 执行趋势</h3>
            <span class="chart-meta">统计窗口：{{ timeWindowLabel }} · 契约：/ai-api/api/v1/ai/observability/overview</span>
          </div>
          <ContractBadge kind="NOT_CONNECTED" text="待 M4/M7 接入" />
        </div>
        <EChartBox
          :option="null"
          :empty="true"
          empty-title="Agent 执行与业务聚合时序待 M4/M7 接入"
          empty-description="待 Agent Engine 与统一任务中心后端上线后，自动渲染真实成功率、执行量与异常任务分布。"
          height="220px"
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
}>()

const applications = BUSINESS_APPLICATIONS_CATALOG

const hasLoginStats = computed(() => props.loginTelemetry !== null)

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

.chart-row-3 {
  display: grid;
  grid-template-columns: 1.05fr 1fr 1fr;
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
  .chart-row-2,
  .chart-row-3 {
    grid-template-columns: 1fr;
  }
}
</style>
