<template>
  <div class="scx-page">
    <div class="scx-page-header">
      <div>
        <h2 class="scx-page-title">供应链风险与 AI 智能研判</h2>
        <p class="scx-page-subtitle">出站 PII 强制脱敏、M3 Model Gateway 归因研判与无外网确定性规则引擎降级（DETERMINISTIC_FALLBACK）透明标注</p>
      </div>
      <el-button
        type="primary"
        :disabled="!auth.canWrite('scx:risk:analyze')"
        data-testid="trigger-risk-btn"
        @click="openCreateDialog"
      >
        触发风险研判
      </el-button>
    </div>

    <div class="scx-kpi-grid">
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">研判报告总数</div>
        <div class="scx-kpi-value">{{ assessments.length }}</div>
      </div>
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">高危 / 严重事件</div>
        <div class="scx-kpi-value">{{ highSeverityCount }}</div>
      </div>
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">确定性降级 (DETERMINISTIC_FALLBACK)</div>
        <div class="scx-kpi-value">{{ fallbackCount }}</div>
      </div>
    </div>

    <div class="scx-card">
      <div class="scx-toolbar">
        <el-select v-model="filters.target_type" placeholder="研判对象类型" clearable style="width: 170px" @change="loadAssessments">
          <el-option label="供应商 (SUPPLIER)" value="SUPPLIER" />
          <el-option label="采购订单 (PURCHASE_ORDER)" value="PURCHASE_ORDER" />
          <el-option label="仓库 SKU (WAREHOUSE_SKU)" value="WAREHOUSE_SKU" />
        </el-select>
        <el-select v-model="filters.severity" placeholder="严重级别" clearable style="width: 140px" @change="loadAssessments">
          <el-option label="LOW" value="LOW" />
          <el-option label="MEDIUM" value="MEDIUM" />
          <el-option label="HIGH" value="HIGH" />
          <el-option label="CRITICAL" value="CRITICAL" />
        </el-select>
        <el-button :loading="loading" @click="loadAssessments">刷新</el-button>
      </div>

      <el-alert v-if="loadError" type="error" :title="loadError" show-icon :closable="false" style="margin-bottom: 12px" />

      <div class="scx-table-scroll">
        <el-table v-if="assessments.length > 0 || loading" v-loading="loading" :data="assessments" stripe border>
          <el-table-column prop="target_type" label="对象类型" width="145" />
          <el-table-column prop="target_id" label="对象标识" min-width="150">
            <template #default="{ row }"><span class="scx-mono">{{ row.target_id }}</span></template>
          </el-table-column>
          <el-table-column prop="event_category" label="事件分类" width="160" />
          <el-table-column prop="severity" label="严重度" width="105">
            <template #default="{ row }">
              <el-tag :type="severityTagType(row.severity)" size="small">{{ row.severity }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="risk_score" label="风险分" width="90" align="right">
            <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.risk_score, 2, 2) }}</span></template>
          </el-table-column>
          <el-table-column prop="source_mode" label="研判引擎来源" width="210">
            <template #default="{ row }">
              <el-tag
                :type="row.source_mode === 'DETERMINISTIC_FALLBACK' ? 'warning' : 'success'"
                size="small"
                effect="dark"
                :data-testid="`source-mode-${row.source_mode}`"
              >
                {{ row.source_mode === 'DETERMINISTIC_FALLBACK' ? 'DETERMINISTIC_FALLBACK (降级)' : 'MODEL_GATEWAY (M3 AI)' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="研判时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openReportDrawer(row)">研判报告</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="暂无风险研判记录" />
      </div>
    </div>

    <!-- Risk Report Detail Drawer (Race-Condition Guarded) -->
    <el-drawer v-model="drawer.visible.value" title="供应链风险归因与脱敏研判报告" size="min(620px, 95vw)" @close="drawer.close()">
      <template v-if="drawer.data.value">
        <el-alert
          v-if="drawer.data.value.source_mode === 'DETERMINISTIC_FALLBACK'"
          type="warning"
          show-icon
          :closable="false"
          data-testid="fallback-banner"
          style="margin-bottom: 14px"
          :title="`降级来源标注：本报告由离线确定性规则引擎生成（source_mode = DETERMINISTIC_FALLBACK，model = ${drawer.data.value.model_used}），零外网依赖。`"
        />
        <el-alert
          v-else
          type="success"
          show-icon
          :closable="false"
          style="margin-bottom: 14px"
          :title="`AI 网关研判：本报告由 M3 Model Gateway 生成（model = ${drawer.data.value.model_used}），出站前已强制完成 PII 脱敏。`"
        />

        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="研判对象">
            {{ drawer.data.value.target_type }} / <span class="scx-mono">{{ drawer.data.value.target_id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="风险分 / 严重级别">
            <span class="scx-mono">{{ drawer.data.value.risk_score }}</span>
            <el-tag :type="severityTagType(drawer.data.value.severity)" size="small" style="margin-left: 8px">
              {{ drawer.data.value.severity }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="来源模式 / 模型">
            <span class="scx-mono">{{ drawer.data.value.source_mode }} / {{ drawer.data.value.model_used }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="归因摘要">
            {{ drawer.data.value.attribution_summary }}
          </el-descriptions-item>
        </el-descriptions>

        <h4 style="margin: 16px 0 8px">处置建议</h4>
        <ul class="scx-rec-list">
          <li v-for="(rec, idx) in drawer.data.value.recommendations" :key="idx">{{ rec }}</li>
        </ul>

        <h4 style="margin: 16px 0 8px">出站脱敏摘要（PII Redacted Prompt Summary）</h4>
        <pre class="scx-pre" data-testid="redacted-summary-box">{{ drawer.data.value.redacted_prompt_summary }}</pre>
      </template>
    </el-drawer>

    <!-- Trigger Risk Assessment Dialog -->
    <el-dialog v-model="createVisible" title="触发供应链风险与 AI 智能研判" width="min(520px, 94vw)">
      <el-form :model="form" label-position="top">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="研判对象类型" required>
              <el-select v-model="form.target_type" style="width: 100%">
                <el-option label="供应商 (SUPPLIER)" value="SUPPLIER" />
                <el-option label="采购订单 (PURCHASE_ORDER)" value="PURCHASE_ORDER" />
                <el-option label="仓库 SKU (WAREHOUSE_SKU)" value="WAREHOUSE_SKU" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="风险事件分类" required>
              <el-select v-model="form.event_category" style="width: 100%">
                <el-option label="交付延迟 (DELIVERY_DELAY)" value="DELIVERY_DELAY" />
                <el-option label="供应中断 (SUPPLY_DISRUPTION)" value="SUPPLY_DISRUPTION" />
                <el-option label="质量缺陷 (QUALITY_DEFECT)" value="QUALITY_DEFECT" />
                <el-option label="价格波动 (PRICE_VOLATILITY)" value="PRICE_VOLATILITY" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="对象标识 (Target ID / SKU / UUID)" required>
          <el-input v-model="form.target_id" placeholder="输入供应商 UUID、PO UUID 或 WH-SH-01:SKU-001" data-testid="risk-target-input" />
        </el-form-item>

        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="延迟天数">
              <el-input-number v-model="form.delay_days" :min="0" :max="3650" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="不良率 (%)">
              <el-input-number v-model="form.defect_rate_pct" :min="0" :max="100" :precision="2" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="上下文说明（后端出站前自动脱敏手机号/邮箱/银行卡/密钥）">
          <el-input v-model="form.context_notes" type="textarea" :rows="3" placeholder="请输入异常事件上下文" />
        </el-form-item>

        <el-checkbox v-model="form.use_model_gateway">
          优先调用 M3 Model Gateway（不可用时自动无缝降级至 DETERMINISTIC_FALLBACK）
        </el-checkbox>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="risk-submit-btn" @click="submitAssessment">
          执行研判
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import { createRiskAssessmentApi, listRiskAssessmentsApi } from '@/api/scx'
import { extractErrorMessage } from '@/api/client'
import type { RiskAssessmentItem, RiskEventCategory, RiskTargetType } from '@/types/scx'
import { formatDateTime, formatDecimal } from '@/utils/format'

const auth = useAuthStore()
const drawer = useDrawerGuard<RiskAssessmentItem>()

const assessments = ref<RiskAssessmentItem[]>([])
const loading = ref(false)
const submitting = ref(false)
const loadError = ref('')

const filters = reactive({ target_type: '', severity: '' })

const highSeverityCount = computed(() =>
  assessments.value.filter((a) => a.severity === 'HIGH' || a.severity === 'CRITICAL').length
)
const fallbackCount = computed(() =>
  assessments.value.filter((a) => a.source_mode === 'DETERMINISTIC_FALLBACK').length
)

function severityTagType(severity: string): 'success' | 'warning' | 'danger' | 'info' {
  if (severity === 'LOW') return 'success'
  if (severity === 'MEDIUM') return 'warning'
  if (severity === 'HIGH' || severity === 'CRITICAL') return 'danger'
  return 'info'
}

async function loadAssessments(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    assessments.value = await listRiskAssessmentsApi({
      target_type: filters.target_type || undefined,
      severity: filters.severity || undefined,
    })
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载风险研判列表失败')
  } finally {
    loading.value = false
  }
}

function openReportDrawer(row: RiskAssessmentItem): void {
  void drawer.openWith(async () => row)
}

const createVisible = ref(false)
const form = reactive({
  target_type: 'SUPPLIER' as RiskTargetType,
  target_id: '',
  event_category: 'DELIVERY_DELAY' as RiskEventCategory,
  delay_days: 7,
  defect_rate_pct: 2.5,
  context_notes: '',
  use_model_gateway: true,
})

function openCreateDialog(): void {
  form.target_type = 'SUPPLIER'
  form.target_id = ''
  form.event_category = 'DELIVERY_DELAY'
  form.delay_days = 7
  form.defect_rate_pct = 2.5
  form.context_notes = ''
  form.use_model_gateway = true
  createVisible.value = true
}

async function submitAssessment(): Promise<void> {
  if (!form.target_id.trim()) {
    ElMessage.warning('请输入研判对象标识')
    return
  }
  submitting.value = true
  try {
    const created = await createRiskAssessmentApi({
      target_type: form.target_type,
      target_id: form.target_id.trim(),
      event_category: form.event_category,
      delay_days: form.delay_days,
      defect_rate_pct: form.defect_rate_pct,
      context_notes: form.context_notes.trim(),
      use_model_gateway: form.use_model_gateway,
    })
    ElMessage.success(`研判完成：${created.severity} (${created.risk_score}) · 来源 ${created.source_mode}`)
    createVisible.value = false
    await loadAssessments()
    openReportDrawer(created)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '触发风险研判失败'))
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  void loadAssessments()
})
</script>

<style scoped>
.scx-rec-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.7;
  color: #334155;
}

.scx-pre {
  background: #0f172a;
  color: #e2e8f0;
  padding: 12px;
  border-radius: 8px;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 240px;
  overflow-y: auto;
}
</style>
