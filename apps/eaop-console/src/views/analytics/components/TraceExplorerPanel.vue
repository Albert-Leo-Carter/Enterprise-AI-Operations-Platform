<template>
  <div class="obs-panel">
    <div class="panel-toolbar">
      <div class="toolbar-filters">
        <el-input v-model="filters.trace_id" size="small" clearable placeholder="精确检索 trace_id" style="width: 200px" @keyup.enter="loadTraces" />
        <el-select v-model="filters.source_module" size="small" clearable placeholder="全部模块" style="width: 145px" @change="loadTraces">
          <el-option v-for="m in MODULE_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
        </el-select>
        <el-select v-model="filters.status" size="small" clearable placeholder="状态" style="width: 115px" @change="loadTraces">
          <el-option label="OK" value="OK" />
          <el-option label="ERROR" value="ERROR" />
          <el-option label="TIMEOUT" value="TIMEOUT" />
          <el-option label="CANCELLED" value="CANCELLED" />
        </el-select>
        <el-input v-model="filters.model_code" size="small" clearable placeholder="模型编码" style="width: 145px" @keyup.enter="loadTraces" />
        <el-input-number v-model="filters.min_latency_ms" size="small" :min="0" :step="100" placeholder="最小延迟 ms" style="width: 135px" />
        <el-button size="small" type="primary" plain :loading="loading" @click="loadTraces">检索调用链</el-button>
      </div>
      <span class="trace-count tabular-num">共 {{ total }} 条调用链</span>
    </div>

    <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon :closable="false" />

    <el-table v-if="traces.length > 0" :data="traces" size="small" v-loading="loading">
      <el-table-column prop="trace_id" label="Trace ID" min-width="190">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.trace_id }}</code>
        </template>
      </el-table-column>
      <el-table-column label="跨越模块" min-width="180">
        <template #default="{ row }">
          <div class="module-tags">
            <el-tag v-for="mod in row.modules" :key="mod" size="small" effect="dark" type="info">{{ mod }}</el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column prop="span_count" label="Spans" width="75" align="right" />
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag size="small" :type="row.status === 'OK' ? 'success' : 'danger'">{{ row.status }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="端到端延迟" width="110" align="right">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.total_latency_ms }} ms</span>
        </template>
      </el-table-column>
      <el-table-column prop="total_tokens" label="Tokens" width="95" align="right" />
      <el-table-column label="多币种成本" min-width="150">
        <template #default="{ row }">
          <span class="tabular-num">{{ formatCurrencyMap(row.cost_by_currency) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="最近时间" width="150">
        <template #default="{ row }">
          <span class="tabular-num">{{ formatDateTime(row.latest_at) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="110" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openTraceDrawer(row.trace_id)">
            Span 时间线
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-empty v-else-if="!loading" description="暂无符合条件的跨服务调用链（零虚构数据）" :image-size="60" />

    <!-- Span Timeline Drawer -->
    <el-drawer
      v-model="drawerVisible"
      :title="`跨服务 Span 调用链时间线 · ${activeTraceId}`"
      size="680px"
      destroy-on-close
    >
      <div v-loading="loadingDetail" class="drawer-body">
        <template v-if="traceDetail">
          <div class="trace-meta-grid">
            <div class="meta-box">
              <span class="meta-label">Span 总数</span>
              <strong class="tabular-num">{{ traceDetail.span_count }}</strong>
            </div>
            <div class="meta-box">
              <span class="meta-label">累计耗时</span>
              <strong class="tabular-num">{{ traceDetail.total_latency_ms }} ms</strong>
            </div>
            <div class="meta-box">
              <span class="meta-label">累计 Tokens</span>
              <strong class="tabular-num">{{ traceDetail.total_tokens }}</strong>
            </div>
            <div class="meta-box">
              <span class="meta-label">成本汇总</span>
              <strong class="tabular-num">{{ formatCurrencyMap(traceDetail.cost_by_currency) }}</strong>
            </div>
          </div>

          <div v-if="Object.keys(traceDetail.cross_module_eaop_ai_refs).length > 0" class="cross-refs">
            <span class="cross-refs-title">eaop_ai 同库只读关联记录：</span>
            <el-tag
              v-for="(cnt, mod) in traceDetail.cross_module_eaop_ai_refs"
              :key="mod"
              size="small"
              type="success"
              effect="plain"
            >
              {{ mod }}: {{ cnt }} 条
            </el-tag>
          </div>

          <div class="span-timeline">
            <div v-for="sp in traceDetail.spans" :key="sp.id" class="span-item">
              <div class="span-item-head">
                <div class="span-left">
                  <el-tag size="small" :type="sp.status === 'OK' ? 'success' : 'danger'">{{ sp.status }}</el-tag>
                  <code class="eaop-code-pill">{{ sp.source_module }}</code>
                  <strong class="span-op">{{ sp.operation_name }}</strong>
                </div>
                <span class="tabular-num span-latency">{{ sp.latency_ms }} ms</span>
              </div>

              <div class="span-bar-track">
                <div
                  class="span-bar-fill"
                  :class="{ 'is-error': sp.status !== 'OK' }"
                  :style="{ width: `${computeBarPct(sp.latency_ms, traceDetail.total_latency_ms)}%` }"
                />
              </div>

              <div class="span-sub-meta tabular-num">
                <span>Span: {{ sp.span_id }}</span>
                <span v-if="sp.parent_span_id">Parent: {{ sp.parent_span_id }}</span>
                <span v-if="sp.model_code">Model: {{ sp.model_code }}</span>
                <span v-if="sp.agent_code">Agent: {{ sp.agent_code }}</span>
                <span>Tokens: {{ sp.input_tokens }} / {{ sp.output_tokens }}</span>
                <span>Cost: {{ sp.cost_decimal }} {{ sp.currency }}</span>
              </div>

              <el-alert
                v-if="sp.error_message_redacted"
                :title="`脱敏错误：${sp.error_message_redacted}`"
                type="error"
                :closable="false"
                style="margin-top: 6px"
              />

              <pre v-if="Object.keys(sp.attributes_redacted || {}).length > 0" class="span-attrs">{{ JSON.stringify(sp.attributes_redacted, null, 2) }}</pre>
            </div>
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { getTraceDetailApi, listTracesApi } from '@/api/observability'
import { extractErrorMessage } from '@/api/client'
import type { TraceDetailData, TraceSummaryItem } from '@/types/observability'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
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
const errorMsg = ref('')
const total = ref(0)
const traces = ref<TraceSummaryItem[]>([])

const drawerVisible = ref(false)
const loadingDetail = ref(false)
const activeTraceId = ref('')
const traceDetail = ref<TraceDetailData | null>(null)

const filters = reactive<{
  trace_id: string
  source_module: string
  status: string
  model_code: string
  min_latency_ms: number | undefined
}>({
  trace_id: '',
  source_module: '',
  status: '',
  model_code: '',
  min_latency_ms: undefined,
})

function formatCurrencyMap(map: Record<string, string>): string {
  const entries = Object.entries(map || {})
  if (entries.length === 0) return '—'
  return entries.map(([c, v]) => `${v} ${c}`).join(' / ')
}

function computeBarPct(latencyMs: number, totalMs: number): number {
  if (!totalMs || totalMs <= 0) return 8
  return Math.max(6, Math.min(100, Math.round((latencyMs / totalMs) * 100)))
}

async function loadTraces(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    const res = await listTracesApi({
      trace_id: filters.trace_id.trim() || undefined,
      source_module: filters.source_module || undefined,
      status: filters.status || undefined,
      model_code: filters.model_code.trim() || undefined,
      min_latency_ms: filters.min_latency_ms !== undefined ? filters.min_latency_ms : undefined,
      target_tenant_id: props.targetTenantId || undefined,
      limit: 50,
    })
    total.value = res.total
    traces.value = res.items
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, '检索调用链失败')
    traces.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function openTraceDrawer(traceId: string): Promise<void> {
  activeTraceId.value = traceId
  drawerVisible.value = true
  loadingDetail.value = true
  traceDetail.value = null
  try {
    traceDetail.value = await getTraceDetailApi(traceId, props.targetTenantId || undefined)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载 Span 时间线详情失败'))
  } finally {
    loadingDetail.value = false
  }
}

watch(
  () => props.targetTenantId,
  () => {
    void loadTraces()
  }
)

onMounted(() => {
  void loadTraces()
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

.toolbar-filters {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.trace-count {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.module-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.trace-meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.meta-box {
  padding: 10px 12px;
  border-radius: var(--eaop-radius-sm);
  background: rgba(3, 7, 18, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.meta-label {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.cross-refs {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.cross-refs-title {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.span-timeline {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.span-item {
  padding: 12px;
  border-radius: var(--eaop-radius-sm);
  background: rgba(11, 21, 44, 0.65);
  border: 1px solid var(--eaop-border-subtle);
}

.span-item-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.span-left {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.span-op {
  font-size: 13px;
  color: var(--eaop-text-primary);
}

.span-latency {
  font-size: 12px;
  font-weight: 600;
  color: var(--eaop-cyan);
}

.span-bar-track {
  height: 6px;
  border-radius: 3px;
  background: rgba(148, 163, 184, 0.14);
  overflow: hidden;
  margin-bottom: 8px;
}

.span-bar-fill {
  height: 100%;
  background: linear-gradient(90deg, #38bdf8, #22d3ee);
  border-radius: 3px;
}

.span-bar-fill.is-error {
  background: linear-gradient(90deg, #f59e0b, #ef4444);
}

.span-sub-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 11px;
  color: var(--eaop-text-secondary);
}

.span-attrs {
  margin: 8px 0 0;
  padding: 8px 10px;
  border-radius: 6px;
  background: rgba(3, 7, 18, 0.6);
  color: #cbd5e1;
  font-size: 11px;
  overflow-x: auto;
}
</style>
