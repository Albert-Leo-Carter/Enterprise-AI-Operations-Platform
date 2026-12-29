<template>
  <div class="obs-panel">
    <div class="panel-toolbar">
      <div class="toolbar-filters">
        <el-button size="small" plain :loading="loading" @click="loadAll">刷新评测数据</el-button>
      </div>
      <div class="toolbar-actions">
        <el-button
          size="small"
          type="primary"
          plain
          :disabled="isReadonly || !canManageEval"
          @click="datasetDialogVisible = true"
        >
          新建 Golden Dataset
        </el-button>
        <el-button
          size="small"
          type="primary"
          :disabled="isReadonly || !canManageEval || datasets.length === 0"
          @click="openRunDialog"
        >
          执行 Eval Run 评测
        </el-button>
      </div>
    </div>

    <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon :closable="false" />

    <!-- Eval Quality Metrics ECharts -->
    <div class="eval-chart-box">
      <div class="sub-head">
        <span class="sub-title">Eval Run 准确率 / 忠实度 / 幻觉率 指标趋势</span>
        <span class="sub-meta">来源：GET /obs-api/api/v1/ai/observability/evaluations（零虚构分数）</span>
      </div>
      <EChartBox
        :option="evalChartOption"
        :empty="runs.length === 0"
        empty-title="暂无 Eval Run 评测记录"
        empty-description="创建 Golden Dataset 并发起确定性 Eval Run 后，自动绘制准确率、忠实度与幻觉率对比图。"
        height="240px"
      />
    </div>

    <!-- Datasets Table -->
    <div class="section-block">
      <div class="section-title">Golden Dataset 基准集（{{ datasets.length }} 个 · 用例自动脱敏存储）</div>
      <el-table v-if="datasets.length > 0" :data="datasets" size="small" v-loading="loading">
        <el-table-column prop="dataset_code" label="数据集编码" min-width="150">
          <template #default="{ row }">
            <code class="eaop-code-pill">{{ row.dataset_code }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="160" />
        <el-table-column prop="domain" label="业务域" width="110" />
        <el-table-column prop="version" label="版本" width="80" />
        <el-table-column prop="case_count" label="用例数" width="80" align="right" />
        <el-table-column label="创建时间" width="150">
          <template #default="{ row }">
            <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else-if="!loading" description="暂无 Golden Dataset 基准数据集" :image-size="52" />
    </div>

    <!-- Eval Runs Table -->
    <div class="section-block">
      <div class="section-title">Eval Run 基准评测历史（{{ runs.length }} 次）</div>
      <el-table v-if="runs.length > 0" :data="runs" size="small" v-loading="loading">
        <el-table-column prop="dataset_code" label="数据集" width="140">
          <template #default="{ row }">
            <code class="eaop-code-pill">{{ row.dataset_code }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="target_module" label="目标模块" width="120" />
        <el-table-column prop="model_code" label="评测模型" min-width="140" />
        <el-table-column label="通过率" width="110">
          <template #default="{ row }">
            <span class="tabular-num">{{ row.passed_cases }}/{{ row.total_cases }} ({{ (row.accuracy_score * 100).toFixed(1) }}%)</span>
          </template>
        </el-table-column>
        <el-table-column label="忠实度" width="90" align="right">
          <template #default="{ row }">
            <span class="tabular-num">{{ (row.faithfulness_score * 100).toFixed(1) }}%</span>
          </template>
        </el-table-column>
        <el-table-column label="幻觉率" width="90" align="right">
          <template #default="{ row }">
            <el-tag size="small" :type="row.hallucination_rate > 0.2 ? 'danger' : 'success'">
              {{ (row.hallucination_rate * 100).toFixed(1) }}%
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="P95 延迟" width="95" align="right">
          <template #default="{ row }">
            <span class="tabular-num">{{ row.p95_latency_ms }} ms</span>
          </template>
        </el-table-column>
        <el-table-column label="成本" width="130" align="right">
          <template #default="{ row }">
            <span class="tabular-num">{{ row.total_cost }} {{ row.currency }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="95" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openRunDetail(row.id)">用例明细</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else-if="!loading" description="暂无 Eval Run 评测记录" :image-size="52" />
    </div>

    <!-- Create Golden Dataset Dialog -->
    <el-dialog v-model="datasetDialogVisible" title="新建 Golden Dataset 基准数据集" width="560px" destroy-on-close>
      <el-form :model="dsForm" label-width="100px" size="small">
        <el-form-item label="数据集编码" required>
          <el-input v-model="dsForm.dataset_code" placeholder="如 finance_rag_golden" />
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="dsForm.name" placeholder="如 财务对账制度 RAG 基准集" />
        </el-form-item>
        <el-form-item label="业务域">
          <el-input v-model="dsForm.domain" placeholder="如 finance / general" />
        </el-form-item>
        <el-form-item label="版本">
          <el-input v-model="dsForm.version" placeholder="v1" />
        </el-form-item>
        <el-form-item label="示例输入" required>
          <el-input v-model="dsForm.caseInput" type="textarea" :rows="2" placeholder="输入问题或指令" />
        </el-form-item>
        <el-form-item label="期望输出" required>
          <el-input v-model="dsForm.expectedOutput" type="textarea" :rows="2" placeholder="标准参考答案" />
        </el-form-item>
        <el-form-item label="参考上下文">
          <el-input v-model="dsForm.referenceContext" type="textarea" :rows="2" placeholder="可选 Grounding 上下文" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="datasetDialogVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="submitting" :disabled="isReadonly" @click="handleCreateDataset">
          保存数据集
        </el-button>
      </template>
    </el-dialog>

    <!-- Execute Eval Run Dialog -->
    <el-dialog v-model="runDialogVisible" title="执行确定性 Eval Run 评测" width="520px" destroy-on-close>
      <el-form :model="runForm" label-width="105px" size="small">
        <el-form-item label="选择数据集" required>
          <el-select v-model="runForm.dataset_id" style="width: 100%">
            <el-option v-for="ds in datasets" :key="ds.id" :label="`${ds.name} (${ds.dataset_code}:${ds.version})`" :value="ds.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标模块">
          <el-select v-model="runForm.target_module" style="width: 100%">
            <el-option label="M6 RAG Engine" value="rag_engine" />
            <el-option label="M3 Model Gateway" value="model_gateway" />
            <el-option label="M4 Agent Engine" value="agent_engine" />
            <el-option label="M5 Orchestration" value="orchestration" />
          </el-select>
        </el-form-item>
        <el-form-item label="模型编码" required>
          <el-input v-model="runForm.model_code" placeholder="如 qwen-max / gpt-4o" />
        </el-form-item>
        <el-form-item label="计费币种">
          <el-input v-model="runForm.currency" placeholder="USD / CNY" />
        </el-form-item>
        <el-form-item label="通过阈值">
          <el-slider v-model="runForm.pass_threshold" :min="0.1" :max="1" :step="0.05" show-input />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="runDialogVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="submitting" :disabled="isReadonly" @click="handleRunEval">
          启动评测
        </el-button>
      </template>
    </el-dialog>

    <!-- Eval Run Case Results Drawer -->
    <el-drawer v-model="detailDrawerVisible" title="Eval Run 用例级评测明细（脱敏）" size="680px" destroy-on-close>
      <div v-loading="loadingDetail" class="drawer-body">
        <template v-if="activeRunDetail">
          <div class="run-summary-bar tabular-num">
            <span>数据集：<strong>{{ activeRunDetail.dataset_code }}</strong></span>
            <span>准确率：<strong>{{ (activeRunDetail.accuracy_score * 100).toFixed(1) }}%</strong></span>
            <span>忠实度：<strong>{{ (activeRunDetail.faithfulness_score * 100).toFixed(1) }}%</strong></span>
            <span>幻觉率：<strong>{{ (activeRunDetail.hallucination_rate * 100).toFixed(1) }}%</strong></span>
          </div>
          <el-table :data="activeRunDetail.case_results || []" size="small">
            <el-table-column prop="case_index" label="#" width="50" />
            <el-table-column label="结果" width="75">
              <template #default="{ row }">
                <el-tag size="small" :type="row.passed ? 'success' : 'danger'">{{ row.passed ? 'PASS' : 'FAIL' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="input_preview_redacted" label="输入预览" min-width="140" show-overflow-tooltip />
            <el-table-column prop="actual_preview_redacted" label="实际输出" min-width="140" show-overflow-tooltip />
            <el-table-column prop="rationale_redacted" label="评分依据" min-width="170" show-overflow-tooltip />
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import type { EChartsOption } from 'echarts'
import { ElMessage } from 'element-plus'
import EChartBox from '@/components/EChartBox.vue'
import {
  createEvalDatasetApi,
  createEvalRunApi,
  getEvalRunDetailApi,
  listEvalDatasetsApi,
  listEvalRunsApi,
} from '@/api/observability'
import { extractErrorMessage } from '@/api/client'
import type { EvalDatasetRecord, EvalRunRecord, ObsSourceModule } from '@/types/observability'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canManageEval: boolean
  targetTenantId?: string
}>()

const loading = ref(false)
const submitting = ref(false)
const errorMsg = ref('')
const datasets = ref<EvalDatasetRecord[]>([])
const runs = ref<EvalRunRecord[]>([])

const datasetDialogVisible = ref(false)
const runDialogVisible = ref(false)
const detailDrawerVisible = ref(false)
const loadingDetail = ref(false)
const activeRunDetail = ref<EvalRunRecord | null>(null)

const dsForm = reactive({
  dataset_code: '',
  name: '',
  domain: 'finance',
  version: 'v1',
  caseInput: '',
  expectedOutput: '',
  referenceContext: '',
})

const runForm = reactive<{
  dataset_id: string
  target_module: ObsSourceModule
  model_code: string
  currency: string
  pass_threshold: number
}>({
  dataset_id: '',
  target_module: 'rag_engine',
  model_code: 'qwen-max',
  currency: 'USD',
  pass_threshold: 0.6,
})

const evalChartOption = computed<EChartsOption | null>(() => {
  if (runs.value.length === 0) return null
  const ordered = [...runs.value].slice(0, 12).reverse()
  return {
    tooltip: { trigger: 'axis' },
    legend: { bottom: 0, textStyle: { color: '#94a3b8', fontSize: 11 } },
    grid: { left: 46, right: 20, top: 18, bottom: 34 },
    xAxis: {
      type: 'category',
      data: ordered.map((r, idx) => `${r.dataset_code} #${idx + 1}`),
      axisLabel: { color: '#94a3b8', fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      name: '%',
      max: 100,
      splitLine: { lineStyle: { color: 'rgba(148,163,184,0.12)' } },
    },
    series: [
      {
        name: '准确率 (%)',
        type: 'bar',
        barMaxWidth: 20,
        itemStyle: { color: '#10b981', borderRadius: [4, 4, 0, 0] },
        data: ordered.map((r) => Number((r.accuracy_score * 100).toFixed(1))),
      },
      {
        name: '忠实度 (%)',
        type: 'bar',
        barMaxWidth: 20,
        itemStyle: { color: '#38bdf8', borderRadius: [4, 4, 0, 0] },
        data: ordered.map((r) => Number((r.faithfulness_score * 100).toFixed(1))),
      },
      {
        name: '幻觉率 (%)',
        type: 'line',
        smooth: true,
        itemStyle: { color: '#ef4444' },
        data: ordered.map((r) => Number((r.hallucination_rate * 100).toFixed(1))),
      },
    ],
  }
})

async function loadAll(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    const [dsRes, runRes] = await Promise.all([
      listEvalDatasetsApi(props.targetTenantId || undefined),
      listEvalRunsApi({ target_tenant_id: props.targetTenantId || undefined, limit: 30 }),
    ])
    datasets.value = dsRes.items
    runs.value = runRes.items
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, '加载 Golden Dataset 与评测记录失败')
  } finally {
    loading.value = false
  }
}

function openRunDialog(): void {
  if (!runForm.dataset_id && datasets.value.length > 0) {
    runForm.dataset_id = datasets.value[0].id
  }
  runDialogVisible.value = true
}

async function handleCreateDataset(): Promise<void> {
  if (!dsForm.dataset_code.trim() || !dsForm.name.trim() || !dsForm.caseInput.trim() || !dsForm.expectedOutput.trim()) {
    ElMessage.warning('请填写数据集编码、名称与至少一条基准用例')
    return
  }
  submitting.value = true
  try {
    await createEvalDatasetApi({
      dataset_code: dsForm.dataset_code.trim(),
      name: dsForm.name.trim(),
      domain: dsForm.domain.trim() || 'general',
      version: dsForm.version.trim() || 'v1',
      cases: [
        {
          input: dsForm.caseInput.trim(),
          expected_output: dsForm.expectedOutput.trim(),
          reference_context: dsForm.referenceContext.trim(),
          expected_keywords: [],
        },
      ],
    })
    ElMessage.success('Golden Dataset 创建成功')
    datasetDialogVisible.value = false
    dsForm.dataset_code = ''
    dsForm.name = ''
    dsForm.caseInput = ''
    dsForm.expectedOutput = ''
    dsForm.referenceContext = ''
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建 Golden Dataset 失败'))
  } finally {
    submitting.value = false
  }
}

async function handleRunEval(): Promise<void> {
  if (!runForm.dataset_id || !runForm.model_code.trim()) {
    ElMessage.warning('请选择数据集并填写模型编码')
    return
  }
  submitting.value = true
  try {
    await createEvalRunApi({
      dataset_id: runForm.dataset_id,
      target_module: runForm.target_module,
      model_code: runForm.model_code.trim(),
      currency: runForm.currency.trim().toUpperCase() || 'USD',
      pass_threshold: runForm.pass_threshold,
    })
    ElMessage.success('Eval Run 评测完成，已同步记录 Trace 与成本总账')
    runDialogVisible.value = false
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行 Eval Run 失败'))
  } finally {
    submitting.value = false
  }
}

async function openRunDetail(runId: string): Promise<void> {
  detailDrawerVisible.value = true
  loadingDetail.value = true
  activeRunDetail.value = null
  try {
    activeRunDetail.value = await getEvalRunDetailApi(runId, props.targetTenantId || undefined)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载评测用例明细失败'))
  } finally {
    loadingDetail.value = false
  }
}

watch(
  () => props.targetTenantId,
  () => {
    void loadAll()
  }
)

onMounted(() => {
  void loadAll()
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

.eval-chart-box {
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

.section-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.section-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.run-summary-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  padding: 10px 12px;
  border-radius: var(--eaop-radius-sm);
  background: rgba(3, 7, 18, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  font-size: 12px;
}
</style>
