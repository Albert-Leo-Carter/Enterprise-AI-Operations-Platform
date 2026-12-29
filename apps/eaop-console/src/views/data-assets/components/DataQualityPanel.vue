<template>
  <div class="data-panel">
    <div class="panel-toolbar">
      <div class="toolbar-left">
        <el-input
          v-model="assetFilter"
          placeholder="按资产全名筛选 (如 eaop_erp.public.orders)"
          clearable
          size="small"
          style="width: 260px"
          @keyup.enter="refreshAll"
        />
        <el-button size="small" plain :loading="loading" @click="refreshAll">刷新</el-button>
      </div>
      <div class="toolbar-right">
        <el-button
          type="primary"
          size="small"
          :disabled="isReadonly || !canManage"
          @click="openRuleDialog"
        >
          新建质量规则
        </el-button>
        <el-button
          type="success"
          size="small"
          :disabled="isReadonly || !canExecute"
          @click="openEvalDialog"
        >
          执行 DuckDB 探查
        </el-button>
      </div>
    </div>

    <!-- Score Summary Cards + EChartBox Historical Trend -->
    <div class="quality-overview-grid">
      <div class="score-cards">
        <div class="score-card">
          <div class="score-label">最新质量综合评分</div>
          <div class="score-value tabular-num">
            {{ latestRun ? `${(Number(latestRun.overall_score) * 100).toFixed(2)}%` : '—' }}
          </div>
          <div class="score-meta">
            {{ latestRun ? `引擎：${latestRun.engine_name} · ${latestRun.status}` : '暂无探查记录' }}
          </div>
        </div>
        <div class="score-card">
          <div class="score-label">规则通过情况</div>
          <div class="score-value tabular-num">
            {{ latestRun ? `${latestRun.rules_passed} / ${latestRun.rules_evaluated}` : '—' }}
          </div>
          <div class="score-meta">
            {{ latestRun ? `探查样本：${latestRun.total_rows} 行` : '支持 5 类规则 + Decimal(18,6)' }}
          </div>
        </div>
        <div class="score-card">
          <div class="score-label">已配置规则 / 历史探查</div>
          <div class="score-value tabular-num">{{ rules.length }} / {{ runs.length }}</div>
          <div class="score-meta">Append-Only 探查日志不可篡改</div>
        </div>
      </div>

      <div class="trend-card">
        <div class="trend-head">
          <strong>数据质量历史评分趋势（DuckDB 实测）</strong>
          <span class="muted-text">共 {{ runs.length }} 次探查</span>
        </div>
        <EChartBox
          :option="trendChartOption"
          height="200px"
          :empty="runs.length === 0"
          empty-title="暂无质量探查历史趋势"
          empty-description="点击「执行 DuckDB 探查」生成真实质量评分后自动渲染趋势曲线（严禁虚构趋势数据）。"
        />
      </div>
    </div>

    <!-- Rules Table -->
    <h4 class="section-heading">质量规则配置（5 类规则 · {{ rules.length }}）</h4>
    <el-table :data="pagedRules" v-loading="loading" size="small" border>
      <el-table-column prop="rule_code" label="规则编码" width="150">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.rule_code }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="规则名称" min-width="150" show-overflow-tooltip />
      <el-table-column prop="asset_qualified_name" label="资产全名" min-width="190" show-overflow-tooltip />
      <el-table-column prop="field_name" label="字段名" width="120" />
      <el-table-column prop="rule_type" label="规则类型" width="155">
        <template #default="{ row }">
          <el-tag size="small" type="primary">{{ row.rule_type }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="阈值 / 级别" width="150">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.threshold }}</span>
          <el-tag
            size="small"
            :type="row.severity === 'CRITICAL' ? 'danger' : row.severity === 'ERROR' ? 'warning' : 'info'"
            style="margin-left: 6px"
          >
            {{ row.severity }}
          </el-tag>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="rules.length > pageSize" class="pagination-row">
      <el-pagination
        v-model:current-page="rulesPage"
        :page-size="pageSize"
        :total="rules.length"
        layout="total, prev, pager, next"
        small
      />
    </div>

    <!-- Quality Runs Table -->
    <h4 class="section-heading" style="margin-top: 12px">DuckDB 质量探查历史记录（{{ runs.length }}）</h4>
    <el-table :data="pagedRuns" v-loading="loading" size="small" border>
      <el-table-column prop="asset_qualified_name" label="资产全名" min-width="200" show-overflow-tooltip />
      <el-table-column prop="engine_name" label="执行引擎" width="105" />
      <el-table-column label="综合评分" width="110">
        <template #default="{ row }">
          <strong class="tabular-num">{{ (Number(row.overall_score) * 100).toFixed(2) }}%</strong>
        </template>
      </el-table-column>
      <el-table-column label="通过 / 评估规则" width="130">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.rules_passed }} / {{ row.rules_evaluated }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="total_rows" label="样本行数" width="95" />
      <el-table-column prop="status" label="结论" width="100">
        <template #default="{ row }">
          <el-tag size="small" :type="row.status === 'PASSED' ? 'success' : 'danger'">{{ row.status }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="执行时间" width="160">
        <template #default="{ row }">
          <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="110" fixed="right">
        <template #default="{ row }">
          <el-button size="small" link type="primary" @click="openRunDrawer(row)">规则明细</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="runs.length > pageSize" class="pagination-row">
      <el-pagination
        v-model:current-page="runsPage"
        :page-size="pageSize"
        :total="runs.length"
        layout="total, prev, pager, next"
        small
      />
    </div>

    <!-- Create Quality Rule Dialog -->
    <el-dialog v-model="ruleDialogVisible" title="新建数据质量规则" width="560px" destroy-on-close>
      <el-alert
        v-if="formError"
        :title="formError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="115px" size="small">
        <el-form-item label="规则编码" required>
          <el-input v-model="ruleForm.rule_code" placeholder="如 qr_amount_precision" />
        </el-form-item>
        <el-form-item label="规则名称" required>
          <el-input v-model="ruleForm.name" placeholder="如 金额字段 Decimal(18,6) 精度校验" />
        </el-form-item>
        <el-form-item label="资产全名" required>
          <el-input v-model="ruleForm.asset_qualified_name" placeholder="如 eaop_erp.public.orders" />
        </el-form-item>
        <el-form-item label="目标字段名" required>
          <el-input v-model="ruleForm.field_name" placeholder="如 amount (字母/下划线开头)" />
        </el-form-item>
        <el-form-item label="规则类型" required>
          <el-select v-model="ruleForm.rule_type" style="width: 100%">
            <el-option v-for="rt in RULE_TYPES" :key="rt" :label="rt" :value="rt" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="ruleForm.rule_type === 'RANGE'" label="范围参数">
          <div style="display: flex; gap: 8px; width: 100%">
            <el-input v-model="ruleForm.minVal" placeholder="最小值 min (可选)" />
            <el-input v-model="ruleForm.maxVal" placeholder="最大值 max (可选)" />
          </div>
        </el-form-item>
        <el-form-item v-if="ruleForm.rule_type === 'REGEX'" label="正则表达式" required>
          <el-input v-model="ruleForm.regexPattern" placeholder="如 ^ORD-[0-9]{6}$" />
        </el-form-item>
        <el-form-item v-if="ruleForm.rule_type === 'DECIMAL_PRECISION'" label="最大小数位">
          <el-input-number v-model="ruleForm.maxScale" :min="0" :max="12" />
        </el-form-item>
        <el-form-item label="通过率阈值">
          <el-input v-model="ruleForm.threshold" placeholder="0 ~ 1，默认 1.000000" />
        </el-form-item>
        <el-form-item label="严重级别">
          <el-radio-group v-model="ruleForm.severity">
            <el-radio-button value="WARN">WARN</el-radio-button>
            <el-radio-button value="ERROR">ERROR</el-radio-button>
            <el-radio-button value="CRITICAL">CRITICAL</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="ruleDialogVisible = false">取消</el-button>
        <el-button type="primary" size="small" :loading="submitting" @click="submitRule">创建规则</el-button>
      </template>
    </el-dialog>

    <!-- Execute DuckDB Profiling Dialog -->
    <el-dialog v-model="evalDialogVisible" title="执行 DuckDB 实时数据质量探查" width="600px" destroy-on-close>
      <el-alert
        v-if="formError"
        :title="formError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="115px" size="small">
        <el-form-item label="资产全名" required>
          <el-input v-model="evalForm.asset_qualified_name" placeholder="需与已配置质量规则的资产全名一致" />
        </el-form-item>
        <el-form-item label="指定规则编码">
          <el-input v-model="evalForm.ruleCodesText" placeholder="可选，逗号分隔；留空则执行该资产全部启用规则" />
        </el-form-item>
        <el-form-item label="探查样本 (JSON)" required>
          <el-input
            v-model="evalForm.recordsJson"
            type="textarea"
            :rows="5"
            placeholder='[{"order_id":"ORD-000001","amount":"1250.123456"}]'
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="evalDialogVisible = false">取消</el-button>
        <el-button type="success" size="small" :loading="submitting" @click="submitEval">执行探查</el-button>
      </template>
    </el-dialog>

    <!-- Run Rule Results Drawer -->
    <el-drawer v-model="runDrawerVisible" title="质量探查规则明细" size="600px">
      <template v-if="activeRun">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="资产全名" :span="2">
            <code class="eaop-code-pill">{{ activeRun.asset_qualified_name }}</code>
          </el-descriptions-item>
          <el-descriptions-item label="综合评分">
            {{ (Number(activeRun.overall_score) * 100).toFixed(2) }}%
          </el-descriptions-item>
          <el-descriptions-item label="执行引擎">{{ activeRun.engine_name }}</el-descriptions-item>
          <el-descriptions-item label="Trace ID" :span="2">
            <span class="font-mono-code">{{ activeRun.trace_id }}</span>
          </el-descriptions-item>
        </el-descriptions>

        <el-table :data="activeRun.rule_results" size="small" border style="margin-top: 14px">
          <el-table-column prop="rule_code" label="规则编码" min-width="120" />
          <el-table-column prop="rule_type" label="类型" width="120" />
          <el-table-column prop="field_name" label="字段" width="100" />
          <el-table-column label="通过率" width="90">
            <template #default="{ row }">{{ row.pass_rate }}</template>
          </el-table-column>
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag size="small" :type="row.passed ? 'success' : 'danger'">
                {{ row.passed ? '通过' : '不通过' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import type { EChartsOption } from 'echarts'
import EChartBox from '@/components/EChartBox.vue'
import { extractErrorMessage } from '@/api/client'
import {
  createQualityRuleApi,
  executeQualityProfileApi,
  listQualityRulesApi,
  listQualityRunsApi,
} from '@/api/dataPlatform'
import type {
  QualityRuleRecord,
  QualityRuleType,
  QualityRunLogRecord,
  QualitySeverity,
} from '@/types/dataPlatform'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canManage: boolean
  canExecute: boolean
}>()

const emit = defineEmits<{
  (e: 'summary-updated', payload: { rulesTotal: number; runsTotal: number; latestScore: string | null }): void
}>()

const RULE_TYPES: readonly QualityRuleType[] = [
  'COMPLETENESS',
  'UNIQUENESS',
  'RANGE',
  'REGEX',
  'DECIMAL_PRECISION',
]
const pageSize = 10

const assetFilter = ref('')
const loading = ref(false)
const submitting = ref(false)
const formError = ref('')
const rules = ref<QualityRuleRecord[]>([])
const runs = ref<QualityRunLogRecord[]>([])
const rulesPage = ref(1)
const runsPage = ref(1)

const pagedRules = computed(() => {
  const start = (rulesPage.value - 1) * pageSize
  return rules.value.slice(start, start + pageSize)
})

const pagedRuns = computed(() => {
  const start = (runsPage.value - 1) * pageSize
  return runs.value.slice(start, start + pageSize)
})

const latestRun = computed(() => runs.value[0] ?? null)

const trendChartOption = computed<EChartsOption | null>(() => {
  if (runs.value.length === 0) return null
  const ordered = [...runs.value].slice(0, 20).reverse()
  return {
    tooltip: { trigger: 'axis' },
    grid: { top: 18, right: 20, bottom: 28, left: 46 },
    xAxis: {
      type: 'category',
      data: ordered.map((r, idx) => `#${idx + 1} ${r.asset_qualified_name.split('.').pop() || ''}`),
      axisLabel: { fontSize: 10 },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      axisLabel: { formatter: '{value}%' },
    },
    series: [
      {
        name: '质量综合评分',
        type: 'line',
        smooth: true,
        data: ordered.map((r) => Number((Number(r.overall_score) * 100).toFixed(2))),
        areaStyle: { opacity: 0.16 },
      },
    ],
  }
})

async function refreshAll(): Promise<void> {
  loading.value = true
  try {
    const q = assetFilter.value.trim() || undefined
    const [rList, runList] = await Promise.all([listQualityRulesApi(q), listQualityRunsApi(q)])
    rules.value = rList
    runs.value = runList
    rulesPage.value = 1
    runsPage.value = 1
    emit('summary-updated', {
      rulesTotal: rList.length,
      runsTotal: runList.length,
      latestScore: runList[0]?.overall_score ?? null,
    })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载数据质量规则与探查记录失败'))
  } finally {
    loading.value = false
  }
}

// Create Quality Rule
const ruleDialogVisible = ref(false)
const ruleForm = reactive<{
  rule_code: string
  name: string
  asset_qualified_name: string
  field_name: string
  rule_type: QualityRuleType
  minVal: string
  maxVal: string
  regexPattern: string
  maxScale: number
  threshold: string
  severity: QualitySeverity
}>({
  rule_code: '',
  name: '',
  asset_qualified_name: '',
  field_name: '',
  rule_type: 'COMPLETENESS',
  minVal: '',
  maxVal: '',
  regexPattern: '',
  maxScale: 6,
  threshold: '1.000000',
  severity: 'ERROR',
})

function openRuleDialog(): void {
  if (props.isReadonly || !props.canManage) return
  formError.value = ''
  ruleForm.rule_code = ''
  ruleForm.name = ''
  ruleForm.asset_qualified_name = assetFilter.value.trim()
  ruleForm.field_name = ''
  ruleForm.rule_type = 'COMPLETENESS'
  ruleForm.minVal = ''
  ruleForm.maxVal = ''
  ruleForm.regexPattern = ''
  ruleForm.maxScale = 6
  ruleForm.threshold = '1.000000'
  ruleForm.severity = 'ERROR'
  ruleDialogVisible.value = true
}

async function submitRule(): Promise<void> {
  if (props.isReadonly || !props.canManage) return
  formError.value = ''
  const params: Record<string, unknown> = {}
  if (ruleForm.rule_type === 'RANGE') {
    if (ruleForm.minVal.trim()) params.min = Number(ruleForm.minVal)
    if (ruleForm.maxVal.trim()) params.max = Number(ruleForm.maxVal)
  } else if (ruleForm.rule_type === 'REGEX') {
    if (!ruleForm.regexPattern.trim()) {
      formError.value = 'REGEX 规则必须提供正则表达式'
      return
    }
    params.pattern = ruleForm.regexPattern.trim()
  } else if (ruleForm.rule_type === 'DECIMAL_PRECISION') {
    params.max_scale = ruleForm.maxScale
  }

  submitting.value = true
  try {
    await createQualityRuleApi({
      rule_code: ruleForm.rule_code.trim(),
      name: ruleForm.name.trim(),
      asset_qualified_name: ruleForm.asset_qualified_name.trim(),
      field_name: ruleForm.field_name.trim(),
      rule_type: ruleForm.rule_type,
      params,
      threshold: ruleForm.threshold.trim() || '1.000000',
      severity: ruleForm.severity,
    })
    ElMessage.success('数据质量规则创建成功')
    ruleDialogVisible.value = false
    await refreshAll()
  } catch (err) {
    formError.value = extractErrorMessage(err, '创建质量规则失败')
  } finally {
    submitting.value = false
  }
}

// Execute DuckDB Profile
const evalDialogVisible = ref(false)
const evalForm = reactive({
  asset_qualified_name: '',
  ruleCodesText: '',
  recordsJson: '[{"order_id":"ORD-000001","amount":"1250.500000"},{"order_id":"ORD-000002","amount":"980.250000"}]',
})

function openEvalDialog(): void {
  if (props.isReadonly || !props.canExecute) return
  formError.value = ''
  evalForm.asset_qualified_name = assetFilter.value.trim() || rules.value[0]?.asset_qualified_name || ''
  evalForm.ruleCodesText = ''
  evalDialogVisible.value = true
}

async function submitEval(): Promise<void> {
  if (props.isReadonly || !props.canExecute) return
  formError.value = ''
  let records: Record<string, unknown>[]
  try {
    const parsed = JSON.parse(evalForm.recordsJson)
    if (!Array.isArray(parsed)) {
      formError.value = '探查样本必须为 JSON 数组'
      return
    }
    records = parsed as Record<string, unknown>[]
  } catch {
    formError.value = '探查样本 JSON 解析失败'
    return
  }

  const ruleCodes = evalForm.ruleCodesText
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)

  submitting.value = true
  try {
    const run = await executeQualityProfileApi({
      asset_qualified_name: evalForm.asset_qualified_name.trim(),
      records,
      rule_codes: ruleCodes.length > 0 ? ruleCodes : null,
    })
    ElMessage.success(`DuckDB 探查完成：综合评分 ${(Number(run.overall_score) * 100).toFixed(2)}%`)
    evalDialogVisible.value = false
    await refreshAll()
  } catch (err) {
    formError.value = extractErrorMessage(err, '执行质量探查失败')
  } finally {
    submitting.value = false
  }
}

// Run Detail Drawer
const runDrawerVisible = ref(false)
const activeRun = ref<QualityRunLogRecord | null>(null)

function openRunDrawer(row: QualityRunLogRecord): void {
  activeRun.value = row
  runDrawerVisible.value = true
}

onMounted(() => {
  void refreshAll()
})

defineExpose({ refreshAll })
</script>

<style scoped>
.data-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.quality-overview-grid {
  display: grid;
  grid-template-columns: minmax(240px, 320px) 1fr;
  gap: 14px;
}

@media (max-width: 900px) {
  .quality-overview-grid {
    grid-template-columns: 1fr;
  }
}

.score-cards {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.score-card {
  padding: 12px 14px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.5);
  border: 1px solid var(--eaop-border-subtle);
}

.score-label {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.score-value {
  font-size: 22px;
  font-weight: 700;
  color: var(--eaop-text-primary);
  margin: 4px 0;
}

.score-meta {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.trend-card {
  padding: 12px 14px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.trend-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13px;
}

.section-heading {
  margin: 4px 0 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.pagination-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 6px;
}

.muted-text {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
</style>
