<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">Token 使用统计与多币种成本核算</span>
        <span class="toolbar-desc">所有金额采用 Decimal(18,6) 银行家舍入精确核算 · 严格按币种分列（绝不跨币种直接相加）</span>
      </div>
      <div class="toolbar-actions">
        <el-radio-group :model-value="days" size="small" @update:model-value="onDaysChange">
          <el-radio-button :value="7">近 7 天</el-radio-button>
          <el-radio-button :value="30">近 30 天</el-radio-button>
          <el-radio-button :value="90">近 90 天</el-radio-button>
        </el-radio-group>
        <el-button size="small" @click="emit('refresh')">刷新</el-button>
      </div>
    </div>

    <!-- Currency-Separated Cost Banner -->
    <div class="currency-grid">
      <div v-if="currencyEntries.length === 0" class="currency-card empty">
        <span class="curr-label">累计调用成本</span>
        <strong class="curr-val tabular-num">暂无计费流水</strong>
        <span class="curr-note">产生模型调用后按实际币种分列统计</span>
      </div>
      <div v-for="[curr, amt] in currencyEntries" :key="curr" class="currency-card">
        <span class="curr-label">{{ curr }} 累计精确账单（近 {{ days }} 天）</span>
        <strong class="curr-val tabular-num">{{ amt }} {{ curr }}</strong>
        <span class="curr-note">Decimal(18,6) · ROUND_HALF_EVEN · 独立币种口径</span>
      </div>
      <div class="currency-card metrics">
        <span class="curr-label">Token 结构（输入 / 输出 / 缓存）</span>
        <strong class="curr-val tabular-num">{{ (analytics?.summary.total_tokens ?? 0).toLocaleString() }}</strong>
        <span class="curr-note tabular-num">
          In {{ (analytics?.summary.input_tokens ?? 0).toLocaleString() }} · Out
          {{ (analytics?.summary.output_tokens ?? 0).toLocaleString() }} · Cached
          {{ (analytics?.summary.cached_tokens ?? 0).toLocaleString() }}
        </span>
      </div>
      <div class="currency-card metrics">
        <span class="curr-label">调用质量（失败率 / 降级切换）</span>
        <strong class="curr-val tabular-num">{{ analytics?.summary.failure_rate_pct ?? 0 }}% 失败率</strong>
        <span class="curr-note tabular-num">
          总调用 {{ analytics?.summary.total_calls ?? 0 }} · 故障切换 {{ analytics?.summary.fallback_calls ?? 0 }} · 平均延迟
          {{ analytics?.summary.avg_latency_ms ?? 0 }}ms
        </span>
      </div>
    </div>

    <!-- ECharts Daily Token Trend -->
    <div class="chart-card">
      <div class="chart-head">
        <h4>每日 Token 消耗与调用次数趋势（近 {{ days }} 天）</h4>
        <span class="sub-label">来源：GET /ai-api/api/v1/ai/analytics/usage-cost</span>
      </div>
      <EChartBox
        :option="tokenTrendOption"
        :empty="(analytics?.daily_token_trend.length ?? 0) === 0"
        empty-title="暂无 Token 消耗趋势数据"
        empty-description="发起任意模型推理或流式调用后，将自动呈现输入/输出 Token 与调用量真实时序曲线。"
        height="250px"
      />
    </div>

    <!-- Model & Application Dimension Breakdown Tables -->
    <div class="tables-grid">
      <div class="sub-table-box">
        <h4>按模型与币种维度统计</h4>
        <el-table :data="analytics?.by_model ?? []" border size="small" empty-text="暂无模型维度流水">
          <el-table-column prop="model_name" label="模型" min-width="135" />
          <el-table-column prop="currency" label="币种" width="65" />
          <el-table-column prop="calls" label="调用" width="65" />
          <el-table-column prop="total_tokens" label="总 Token" width="95" />
          <el-table-column prop="total_cost" label="精确成本" width="110" />
          <el-table-column label="均耗" width="75">
            <template #default="{ row }">{{ row.avg_latency_ms }}ms</template>
          </el-table-column>
        </el-table>
      </div>

      <div class="sub-table-box">
        <h4>按业务应用维度成本归属</h4>
        <el-table :data="analytics?.by_application ?? []" border size="small" empty-text="暂无业务应用调用流水">
          <el-table-column prop="application_id" label="业务应用" min-width="130">
            <template #default="{ row }">
              <code class="eaop-code-pill">{{ row.application_id }}</code>
            </template>
          </el-table-column>
          <el-table-column prop="currency" label="币种" width="70" />
          <el-table-column prop="calls" label="调用" width="70" />
          <el-table-column prop="total_tokens" label="Token" width="95" />
          <el-table-column prop="total_cost" label="精确成本" width="115" />
        </el-table>
      </div>
    </div>

    <!-- Daily & Monthly Currency Ledger -->
    <div class="tables-grid">
      <div class="sub-table-box">
        <h4>按日分币种成本账单</h4>
        <el-table :data="analytics?.daily_costs_by_currency ?? []" border size="small" empty-text="暂无日账单">
          <el-table-column prop="date" label="日期" width="120" />
          <el-table-column prop="currency" label="币种" width="80" />
          <el-table-column prop="total_cost" label="当日精确成本" min-width="130" />
        </el-table>
      </div>

      <div class="sub-table-box">
        <h4>按月分币种成本账单</h4>
        <el-table :data="analytics?.monthly_costs_by_currency ?? []" border size="small" empty-text="暂无月账单">
          <el-table-column prop="month" label="月份" width="120" />
          <el-table-column prop="currency" label="币种" width="80" />
          <el-table-column prop="total_cost" label="当月精确成本" min-width="130" />
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { EChartsOption } from 'echarts'
import EChartBox from '@/components/EChartBox.vue'
import type { GatewayUsageCostAnalytics } from '@/types/aiGateway'

const props = defineProps<{
  analytics: GatewayUsageCostAnalytics | null
  days: number
}>()

const emit = defineEmits<{
  'update:days': [val: number]
  refresh: []
}>()

function onDaysChange(val: string | number | boolean | undefined): void {
  const num = Number(val)
  if (Number.isFinite(num) && num > 0) {
    emit('update:days', num)
  }
}

const currencyEntries = computed(() => Object.entries(props.analytics?.summary.costs_by_currency ?? {}))

const tokenTrendOption = computed<EChartsOption | null>(() => {
  const points = props.analytics?.daily_token_trend ?? []
  if (points.length === 0) return null
  return {
    tooltip: { trigger: 'axis' },
    legend: {
      top: 0,
      textStyle: { color: '#94A3B8', fontSize: 11 },
    },
    grid: { left: 48, right: 48, top: 34, bottom: 26 },
    xAxis: {
      type: 'category',
      data: points.map((p) => p.date),
      axisLabel: { color: '#94A3B8', fontSize: 11 },
    },
    yAxis: [
      {
        type: 'value',
        name: 'Tokens',
        axisLabel: { color: '#94A3B8', fontSize: 11 },
        splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } },
      },
      {
        type: 'value',
        name: 'Calls',
        axisLabel: { color: '#94A3B8', fontSize: 11 },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: 'Input Tokens',
        type: 'bar',
        stack: 'tok',
        itemStyle: { color: '#38BDF8', borderRadius: [0, 0, 0, 0] },
        data: points.map((p) => p.input_tokens),
      },
      {
        name: 'Output Tokens',
        type: 'bar',
        stack: 'tok',
        itemStyle: { color: '#818CF8', borderRadius: [4, 4, 0, 0] },
        data: points.map((p) => p.output_tokens),
      },
      {
        name: '调用次数',
        type: 'line',
        yAxisIndex: 1,
        smooth: true,
        itemStyle: { color: '#22D3EE' },
        data: points.map((p) => p.calls),
      },
    ],
  }
})
</script>

<style scoped>
.panel-wrap {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.toolbar-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.toolbar-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}
.toolbar-desc,
.sub-label {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
.toolbar-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}
.currency-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}
.currency-card {
  padding: 14px;
  border-radius: 10px;
  background: rgba(15, 23, 42, 0.58);
  border: 1px solid rgba(56, 189, 248, 0.25);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.currency-card.metrics {
  border-color: var(--eaop-border-subtle);
}
.curr-label {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}
.curr-val {
  font-size: 20px;
  color: var(--eaop-text-primary);
}
.curr-note {
  font-size: 11px;
  color: var(--eaop-text-muted);
}
.chart-card,
.sub-table-box {
  padding: 14px;
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.48);
  border: 1px solid var(--eaop-border-subtle);
}
.chart-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}
.chart-head h4,
.sub-table-box h4 {
  margin: 0 0 10px;
  font-size: 13px;
  color: var(--eaop-text-primary);
}
.chart-head h4 {
  margin-bottom: 0;
}
.tables-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
@media (max-width: 1024px) {
  .tables-grid {
    grid-template-columns: 1fr;
  }
}
</style>
