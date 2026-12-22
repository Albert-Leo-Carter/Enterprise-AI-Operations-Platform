<template>
  <div class="analytics-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">运营分析中心</h1>
        <p class="eaop-page-subtitle">
          支持时间范围、租户与组织维度筛选 · 明确标注每项分析的真实数据来源，绝不混入模拟指标。
        </p>
      </div>

      <div class="filter-bar">
        <el-radio-group v-model="range" size="small">
          <el-radio-button value="24h">近 24 小时</el-radio-button>
          <el-radio-button value="7d">近 7 天</el-radio-button>
          <el-radio-button value="30d">近 30 天</el-radio-button>
        </el-radio-group>
        <span class="scope-pill">租户：{{ auth.profile?.tenant_code }}</span>
        <span class="scope-pill">组织：{{ auth.primaryOrgName }}</span>
      </div>
    </div>

    <div class="analytics-kpi-grid">
      <KpiMetricCard label="AI 调用总成本" :value="null" subtitle="Decimal(18,6) · 待 M3/M7" icon="Coin" accent="ai" source-kind="NOT_CONNECTED" source-label="待 M7" />
      <KpiMetricCard label="累计 Token 消耗" :value="null" subtitle="Prompt + Completion · 待 M3/M7" icon="Cpu" accent="cyan" source-kind="NOT_CONNECTED" source-label="待 M7" />
      <KpiMetricCard label="Agent 执行成功率" :value="null" subtitle="真实运行统计 · 待 M4/M7" icon="TrendCharts" accent="success" source-kind="NOT_CONNECTED" source-label="待 M7" />
      <KpiMetricCard label="模型平均 / P95 延迟" :value="null" subtitle="毫秒级遥测 · 待 M3/M7" icon="Timer" accent="primary" source-kind="NOT_CONNECTED" source-label="待 M7" />
    </div>

    <div class="analytics-charts">
      <GlassCard>
        <div class="chart-head">
          <div>
            <h3 class="chart-title">租户身份与安全操作频次分析（真实数据）</h3>
            <span class="chart-sub">统计范围：{{ rangeLabel }} · 数据来源：GET /iam-api/api/v1/audit/logs（最近 50 条实测聚合）</span>
          </div>
          <ContractBadge :kind="auditActionCounts.length > 0 ? 'LIVE_IAM' : 'NOT_CONNECTED'" />
        </div>
        <EChartBox
          :option="auditBarOption"
          :empty="auditActionCounts.length === 0"
          empty-title="暂无审计行为统计"
          empty-description="当前租户暂无安全审计日志或账号缺少 iam:audit_log:read 权限。"
          height="260px"
        />
      </GlassCard>

      <GlassCard variant="ai">
        <div class="chart-head">
          <div>
            <h3 class="chart-title">AI 成本与 Token 使用趋势</h3>
            <span class="chart-sub">统计范围：{{ rangeLabel }} · 数据来源契约：GET /ai-api/api/v1/ai/observability/trends</span>
          </div>
          <ContractBadge kind="NOT_CONNECTED" text="待 M7 接入" />
        </div>
        <EChartBox
          :option="null"
          :empty="true"
          empty-title="AI Observability 时序聚合待 M7 交付"
          empty-description="支持按集团、子公司租户、业务应用、Agent 与模型五维下钻；严禁展示虚拟成本曲线。"
          height="260px"
        />
      </GlassCard>
    </div>

    <ApiContractTable
      title="AI Observability 分析接口契约（M7）"
      description="指标统一从 eaop_ai PG16 不可篡改日志表聚合，并同步暴露内网 Prometheus /metrics。"
      :contracts="contracts"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { EChartsOption } from 'echarts'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import EChartBox from '@/components/EChartBox.vue'
import ApiContractTable from '@/components/ApiContractTable.vue'
import { OBSERVABILITY_CONTRACTS } from '@/api/contracts'
import { listAuditLogsApi } from '@/api/iam'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const range = ref<'24h' | '7d' | '30d'>('7d')
const contracts = OBSERVABILITY_CONTRACTS
const auditActionCounts = ref<Array<{ action: string; count: number }>>([])

const rangeLabel = computed(() =>
  range.value === '24h' ? '近 24 小时' : range.value === '7d' ? '近 7 天' : '近 30 天'
)

const auditBarOption = computed<EChartsOption | null>(() => {
  if (auditActionCounts.value.length === 0) return null
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 16, right: 20, top: 14, bottom: 20, containLabel: true },
    xAxis: { type: 'value', minInterval: 1 },
    yAxis: {
      type: 'category',
      data: auditActionCounts.value.map((x) => x.action),
    },
    series: [
      {
        name: '真实审计次数',
        type: 'bar',
        barMaxWidth: 20,
        itemStyle: { borderRadius: [0, 4, 4, 0], color: '#38bdf8' },
        data: auditActionCounts.value.map((x) => x.count),
      },
    ],
  }
})

onMounted(async () => {
  if (!auth.hasPermission('iam:audit_log:read')) return
  try {
    const res = await listAuditLogsApi({ page: 1, page_size: 50 })
    const map = new Map<string, number>()
    for (const item of res.items) {
      map.set(item.action, (map.get(item.action) ?? 0) + 1)
    }
    auditActionCounts.value = Array.from(map.entries())
      .map(([action, count]) => ({ action, count }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 8)
  } catch {
    auditActionCounts.value = []
  }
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

.analytics-charts {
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

.chart-sub {
  display: block;
  margin-top: 3px;
  font-size: 11px;
  color: var(--eaop-text-muted);
}

@media (max-width: 1100px) {
  .analytics-charts {
    grid-template-columns: 1fr;
  }
}
</style>
