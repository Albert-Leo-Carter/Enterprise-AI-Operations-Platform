<template>
  <div class="finx-page">
    <div class="finx-page-header">
      <div>
        <h1 class="finx-page-title">AI 智能风控研判与合规报告</h1>
        <p class="finx-page-subtitle">
          短事务采集上下文并强制出站 PII/敏感凭证脱敏后外呼 M3 Model Gateway；上游不可达或未配置时自动降级至确定性规则引擎（DETERMINISTIC_FALLBACK）。
        </p>
      </div>
      <el-button
        type="primary"
        :disabled="!canAnalyze"
        data-testid="trigger-ai-assessment-btn"
        @click="openCreateDialog"
      >
        发起 AI 风控研判
      </el-button>
    </div>

    <div class="finx-card">
      <div class="finx-toolbar">
        <el-select v-model="filters.target_type" placeholder="全部目标类型" clearable style="width: 165px">
          <el-option label="CREDIT_LIMIT (授信额度)" value="CREDIT_LIMIT" />
          <el-option label="TRANSACTION (交易评估)" value="TRANSACTION" />
          <el-option label="CASE (风险案件)" value="CASE" />
          <el-option label="CUSTOMER (客户画像)" value="CUSTOMER" />
        </el-select>
        <el-select v-model="filters.compliance_status" placeholder="全部合规结论" clearable style="width: 175px">
          <el-option label="COMPLIANT (合规)" value="COMPLIANT" />
          <el-option label="REVIEW_REQUIRED (待复核)" value="REVIEW_REQUIRED" />
          <el-option label="NON_COMPLIANT (不合规)" value="NON_COMPLIANT" />
        </el-select>
        <el-button type="primary" plain :loading="loading" @click="loadAssessments">查询报告</el-button>
      </div>

      <el-alert v-if="loadError" type="error" :title="loadError" show-icon :closable="false" style="margin-bottom: 12px" />

      <div class="finx-table-scroll">
        <el-table :data="assessments" v-loading="loading" border stripe>
          <template #empty>
            <el-empty description="暂无 AI 风控研判与合规报告（当前租户无真实数据）" />
          </template>
          <el-table-column prop="target_type" label="研判目标" width="130" />
          <el-table-column prop="target_id" label="目标标识" min-width="150" show-overflow-tooltip />
          <el-table-column prop="assessment_type" label="研判类型" width="145" />
          <el-table-column label="评分 / 级别" width="135">
            <template #default="{ row }">
              <el-tag :type="severityTagType(row.severity)" size="small">{{ row.severity }}</el-tag>
              <span class="finx-mono" style="margin-left: 6px; font-size: 12px">{{ row.risk_score }}</span>
            </template>
          </el-table-column>
          <el-table-column label="合规结论" width="145">
            <template #default="{ row }">
              <el-tag :type="complianceTagType(row.compliance_status)" size="small">{{ row.compliance_status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="研判引擎来源" min-width="195">
            <template #default="{ row }">
              <el-tag
                :type="row.source_mode === 'DETERMINISTIC_FALLBACK' ? 'warning' : 'success'"
                effect="dark"
                size="small"
                :data-testid="`source-mode-${row.source_mode}`"
              >
                {{ row.source_mode === 'DETERMINISTIC_FALLBACK' ? 'DETERMINISTIC_FALLBACK (规则降级)' : row.source_mode }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="研判时间" width="165">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button size="small" link type="primary" data-testid="view-ai-report-btn" @click="openReportDrawer(row)">
                合规报告
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- Trigger AI Assessment Dialog -->
    <el-dialog v-model="createVisible" title="发起 AI 智能风控研判与合规报告" width="540px" destroy-on-close>
      <el-alert
        type="info"
        show-icon
        :closable="false"
        title="所有提交给模型网关的备注和上下文均会经过 eaop_platform_core.redaction 强制脱敏（手机号/邮箱/银行卡/JWT/密钥）。"
        style="margin-bottom: 14px"
      />
      <el-form :model="createForm" label-position="top">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="目标类型 *" required>
              <el-select v-model="createForm.target_type" style="width: 100%" data-testid="ai-target-type">
                <el-option label="CUSTOMER (客户主体)" value="CUSTOMER" />
                <el-option label="CREDIT_LIMIT (授信额度 ID)" value="CREDIT_LIMIT" />
                <el-option label="TRANSACTION (交易评估 ID)" value="TRANSACTION" />
                <el-option label="CASE (风险案件 ID)" value="CASE" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="目标编码 / UUID *" required>
              <el-input v-model="createForm.target_id" placeholder="例如：CUST-CN-001 或案件 UUID" data-testid="ai-target-id" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="研判类型">
              <el-select v-model="createForm.assessment_type" style="width: 100%">
                <el-option label="ANTI_FRAUD (反欺诈研判)" value="ANTI_FRAUD" />
                <el-option label="CREDIT_REVIEW (授信风险审查)" value="CREDIT_REVIEW" />
                <el-option label="AML_COMPLIANCE (反洗钱合规)" value="AML_COMPLIANCE" />
                <el-option label="EXPOSURE_AUDIT (敞口审计)" value="EXPOSURE_AUDIT" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="优先调用 M3 Model Gateway">
              <el-switch v-model="createForm.use_model_gateway" active-text="开启（不可达自动降级）" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="补充风控上下文说明（出站自动脱敏）">
          <el-input
            v-model="createForm.context_notes"
            type="textarea"
            :rows="3"
            placeholder="例如：核查近期跨境大额放款与黑名单关联风险"
            data-testid="ai-context-notes"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="submit-ai-assessment-btn" @click="submitAssessment">
          执行风控研判
        </el-button>
      </template>
    </el-dialog>

    <!-- AI Compliance Report Detail Drawer -->
    <el-drawer
      v-model="reportDrawer.visible.value"
      title="AI 风控研判与合规报告详情"
      size="min(680px, 94vw)"
      @close="reportDrawer.close"
    >
      <template v-if="reportDrawer.data.value">
        <el-alert
          v-if="reportDrawer.data.value.source_mode === 'DETERMINISTIC_FALLBACK'"
          type="warning"
          show-icon
          :closable="false"
          title="降级来源标注（DETERMINISTIC_FALLBACK）：当前报告由 FinanceX 离线确定性金融风控规则引擎生成，未依赖外部模型网络。"
          data-testid="fallback-source-banner"
          style="margin-bottom: 14px"
        />

        <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="目标">{{ reportDrawer.data.value.target_type }} / {{ reportDrawer.data.value.target_id }}</el-descriptions-item>
          <el-descriptions-item label="研判类型">{{ reportDrawer.data.value.assessment_type }}</el-descriptions-item>
          <el-descriptions-item label="风险分 / 级别">
            {{ reportDrawer.data.value.risk_score }} / {{ reportDrawer.data.value.severity }}
          </el-descriptions-item>
          <el-descriptions-item label="合规状态">{{ reportDrawer.data.value.compliance_status }}</el-descriptions-item>
          <el-descriptions-item label="来源模式">{{ reportDrawer.data.value.source_mode }}</el-descriptions-item>
          <el-descriptions-item label="模型标识">{{ reportDrawer.data.value.model_used }}</el-descriptions-item>
        </el-descriptions>

        <h4 style="margin: 12px 0 6px; font-size: 14px">研判结论摘要</h4>
        <div class="finx-sha-box" style="font-family: inherit; white-space: pre-wrap">
          {{ reportDrawer.data.value.assessment_summary }}
        </div>

        <h4 style="margin: 14px 0 6px; font-size: 14px">出站脱敏摘要（PII Redacted Prompt Summary）</h4>
        <div class="finx-sha-box" data-testid="redacted-prompt-summary">
          {{ reportDrawer.data.value.redacted_prompt_summary || '—' }}
        </div>

        <h4 style="margin: 14px 0 6px; font-size: 14px">合规检查项与发现</h4>
        <div v-if="reportDrawer.data.value.compliance_report?.controls_checked?.length" style="margin-bottom: 8px">
          <el-tag
            v-for="ctrl in reportDrawer.data.value.compliance_report.controls_checked"
            :key="ctrl"
            size="small"
            type="info"
            style="margin-right: 6px; margin-bottom: 4px"
          >
            {{ ctrl }}
          </el-tag>
        </div>
        <ul v-if="reportDrawer.data.value.compliance_report?.findings?.length" style="margin: 6px 0; padding-left: 20px">
          <li v-for="(item, idx) in reportDrawer.data.value.compliance_report.findings" :key="idx" style="margin-bottom: 4px">
            {{ item }}
          </li>
        </ul>

        <h4 style="margin: 14px 0 6px; font-size: 14px">处置与风控建议</h4>
        <ul v-if="reportDrawer.data.value.recommendations?.length" style="margin: 6px 0; padding-left: 20px">
          <li v-for="(rec, idx) in reportDrawer.data.value.recommendations" :key="idx" style="margin-bottom: 4px">
            {{ rec }}
          </li>
        </ul>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { createAIAssessmentApi, listAIAssessmentsApi } from '@/api/finx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import type {
  AIAssessmentRecord,
  AIAssessmentTargetType,
  AIAssessmentType,
} from '@/types/finx'
import { formatDateTime } from '@/utils/format'

const auth = useAuthStore()
const canAnalyze = computed(() => auth.canWrite('finx:ai:analyze'))

const loading = ref(false)
const submitting = ref(false)
const loadError = ref('')
const assessments = ref<AIAssessmentRecord[]>([])

const filters = reactive({
  target_type: '',
  compliance_status: '',
})

const createVisible = ref(false)
const createForm = reactive({
  target_type: 'CUSTOMER' as AIAssessmentTargetType,
  target_id: '',
  assessment_type: 'ANTI_FRAUD' as AIAssessmentType,
  context_notes: '',
  use_model_gateway: true,
})

const reportDrawer = useDrawerGuard<AIAssessmentRecord>()

function severityTagType(sev: string): 'danger' | 'warning' | 'success' | 'info' {
  if (sev === 'CRITICAL' || sev === 'HIGH') return 'danger'
  if (sev === 'MEDIUM') return 'warning'
  return 'success'
}

function complianceTagType(status: string): 'success' | 'warning' | 'danger' {
  if (status === 'COMPLIANT') return 'success'
  if (status === 'REVIEW_REQUIRED') return 'warning'
  return 'danger'
}

async function loadAssessments(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    assessments.value = await listAIAssessmentsApi({
      target_type: filters.target_type || undefined,
      compliance_status: filters.compliance_status || undefined,
      limit: 100,
    })
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载 AI 研判报告失败')
  } finally {
    loading.value = false
  }
}

function openCreateDialog(): void {
  createForm.target_type = 'CUSTOMER'
  createForm.target_id = ''
  createForm.assessment_type = 'ANTI_FRAUD'
  createForm.context_notes = ''
  createForm.use_model_gateway = true
  createVisible.value = true
}

async function submitAssessment(): Promise<void> {
  if (!createForm.target_id.trim()) {
    ElMessage.warning('请填写研判目标编码或 UUID')
    return
  }
  submitting.value = true
  try {
    const created = await createAIAssessmentApi({
      target_type: createForm.target_type,
      target_id: createForm.target_id.trim(),
      assessment_type: createForm.assessment_type,
      context_notes: createForm.context_notes.trim(),
      use_model_gateway: createForm.use_model_gateway,
    })
    ElMessage.success(`AI 研判完成（来源：${created.source_mode}）`)
    createVisible.value = false
    await loadAssessments()
    openReportDrawer(created)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '触发 AI 风控研判失败'))
  } finally {
    submitting.value = false
  }
}

function openReportDrawer(row: AIAssessmentRecord): void {
  void reportDrawer.openWith(async () => row)
}

onMounted(() => {
  void loadAssessments()
})
</script>
