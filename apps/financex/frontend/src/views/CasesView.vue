<template>
  <div class="finx-page">
    <div class="finx-page-header">
      <div>
        <h1 class="finx-page-title">风险案件处置与集团审批</h1>
        <p class="finx-page-subtitle">
          强制核销/拦截回执核验门禁（无回执禁止结案，409 FINX_RECEIPT_REQUIRED）；高风险放行强制集团审批 SHA-256 快照一致性与 SoD 异人复核。
        </p>
      </div>
    </div>

    <div class="finx-card">
      <el-tabs v-model="activeTab">
        <!-- Tab 1: Risk Cases -->
        <el-tab-pane label="风险案件处置" name="cases">
          <div class="finx-toolbar">
            <el-select v-model="caseFilters.status" placeholder="全部案件状态" clearable style="width: 170px">
              <el-option label="OPEN" value="OPEN" />
              <el-option label="INVESTIGATING" value="INVESTIGATING" />
              <el-option label="PENDING_APPROVAL" value="PENDING_APPROVAL" />
              <el-option label="APPROVED_RELEASE" value="APPROVED_RELEASE" />
              <el-option label="BLOCKED_CONFIRMED" value="BLOCKED_CONFIRMED" />
              <el-option label="CLOSED" value="CLOSED" />
            </el-select>
            <el-select v-model="caseFilters.severity" placeholder="全部风险级别" clearable style="width: 150px">
              <el-option label="CRITICAL" value="CRITICAL" />
              <el-option label="HIGH" value="HIGH" />
              <el-option label="MEDIUM" value="MEDIUM" />
              <el-option label="LOW" value="LOW" />
            </el-select>
            <el-button type="primary" plain :loading="loadingCases" @click="loadCases">查询案件</el-button>
          </div>

          <el-alert v-if="casesError" type="error" :title="casesError" show-icon :closable="false" style="margin-bottom: 12px" />

          <div class="finx-table-scroll">
            <el-table :data="cases" v-loading="loadingCases" border stripe>
              <template #empty>
                <el-empty description="暂无风险案件记录（命中 BLOCK/MANUAL_REVIEW 规则后自动建案）" />
              </template>
              <el-table-column prop="case_number" label="案件编号" min-width="150" />
              <el-table-column prop="customer_code" label="客户编码" width="120" />
              <el-table-column label="涉案金额" width="140" align="right">
                <template #default="{ row }">
                  <span class="finx-mono">{{ formatCurrencyAmount(row.currency, row.amount) }}</span>
                </template>
              </el-table-column>
              <el-table-column label="评分/级别" width="135">
                <template #default="{ row }">
                  <el-tag :type="severityTagType(row.severity)" size="small">{{ row.severity }}</el-tag>
                  <span class="finx-mono" style="margin-left: 6px; font-size: 12px">{{ row.risk_score }}</span>
                </template>
              </el-table-column>
              <el-table-column label="回执核验" width="115">
                <template #default="{ row }">
                  <el-tag :type="row.receipt_verified ? 'success' : 'danger'" size="small">
                    {{ row.receipt_verified ? '已核验' : '未挂载回执' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="案件状态" width="150">
                <template #default="{ row }">
                  <el-tag :type="caseStatusTagType(row.status)" size="small">{{ row.status }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" min-width="330" fixed="right">
                <template #default="{ row }">
                  <el-space wrap :size="6">
                    <el-button size="small" link type="primary" data-testid="case-detail-btn" @click="openCaseDetail(row)">
                      详情
                    </el-button>
                    <el-button
                      v-if="row.status !== 'CLOSED'"
                      size="small"
                      plain
                      :disabled="!canManageCase"
                      data-testid="attach-receipt-btn"
                      @click="openReceiptDialog(row)"
                    >
                      挂载回执
                    </el-button>
                    <el-button
                      v-if="row.status !== 'CLOSED' && row.status !== 'PENDING_APPROVAL'"
                      size="small"
                      type="warning"
                      plain
                      :disabled="!canManageCase"
                      data-testid="request-release-btn"
                      @click="handleRequestRelease(row)"
                    >
                      申请高风险放行
                    </el-button>
                    <el-button
                      v-if="row.status === 'PENDING_APPROVAL'"
                      size="small"
                      type="success"
                      :disabled="!canApproveCase"
                      data-testid="case-approval-btn"
                      @click="openApprovalDialog(row)"
                    >
                      集团审批放行
                    </el-button>
                    <el-button
                      v-if="row.status !== 'CLOSED'"
                      size="small"
                      type="primary"
                      plain
                      :disabled="!canManageCase"
                      data-testid="close-case-btn"
                      @click="openCloseDialog(row)"
                    >
                      结案
                    </el-button>
                  </el-space>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <!-- Tab 2: Risk Alerts -->
        <el-tab-pane label="实时风险预警" name="alerts">
          <div class="finx-toolbar">
            <el-select v-model="alertStatusFilter" placeholder="全部预警状态" clearable style="width: 160px">
              <el-option label="OPEN" value="OPEN" />
              <el-option label="ACKNOWLEDGED" value="ACKNOWLEDGED" />
              <el-option label="RESOLVED" value="RESOLVED" />
            </el-select>
            <el-button plain :loading="loadingAlerts" @click="loadAlerts">刷新预警</el-button>
          </div>

          <div class="finx-table-scroll">
            <el-table :data="alerts" v-loading="loadingAlerts" border stripe>
              <template #empty>
                <el-empty description="暂无风险预警记录" />
              </template>
              <el-table-column prop="alert_number" label="预警编号" min-width="145" />
              <el-table-column prop="customer_code" label="客户" width="115" />
              <el-table-column label="金额" width="135" align="right">
                <template #default="{ row }">
                  <span class="finx-mono">{{ formatCurrencyAmount(row.currency, row.amount) }}</span>
                </template>
              </el-table-column>
              <el-table-column label="级别" width="100">
                <template #default="{ row }">
                  <el-tag :type="severityTagType(row.severity)" size="small">{{ row.severity }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="message" label="预警内容" min-width="240" show-overflow-tooltip />
              <el-table-column label="状态" width="125">
                <template #default="{ row }">
                  <el-tag :type="row.status === 'RESOLVED' ? 'success' : row.status === 'OPEN' ? 'danger' : 'warning'" size="small">
                    {{ row.status }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="110" fixed="right">
                <template #default="{ row }">
                  <el-button
                    v-if="row.status === 'OPEN'"
                    size="small"
                    type="primary"
                    plain
                    :disabled="!canManageAlert"
                    @click="handleAckAlert(row)"
                  >
                    确认知悉
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- Attach Receipt Dialog -->
    <el-dialog v-model="receiptVisible" title="挂载核销 / 拦截 / 放行回执（强制核验）" width="540px" destroy-on-close>
      <template v-if="activeCase">
        <el-alert
          type="info"
          show-icon
          :closable="false"
          :title="`回执币种须为 ${activeCase.currency}，金额须与涉案金额 ${formatDecimal(activeCase.amount, 4, 2)} 匹配（容差 0.01），且提供 64 位 SHA-256 摘要。`"
          style="margin-bottom: 12px"
        />
        <el-form :model="receiptForm" label-position="top">
          <el-row :gutter="12">
            <el-col :span="12">
              <el-form-item label="回执类型">
                <el-select v-model="receiptForm.receipt_type" style="width: 100%">
                  <el-option label="INTERCEPT_RECEIPT (拦截回执)" value="INTERCEPT_RECEIPT" />
                  <el-option label="WRITE_OFF_RECEIPT (核销回执)" value="WRITE_OFF_RECEIPT" />
                  <el-option label="RELEASE_APPROVAL_RECEIPT (放行回执)" value="RELEASE_APPROVAL_RECEIPT" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="回执凭证号 *" required>
                <el-input v-model="receiptForm.receipt_reference" placeholder="RCPT-2026-0001" data-testid="receipt-ref-input" />
              </el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item label="回执币种 *" required>
                <el-input v-model="receiptForm.receipt_currency" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="回执金额 *" required>
                <el-input v-model="receiptForm.receipt_amount" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="签发系统 *" required>
                <el-input v-model="receiptForm.issuer_system" placeholder="CORE_PAYMENT_GW" />
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item label="回执 SHA-256 摘要（64位十六进制）*" required>
            <el-input v-model="receiptForm.receipt_sha256" placeholder="64位十六进制 SHA-256 摘要" data-testid="receipt-sha-input" />
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="receiptForm.notes" placeholder="核销或拦截回执补充说明" />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button @click="receiptVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="submit-receipt-btn" @click="submitReceipt">
          提交并核验回执
        </el-button>
      </template>
    </el-dialog>

    <!-- High-Risk Release Group Approval Dialog (SHA-256 + SoD frontend interception) -->
    <el-dialog v-model="approvalVisible" title="高风险放行集团审批（SHA-256 快照与 SoD 复核）" width="560px" destroy-on-close>
      <template v-if="activeCase">
        <el-alert
          v-if="caseSodBlocked"
          type="error"
          show-icon
          :closable="false"
          title="职责分离（SoD）前端拦截：当前登录人与高风险放行申请人一致，严禁自审！请使用其他审批人账号复核（后端同样返回 403 FINX_SOD_VIOLATION）。"
          data-testid="case-sod-alert"
          style="margin-bottom: 14px"
        />

        <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="案件编号">{{ activeCase.case_number }}</el-descriptions-item>
          <el-descriptions-item label="涉案金额">
            {{ formatCurrencyAmount(activeCase.currency, activeCase.amount) }}
          </el-descriptions-item>
          <el-descriptions-item label="放行申请人 ID" :span="2">
            <span class="finx-mono">{{ activeCase.submitted_by || '—' }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="业务快照 SHA-256" :span="2">
            <div class="finx-sha-box">{{ activeCase.approval_snapshot_sha256 || '未生成' }}</div>
          </el-descriptions-item>
        </el-descriptions>

        <el-form :model="approvalForm" label-position="top">
          <el-form-item label="集团审批决策">
            <el-radio-group v-model="approvalForm.decision">
              <el-radio value="APPROVE">批准高风险放行 (APPROVE)</el-radio>
              <el-radio value="REJECT">驳回并确认拦截 (REJECT)</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="确认业务快照 SHA-256 (64位十六进制) *" required>
            <el-input v-model="approvalForm.expected_snapshot_sha256" data-testid="case-approval-sha-input" />
          </el-form-item>
          <el-form-item label="审批意见">
            <el-input v-model="approvalForm.comment" type="textarea" :rows="2" placeholder="请填写合规审批意见" />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button @click="approvalVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          :disabled="caseSodBlocked || !canApproveCase"
          data-testid="submit-case-approval-btn"
          @click="submitCaseApproval"
        >
          提交审批决策
        </el-button>
      </template>
    </el-dialog>

    <!-- Close Case Dialog (Mandatory Receipt Check Guard) -->
    <el-dialog v-model="closeVisible" title="风险案件结案确认" width="500px" destroy-on-close>
      <template v-if="activeCase">
        <el-alert
          v-if="!activeCase.receipt_verified"
          type="error"
          show-icon
          :closable="false"
          title="强制回执门禁拦截（FINX_RECEIPT_REQUIRED）：该案件尚未挂载并核验有效拦截/核销/放行回执，严禁直接结案！请先点击“挂载回执”。"
          data-testid="close-receipt-required-alert"
          style="margin-bottom: 14px"
        />
        <el-alert
          v-else
          type="success"
          show-icon
          :closable="false"
          :title="`已核验回执：${activeCase.receipt_type} / ${activeCase.receipt_reference}`"
          style="margin-bottom: 14px"
        />

        <el-form :model="closeForm" label-position="top">
          <el-form-item label="最终处置结论">
            <el-select v-model="closeForm.disposition_action" style="width: 100%">
              <el-option label="BLOCK_CONFIRMED (确认拦截)" value="BLOCK_CONFIRMED" />
              <el-option label="WRITE_OFF (风险核销)" value="WRITE_OFF" />
              <el-option label="OVERRIDE_RELEASE (审批通过后放行)" value="OVERRIDE_RELEASE" />
            </el-select>
          </el-form-item>
          <el-form-item label="结案处置说明 *" required>
            <el-input v-model="closeForm.resolution_notes" type="textarea" :rows="3" placeholder="请说明最终处置依据与复核结论" />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button @click="closeVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          :disabled="!activeCase?.receipt_verified"
          data-testid="submit-close-case-btn"
          @click="submitCloseCase"
        >
          确认结案
        </el-button>
      </template>
    </el-dialog>

    <!-- Case Detail Drawer (Race-Condition Guarded) -->
    <el-drawer
      v-model="detailDrawer.visible.value"
      title="风险案件详情与审批快照"
      size="min(640px, 94vw)"
      @close="detailDrawer.close"
    >
      <el-alert
        v-if="detailDrawer.errorMessage.value"
        type="error"
        :title="detailDrawer.errorMessage.value"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <div v-loading="detailDrawer.loading.value">
        <template v-if="detailDrawer.data.value">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="案件编号">{{ detailDrawer.data.value.case_number }}</el-descriptions-item>
            <el-descriptions-item label="状态">{{ detailDrawer.data.value.status }}</el-descriptions-item>
            <el-descriptions-item label="客户编码">{{ detailDrawer.data.value.customer_code }}</el-descriptions-item>
            <el-descriptions-item label="涉案金额">
              <span class="finx-mono">{{ formatCurrencyAmount(detailDrawer.data.value.currency, detailDrawer.data.value.amount) }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="风险分 / 级别">
              {{ detailDrawer.data.value.risk_score }} / {{ detailDrawer.data.value.severity }}
            </el-descriptions-item>
            <el-descriptions-item label="回执核验">
              {{ detailDrawer.data.value.receipt_verified ? `已核验 (${detailDrawer.data.value.receipt_reference})` : '未核验' }}
            </el-descriptions-item>
            <el-descriptions-item label="集团审批快照 SHA-256" :span="2">
              <div class="finx-sha-box">{{ detailDrawer.data.value.approval_snapshot_sha256 || '未触发高风险审批' }}</div>
            </el-descriptions-item>
            <el-descriptions-item label="提交人 / 审批人" :span="2">
              <span class="finx-mono">
                {{ detailDrawer.data.value.submitted_by || '—' }} / {{ detailDrawer.data.value.approved_by || '—' }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="处置说明" :span="2">
              {{ detailDrawer.data.value.resolution_notes || '—' }}
            </el-descriptions-item>
          </el-descriptions>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  acknowledgeRiskAlertApi,
  attachCaseReceiptApi,
  closeCaseApi,
  decideCaseApprovalApi,
  getRiskCaseApi,
  listRiskAlertsApi,
  listRiskCasesApi,
  requestCaseReleaseApi,
} from '@/api/finx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import type {
  ApprovalDecision,
  CaseDispositionAction,
  ReceiptType,
  RiskAlertRecord,
  RiskCaseRecord,
} from '@/types/finx'
import {
  formatCurrencyAmount,
  formatDecimal,
  isSelfApprovalBlocked,
  isValidDecimalInput,
  isValidSha256Hex,
} from '@/utils/format'

const auth = useAuthStore()
const canManageCase = computed(() => auth.canWrite('finx:case:manage'))
const canApproveCase = computed(() => auth.canWrite('finx:case:approve'))
const canManageAlert = computed(() => auth.canWrite('finx:alert:manage'))

const activeTab = ref<'cases' | 'alerts'>('cases')

const loadingCases = ref(false)
const casesError = ref('')
const cases = ref<RiskCaseRecord[]>([])
const caseFilters = reactive({
  status: '',
  severity: '',
})

const loadingAlerts = ref(false)
const alertStatusFilter = ref('')
const alerts = ref<RiskAlertRecord[]>([])

const activeCase = ref<RiskCaseRecord | null>(null)
const submitting = ref(false)

const receiptVisible = ref(false)
const receiptForm = reactive({
  receipt_type: 'INTERCEPT_RECEIPT' as ReceiptType,
  receipt_reference: '',
  receipt_currency: 'CNY',
  receipt_amount: '',
  issuer_system: 'CORE_PAYMENT_GW',
  receipt_sha256: '',
  notes: '',
})

const approvalVisible = ref(false)
const approvalForm = reactive({
  decision: 'APPROVE' as ApprovalDecision,
  expected_snapshot_sha256: '',
  comment: '',
})

const closeVisible = ref(false)
const closeForm = reactive({
  disposition_action: 'BLOCK_CONFIRMED' as CaseDispositionAction,
  resolution_notes: '',
})

const detailDrawer = useDrawerGuard<RiskCaseRecord>()

const caseSodBlocked = computed(() =>
  isSelfApprovalBlocked(auth.profile?.user_id, activeCase.value?.submitted_by)
)

function severityTagType(sev: string): 'danger' | 'warning' | 'success' | 'info' {
  if (sev === 'CRITICAL' || sev === 'HIGH') return 'danger'
  if (sev === 'MEDIUM') return 'warning'
  return 'info'
}

function caseStatusTagType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'CLOSED' || status === 'APPROVED_RELEASE') return 'success'
  if (status === 'PENDING_APPROVAL' || status === 'INVESTIGATING') return 'warning'
  if (status === 'OPEN' || status === 'BLOCKED_CONFIRMED') return 'danger'
  return 'info'
}

async function loadCases(): Promise<void> {
  loadingCases.value = true
  casesError.value = ''
  try {
    cases.value = await listRiskCasesApi({
      status: caseFilters.status || undefined,
      severity: caseFilters.severity || undefined,
    })
  } catch (err) {
    casesError.value = extractErrorMessage(err, '加载风险案件失败')
  } finally {
    loadingCases.value = false
  }
}

async function loadAlerts(): Promise<void> {
  loadingAlerts.value = true
  try {
    alerts.value = await listRiskAlertsApi(alertStatusFilter.value || undefined)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载风险预警失败'))
  } finally {
    loadingAlerts.value = false
  }
}

function openCaseDetail(row: RiskCaseRecord): void {
  void detailDrawer.openWith(
    (signal) => getRiskCaseApi(row.id, signal),
    (err) => extractErrorMessage(err, '加载案件详情失败')
  )
}

function openReceiptDialog(row: RiskCaseRecord): void {
  activeCase.value = row
  receiptForm.receipt_type = 'INTERCEPT_RECEIPT'
  receiptForm.receipt_reference = ''
  receiptForm.receipt_currency = row.currency
  receiptForm.receipt_amount = row.amount
  receiptForm.issuer_system = 'CORE_PAYMENT_GW'
  receiptForm.receipt_sha256 = ''
  receiptForm.notes = ''
  receiptVisible.value = true
}

async function submitReceipt(): Promise<void> {
  if (!activeCase.value) return
  if (receiptForm.receipt_reference.trim().length < 4 || receiptForm.issuer_system.trim().length < 2) {
    ElMessage.warning('请填写完整的回执凭证号和签发系统')
    return
  }
  if (!isValidDecimalInput(receiptForm.receipt_amount)) {
    ElMessage.warning('请输入合法的回执金额')
    return
  }
  if (!isValidSha256Hex(receiptForm.receipt_sha256)) {
    ElMessage.warning('回执 SHA-256 必须为 64 位十六进制字符串')
    return
  }
  submitting.value = true
  try {
    await attachCaseReceiptApi(activeCase.value.id, {
      receipt_type: receiptForm.receipt_type,
      receipt_reference: receiptForm.receipt_reference.trim(),
      receipt_currency: receiptForm.receipt_currency.trim().toUpperCase(),
      receipt_amount: receiptForm.receipt_amount.trim(),
      issuer_system: receiptForm.issuer_system.trim(),
      receipt_sha256: receiptForm.receipt_sha256.trim().toLowerCase(),
      notes: receiptForm.notes.trim(),
    })
    ElMessage.success('回执已挂载并核验通过')
    receiptVisible.value = false
    await loadCases()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '回执核验失败'))
  } finally {
    submitting.value = false
  }
}

async function handleRequestRelease(row: RiskCaseRecord): Promise<void> {
  try {
    const { value } = await ElMessageBox.prompt(
      `对高风险案件 ${row.case_number} 发起集团审批放行申请，将生成规范化 SHA-256 快照并强制异人复核。请输入放行理由：`,
      '发起高风险放行集团审批',
      {
        confirmButtonText: '提交审批申请',
        cancelButtonText: '取消',
        inputPattern: /^.{4,512}$/,
        inputErrorMessage: '请输入至少 4 个字符的放行理由',
      }
    )
    await requestCaseReleaseApi(row.id, value.trim())
    ElMessage.success('已发起高风险放行集团审批')
    await loadCases()
  } catch (err) {
    if (err === 'cancel' || err === 'close') return
    ElMessage.error(extractErrorMessage(err, '发起放行审批失败'))
  }
}

function openApprovalDialog(row: RiskCaseRecord): void {
  activeCase.value = row
  approvalForm.decision = 'APPROVE'
  approvalForm.expected_snapshot_sha256 = row.approval_snapshot_sha256 || ''
  approvalForm.comment = ''
  approvalVisible.value = true
}

async function submitCaseApproval(): Promise<void> {
  if (!activeCase.value) return
  if (caseSodBlocked.value) {
    ElMessage.error('职责分离（SoD）拦截：禁止放行申请人自审')
    return
  }
  if (!isValidSha256Hex(approvalForm.expected_snapshot_sha256)) {
    ElMessage.warning('请输入 64 位有效的 SHA-256 业务快照摘要')
    return
  }
  submitting.value = true
  try {
    await decideCaseApprovalApi(activeCase.value.id, {
      decision: approvalForm.decision,
      expected_snapshot_sha256: approvalForm.expected_snapshot_sha256.trim().toLowerCase(),
      comment: approvalForm.comment.trim(),
    })
    ElMessage.success(approvalForm.decision === 'APPROVE' ? '已批准高风险放行' : '已驳回放行并确认拦截')
    approvalVisible.value = false
    await loadCases()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '提交集团审批失败'))
  } finally {
    submitting.value = false
  }
}

function openCloseDialog(row: RiskCaseRecord): void {
  activeCase.value = row
  closeForm.disposition_action = row.status === 'APPROVED_RELEASE' ? 'OVERRIDE_RELEASE' : 'BLOCK_CONFIRMED'
  closeForm.resolution_notes = ''
  closeVisible.value = true
}

async function submitCloseCase(): Promise<void> {
  if (!activeCase.value) return
  if (!activeCase.value.receipt_verified) {
    ElMessage.error('无有效核验回执禁止结案（FINX_RECEIPT_REQUIRED）')
    return
  }
  if (closeForm.resolution_notes.trim().length < 2) {
    ElMessage.warning('请输入至少 2 个字符的结案处置说明')
    return
  }
  submitting.value = true
  try {
    await closeCaseApi(activeCase.value.id, {
      disposition_action: closeForm.disposition_action,
      resolution_notes: closeForm.resolution_notes.trim(),
    })
    ElMessage.success('风险案件已结案')
    closeVisible.value = false
    await Promise.all([loadCases(), loadAlerts()])
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '结案失败'))
  } finally {
    submitting.value = false
  }
}

async function handleAckAlert(row: RiskAlertRecord): Promise<void> {
  try {
    await acknowledgeRiskAlertApi(row.id)
    ElMessage.success(`预警 ${row.alert_number} 已确认知悉`)
    await loadAlerts()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '确认预警失败'))
  }
}

onMounted(() => {
  void Promise.all([loadCases(), loadAlerts()])
})
</script>
