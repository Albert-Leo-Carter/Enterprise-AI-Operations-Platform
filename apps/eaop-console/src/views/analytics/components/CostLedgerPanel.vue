<template>
  <div class="obs-panel">
    <div class="panel-toolbar">
      <div class="toolbar-filters">
        <el-select v-model="filters.source_module" size="small" clearable placeholder="全部模块" style="width: 150px" @change="loadLedger">
          <el-option v-for="m in MODULE_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
        </el-select>
        <el-input v-model="filters.currency" size="small" clearable placeholder="币种 (如 USD/CNY)" style="width: 140px" @keyup.enter="loadLedger" />
        <el-input v-model="filters.model_code" size="small" clearable placeholder="模型编码" style="width: 160px" @keyup.enter="loadLedger" />
        <el-button size="small" type="primary" plain :loading="loading" @click="loadLedger">查询总账</el-button>
      </div>
      <div class="toolbar-actions">
        <el-button size="small" type="success" plain :loading="exporting" @click="handleExportCsv">
          导出脱敏 CSV
        </el-button>
      </div>
    </div>

    <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon :closable="false" />

    <!-- Multi-currency Decimal(18,6) Summary Strip -->
    <div v-if="ledger && ledger.totals_by_currency.length > 0" class="currency-summary-grid">
      <div v-for="item in ledger.totals_by_currency" :key="item.currency" class="currency-card">
        <div class="currency-card-head">
          <span class="currency-badge">{{ item.currency }}</span>
          <span class="currency-meta">{{ item.record_count }} 笔流水 · {{ ledger.precision }}</span>
        </div>
        <div class="currency-total tabular-num">{{ item.total_cost }}</div>
        <div class="currency-sub tabular-num">
          输入 {{ item.input_cost }} · 输出 {{ item.output_cost }} · Tokens {{ item.total_tokens }}
        </div>
      </div>
    </div>

    <!-- ECharts Cost & Token Breakdown -->
    <div class="ledger-chart-box">
      <div class="sub-head">
        <span class="sub-title">多币种每日 Token 与精确成本分布</span>
        <span class="sub-meta">严格分币种聚合（ROUND_HALF_EVEN），来源：GET /obs-api/api/v1/ai/observability/cost-ledger</span>
      </div>
      <EChartBox
        :option="ledgerChartOption"
        :empty="!ledger || ledger.breakdown.length === 0"
        empty-title="暂无成本总账流水"
        empty-description="当前筛选条件下尚无 AI 计费流水记录；严禁渲染虚构成本曲线。"
        height="250px"
      />
    </div>

    <!-- Breakdown Table -->
    <el-table v-if="ledger && ledger.breakdown.length > 0" :data="ledger.breakdown" size="small" v-loading="loading">
      <el-table-column prop="billing_date" label="账期" width="115" />
      <el-table-column prop="currency" label="币种" width="80">
        <template #default="{ row }">
          <el-tag size="small" type="info">{{ row.currency }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="source_module" label="来源模块" width="130">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.source_module }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="model_code" label="模型编码" min-width="160" />
      <el-table-column prop="record_count" label="记录数" width="85" align="right" />
      <el-table-column prop="input_tokens" label="输入 Tokens" width="110" align="right" />
      <el-table-column prop="output_tokens" label="输出 Tokens" width="110" align="right" />
      <el-table-column prop="total_tokens" label="总 Tokens" width="110" align="right" />
      <el-table-column prop="total_cost" label="精确成本 (Decimal)" width="150" align="right">
        <template #default="{ row }">
          <span class="tabular-num cost-val">{{ row.total_cost }} {{ row.currency }}</span>
        </template>
      </el-table-column>
    </el-table>
    <el-empty v-else-if="!loading" description="暂无符合条件的成本总账记录" :image-size="60" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import type { EChartsOption } from 'echarts'
import { ElMessage } from 'element-plus'
import EChartBox from '@/components/EChartBox.vue'
import { exportCostLedgerCsvApi, getCostLedgerApi } from '@/api/observability'
import { extractErrorMessage } from '@/api/client'
import type { CostLedgerData } from '@/types/observability'

const props = defineProps<{
  days: number
  targetTenantId?: string
}>()

const MODULE_OPTIONS = [
  { label: 'M3 Model Gateway', value: 'model_gateway' },
  { label: 'M4 Agent Engine', value: 'agent_engine' },
  { label: 'M5 Orchestration', value: 'orchestration' },
  { label: 'M6 RAG Engine', value: 'rag_engine' },
  { label: 'M6 Memory', value: 'memory' },
  { label: 'M6 Tool Registry', value: 'tool_registry' },
  { label: 'M7 Observability', value: 'observability' },
]

const loading = ref(false)
const exporting = ref(false)
const errorMsg = ref('')
const ledger = ref<CostLedgerData | null>(null)
const filters = reactive({
  source_module: '',
  currency: '',
  model_code: '',
})

const ledgerChartOption = computed<EChartsOption | null>(() => {
  const rows = ledger.value?.breakdown ?? []
  if (rows.length === 0) return null

  const dates = Array.from(new Set(rows.map((r) => r.billing_date))).sort()
  const currencies = Array.from(new Set(rows.map((r) => r.currency))).sort()
  const palette = ['#38bdf8', '#8b5cf6', '#22d3ee', '#10b981', '#f59e0b']

  const series: NonNullable<EChartsOption['series']> = currencies.map((curr, idx) => ({
    name: `成本 (${curr})`,
    type: 'bar',
    barMaxWidth: 24,
    itemStyle: { color: palette[idx % palette.length], borderRadius: [4, 4, 0, 0] },
    data: dates.map((d) => {
      const sum = rows
        .filter((r) => r.billing_date === d && r.currency === curr)
        .reduce((acc, r) => acc + Number(r.total_cost), 0)
      return Number(sum.toFixed(6))
    }),
  }))

  series.push({
    name: '总 Tokens',
    type: 'line',
    yAxisIndex: 1,
    smooth: true,
    itemStyle: { color: '#22d3ee' },
    data: dates.map((d) =>
      rows.filter((r) => r.billing_date === d).reduce((acc, r) => acc + r.total_tokens, 0)
    ),
  })

  return {
    tooltip: { trigger: 'axis' },
    legend: { bottom: 0, textStyle: { color: '#94a3b8', fontSize: 11 } },
    grid: { left: 56, right: 56, top: 18, bottom: 36 },
    xAxis: { type: 'category', data: dates },
    yAxis: [
      { type: 'value', name: 'Cost', splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } } },
      { type: 'value', name: 'Tokens', splitLine: { show: false } },
    ],
    series,
  }
})

async function loadLedger(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    ledger.value = await getCostLedgerApi({
      days: props.days,
      source_module: filters.source_module || undefined,
      currency: filters.currency.trim().toUpperCase() || undefined,
      model_code: filters.model_code.trim() || undefined,
      target_tenant_id: props.targetTenantId || undefined,
    })
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, '拉取多币种成本总账失败')
    ledger.value = null
  } finally {
    loading.value = false
  }
}

async function handleExportCsv(): Promise<void> {
  exporting.value = true
  try {
    const csvContent = await exportCostLedgerCsvApi({
      days: props.days,
      source_module: filters.source_module || undefined,
      currency: filters.currency.trim().toUpperCase() || undefined,
      model_code: filters.model_code.trim() || undefined,
      target_tenant_id: props.targetTenantId || undefined,
    })
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `eaop-ai-cost-ledger-${props.days}d.csv`
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
    ElMessage.success('已导出脱敏多币种成本总账 CSV（不含任何 Prompt 或密钥）')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, 'CSV 导出失败'))
  } finally {
    exporting.value = false
  }
}

watch(
  () => [props.days, props.targetTenantId],
  () => {
    void loadLedger()
  }
)

onMounted(() => {
  void loadLedger()
})
</script>

<style scoped>
.obs-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.toolbar-filters,
.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.currency-summary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}

.currency-card {
  padding: 14px 16px;
  border-radius: var(--eaop-radius-sm);
  background: rgba(3, 7, 18, 0.48);
  border: 1px solid var(--eaop-border-ai);
}

.currency-card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}

.currency-badge {
  font-size: 12px;
  font-weight: 700;
  color: var(--eaop-ai-violet);
}

.currency-meta {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.currency-total {
  font-size: 20px;
  font-weight: 700;
  color: var(--eaop-text-primary);
}

.currency-sub {
  margin-top: 4px;
  font-size: 11px;
  color: var(--eaop-text-secondary);
}

.ledger-chart-box {
  padding: 12px 14px;
  border-radius: var(--eaop-radius-sm);
  background: rgba(3, 7, 18, 0.3);
  border: 1px solid var(--eaop-border-subtle);
}

.sub-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
  flex-wrap: wrap;
  gap: 6px;
}

.sub-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.sub-meta {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.cost-val {
  color: var(--eaop-cyan);
  font-weight: 600;
}
</style>
