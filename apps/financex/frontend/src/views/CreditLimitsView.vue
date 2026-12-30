<template>
  <div class="finx-page">
    <div class="finx-page-header">
      <div>
        <h1 class="finx-page-title">客户授信与多币种额度台账</h1>
        <p class="finx-page-subtitle">
          严格按币种分列 Decimal(18,6) 精确核算，杜绝跨币种混加与并发超额放款；冻结/吊销全链路阻断，解冻强制集团 SHA-256 审批与 SoD 异人复核。
        </p>
      </div>
      <el-button
        type="primary"
        :disabled="!canManage"
        data-testid="create-credit-limit-btn"
        @click="openCreateDialog"
      >
        新增客户授信额度
      </el-button>
    </div>

    <!-- Per-currency KPI Totals (NEVER summed across currencies) -->
    <div v-if="currencyEntries.length > 0" class="finx-kpi-grid" data-testid="currency-totals-grid">
      <div
        v-for="[ccy, totals] in currencyEntries"
        :key="ccy"
        class="finx-kpi-card"
        :data-testid="`currency-total-${ccy}`"
      >
        <div class="finx-kpi-label">{{ ccy }} 授信总额（严格单币种汇总）</div>
        <div class="finx-kpi-value finx-mono">{{ formatCurrencyAmount(ccy, totals.credit_limit) }}</div>
        <div class="finx-kpi-sub finx-mono">
          <span>已用：{{ formatDecimal(totals.utilized_amount, 4, 2) }}</span>
          <span>可用：{{ formatDecimal(totals.available_amount, 4, 2) }}</span>
        </div>
      </div>
    </div>

    <div class="finx-card">
      <div class="finx-toolbar">
        <el-input
          v-model="filters.customer_code"
          placeholder="客户编码 (如 CUST-001)"
          clearable
          style="width: 190px"
          @keyup.enter="loadLimits"
        />
        <el-select v-model="filters.currency" placeholder="全部币种" clearable style="width: 130px">
          <el-option v-for="c in CURRENCIES" :key="c" :label="c" :value="c" />
        </el-select>
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 160px">
          <el-option label="ACTIVE (正常)" value="ACTIVE" />
          <el-option label="FROZEN (已冻结)" value="FROZEN" />
          <el-option label="PENDING_UNFREEZE (解冻待审)" value="PENDING_UNFREEZE" />
          <el-option label="REVOKED (已吊销)" value="REVOKED" />
        </el-select>
        <el-button type="primary" plain :loading="loading" @click="loadLimits">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </div>

      <el-alert v-if="loadError" type="error" :title="loadError" show-icon :closable="false" style="margin-bottom: 12px" />

      <div class="finx-table-scroll">
        <el-table :data="limits" v-loading="loading" border stripe>
          <template #empty>
            <el-empty description="暂无客户授信额度记录（当前租户无真实数据）" />
          </template>
          <el-table-column prop="customer_code" label="客户编码" min-width="120" />
          <el-table-column prop="customer_name" label="客户名称" min-width="150" show-overflow-tooltip />
          <el-table-column prop="currency" label="币种" width="80" />
          <el-table-column label="授信总额" min-width="140" align="right">
            <template #default="{ row }">
              <span class="finx-mono">{{ formatDecimal(row.credit_limit, 4, 2) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="已用额度" min-width="130" align="right">
            <template #default="{ row }">
              <span class="finx-mono">{{ formatDecimal(row.utilized_amount, 4, 2) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="可用额度" min-width="130" align="right">
            <template #default="{ row }">
              <span class="finx-mono" :style="{ color: compareDecimalStrings(row.available_amount, '0') <= 0 ? '#dc2626' : '#16a34a' }">
                {{ formatDecimal(row.available_amount, 4, 2) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="风险评级" width="100">
            <template #default="{ row }">
              <el-tag :type="riskTagType(row.risk_rating)" size="small">{{ row.risk_rating }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="150">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" min-width="320" fixed="right">
            <template #default="{ row }">
              <el-space wrap :size="6">
                <el-button
                  size="small"
                  type="primary"
                  plain
                  :disabled="!canManage || row.status !== 'ACTIVE'"
                  @click="openDrawdownDialog(row)"
                >
                  占用/放款
                </el-button>
                <el-button
                  size="small"
                  plain
                  :disabled="!canManage || row.status === 'REVOKED' || compareDecimalStrings(row.utilized_amount, '0') <= 0"
                  @click="openReleaseDialog(row)"
                >
                  释放
                </el-button>
                <el-button
                  v-if="row.status === 'ACTIVE'"
                  size="small"
                  type="warning"
                  plain
                  :disabled="!canManage"
                  @click="handleFreezeOrRevoke(row, 'FREEZE')"
                >
                  冻结
                </el-button>
                <el-button
                  v-if="row.status === 'FROZEN'"
                  size="small"
                  type="success"
                  plain
                  :disabled="!canManage"
                  @click="handleRequestUnfreeze(row)"
                >
                  申请解冻
                </el-button>
                <el-button
                  v-if="row.status === 'PENDING_UNFREEZE'"
                  size="small"
                  type="success"
                  :disabled="!canApprove"
                  data-testid="open-unfreeze-approve-btn"
                  @click="openUnfreezeApprovalDialog(row)"
                >
                  解冻审批
                </el-button>
                <el-button
                  v-if="row.status !== 'REVOKED'"
                  size="small"
                  type="danger"
                  plain
                  :disabled="!canManage"
                  @click="handleFreezeOrRevoke(row, 'REVOKE')"
                >
                  吊销
                </el-button>
                <el-button size="small" link type="primary" data-testid="open-ledger-btn" @click="openLedgerDrawer(row)">
                  不可变流水
                </el-button>
              </el-space>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- Create Credit Limit Dialog -->
    <el-dialog v-model="createVisible" title="新增客户多币种授信额度" width="520px" destroy-on-close>
      <el-form :model="createForm" label-position="top">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="客户编码 *" required>
              <el-input v-model="createForm.customer_code" placeholder="例如：CUST-CN-001" data-testid="credit-customer-code" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="客户名称 *" required>
              <el-input v-model="createForm.customer_name" placeholder="例如：华东制造集团" data-testid="credit-customer-name" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="币种 *" required>
              <el-select v-model="createForm.currency" style="width: 100%" data-testid="credit-currency">
                <el-option v-for="c in CURRENCIES" :key="c" :label="c" :value="c" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="授信总额 (Decimal) *" required>
              <el-input v-model="createForm.credit_limit" placeholder="500000.00" data-testid="credit-limit-amount" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="风险评级">
              <el-select v-model="createForm.risk_rating" style="width: 100%">
                <el-option label="LOW" value="LOW" />
                <el-option label="MEDIUM" value="MEDIUM" />
                <el-option label="HIGH" value="HIGH" />
                <el-option label="CRITICAL" value="CRITICAL" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="联系邮箱（出站 AI 自动脱敏）">
              <el-input v-model="createForm.contact_email" placeholder="treasury@example.com" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="联系电话（出站 AI 自动脱敏）">
              <el-input v-model="createForm.contact_phone" placeholder="13800138000" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="submit-create-credit-btn" @click="submitCreateLimit">
          确认授予
        </el-button>
      </template>
    </el-dialog>

    <!-- Drawdown / Utilize Dialog -->
    <el-dialog v-model="drawdownVisible" title="授信额度占用 / 放款" width="480px" destroy-on-close>
      <template v-if="activeLimit">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="客户">{{ activeLimit.customer_code }} ({{ activeLimit.customer_name }})</el-descriptions-item>
          <el-descriptions-item label="币种">{{ activeLimit.currency }}</el-descriptions-item>
          <el-descriptions-item label="当前可用额度">
            <span class="finx-mono">{{ formatCurrencyAmount(activeLimit.currency, activeLimit.available_amount) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="状态">{{ activeLimit.status }}</el-descriptions-item>
        </el-descriptions>

        <el-alert
          v-if="drawdownOverLimit"
          type="error"
          show-icon
          :closable="false"
          title="超额防线拦截：输入金额超过当前可用授信额度，后端将返回 409 FINX_CREDIT_LIMIT_EXCEEDED，请调整金额。"
          data-testid="drawdown-overlimit-alert"
          style="margin-bottom: 12px"
        />

        <el-form :model="drawdownForm" label-position="top">
          <el-form-item label="占用金额 (精确 Decimal) *" required>
            <el-input v-model="drawdownForm.amount" placeholder="例如：10000.00" data-testid="drawdown-amount-input" />
          </el-form-item>
          <el-form-item label="模式">
            <el-radio-group v-model="drawdownForm.mode">
              <el-radio value="SUBMIT">立即提交占用 (SUBMIT)</el-radio>
              <el-radio value="DRAFT">保存草稿 (DRAFT)</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="资金用途说明">
            <el-input v-model="drawdownForm.purpose" placeholder="例如：贸易融资放款" />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button @click="drawdownVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          :disabled="drawdownOverLimit"
          data-testid="submit-drawdown-btn"
          @click="submitDrawdown"
        >
          确认占用
        </el-button>
      </template>
    </el-dialog>

    <!-- Release Credit Dialog -->
    <el-dialog v-model="releaseVisible" title="释放已占用授信额度" width="460px" destroy-on-close>
      <template v-if="activeLimit">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="客户">{{ activeLimit.customer_code }}</el-descriptions-item>
          <el-descriptions-item label="已用额度">
            <span class="finx-mono">{{ formatCurrencyAmount(activeLimit.currency, activeLimit.utilized_amount) }}</span>
          </el-descriptions-item>
        </el-descriptions>

        <el-alert
          v-if="releaseOverUtilized"
          type="error"
          show-icon
          :closable="false"
          title="超额释放拦截：释放金额不能大于当前已用额度。"
          data-testid="release-overutilized-alert"
          style="margin-bottom: 12px"
        />

        <el-form :model="releaseForm" label-position="top">
          <el-form-item label="释放金额 (Decimal) *" required>
            <el-input v-model="releaseForm.amount" placeholder="例如：5000.00" data-testid="release-amount-input" />
          </el-form-item>
          <el-form-item label="还款 / 核销关联单号">
            <el-input v-model="releaseForm.reference_id" placeholder="例如：REPAY-2026-001" />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button @click="releaseVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          :disabled="releaseOverUtilized"
          data-testid="submit-release-btn"
          @click="submitRelease"
        >
          确认释放
        </el-button>
      </template>
    </el-dialog>

    <!-- Unfreeze Group Approval Dialog (SHA-256 + SoD frontend guard) -->
    <el-dialog v-model="unfreezeApprovalVisible" title="授信解冻集团审批（SHA-256 快照与 SoD 复核）" width="560px" destroy-on-close>
      <template v-if="activeLimit">
        <el-alert
          v-if="unfreezeSodBlocked"
          type="error"
          show-icon
          :closable="false"
          title="职责分离（SoD）前端拦截：当前登录人与解冻申请人一致，禁止自审！请切换其他审批人账号复核（后端同样强制返回 403 FINX_SOD_VIOLATION）。"
          data-testid="unfreeze-sod-alert"
          style="margin-bottom: 14px"
        />

        <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="客户编码">{{ activeLimit.customer_code }}</el-descriptions-item>
          <el-descriptions-item label="币种与额度">
            {{ formatCurrencyAmount(activeLimit.currency, activeLimit.credit_limit) }}
          </el-descriptions-item>
          <el-descriptions-item label="解冻申请人 ID" :span="2">
            <span class="finx-mono">{{ activeLimit.unfreeze_requested_by || '—' }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="业务快照 SHA-256" :span="2">
            <div class="finx-sha-box">{{ activeLimit.approval_snapshot_sha256 || '未生成' }}</div>
          </el-descriptions-item>
        </el-descriptions>

        <el-form :model="unfreezeApprovalForm" label-position="top">
          <el-form-item label="审批决策">
            <el-radio-group v-model="unfreezeApprovalForm.decision">
              <el-radio value="APPROVE">批准解冻 (APPROVE)</el-radio>
              <el-radio value="REJECT">驳回保持冻结 (REJECT)</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="确认快照 SHA-256 (64位十六进制) *" required>
            <el-input
              v-model="unfreezeApprovalForm.expected_snapshot_sha256"
              placeholder="须与上方业务快照 SHA-256 严格一致"
              data-testid="unfreeze-sha-input"
            />
          </el-form-item>
          <el-form-item label="审批意见">
            <el-input v-model="unfreezeApprovalForm.comment" type="textarea" :rows="2" placeholder="请输入风控复核意见" />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button @click="unfreezeApprovalVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          :disabled="unfreezeSodBlocked || !canApprove"
          data-testid="submit-unfreeze-approve-btn"
          @click="submitUnfreezeApproval"
        >
          提交集团审批决策
        </el-button>
      </template>
    </el-dialog>

    <!-- Immutable Credit Limit Ledger Drawer (Race-Condition Guarded) -->
    <el-drawer
      v-model="ledgerDrawer.visible.value"
      :title="`不可变授信额度流水 — ${ledgerTargetLabel}`"
      size="min(760px, 94vw)"
      @close="ledgerDrawer.close"
    >
      <el-alert
        type="info"
        show-icon
        :closable="false"
        title="该流水表受 PostgreSQL 16 BEFORE UPDATE OR DELETE Append-Only 触发器与 RLS 双重保护，仅追加、不可篡改。"
        style="margin-bottom: 12px"
      />
      <el-alert
        v-if="ledgerDrawer.errorMessage.value"
        type="error"
        :title="ledgerDrawer.errorMessage.value"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-table :data="ledgerDrawer.data.value || []" v-loading="ledgerDrawer.loading.value" border stripe size="small">
        <template #empty>
          <el-empty description="暂无额度流水" />
        </template>
        <el-table-column prop="movement_type" label="变动类型" width="135" />
        <el-table-column label="变动金额" width="130" align="right">
          <template #default="{ row }">
            <span class="finx-mono">{{ formatDecimal(row.amount_delta, 4, 2) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="变动后已用" width="130" align="right">
          <template #default="{ row }">
            <span class="finx-mono">{{ formatDecimal(row.utilized_after, 4, 2) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="变动后可用" width="130" align="right">
          <template #default="{ row }">
            <span class="finx-mono">{{ formatDecimal(row.available_after, 4, 2) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="reference_type" label="关联类型" width="120" />
        <el-table-column label="时间" min-width="155">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  createCreditDrawdownApi,
  createCreditLimitApi,
  decideUnfreezeApprovalApi,
  listCreditLimitLedgerApi,
  listCreditLimitsApi,
  releaseCreditApi,
  transitionCreditLimitStatusApi,
} from '@/api/finx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import type {
  ApprovalDecision,
  CreditLimitLedgerEntry,
  CreditLimitRecord,
  CurrencyTotalsSummary,
  DrawdownMode,
  RiskRating,
} from '@/types/finx'
import {
  compareDecimalStrings,
  formatCurrencyAmount,
  formatDateTime,
  formatDecimal,
  isSelfApprovalBlocked,
  isValidDecimalInput,
  isValidSha256Hex,
} from '@/utils/format'

const CURRENCIES = ['CNY', 'USD', 'EUR', 'HKD', 'GBP', 'JPY', 'SGD']

const auth = useAuthStore()
const canManage = computed(() => auth.canWrite('finx:credit:manage'))
const canApprove = computed(() => auth.canWrite('finx:credit:approve'))

const loading = ref(false)
const submitting = ref(false)
const loadError = ref('')
const limits = ref<CreditLimitRecord[]>([])
const totalsByCurrency = ref<Record<string, CurrencyTotalsSummary>>({})

const currencyEntries = computed(() => Object.entries(totalsByCurrency.value))

const filters = reactive({
  customer_code: '',
  currency: '',
  status: '',
})

const createVisible = ref(false)
const createForm = reactive({
  customer_code: '',
  customer_name: '',
  currency: 'CNY',
  credit_limit: '',
  risk_rating: 'LOW' as RiskRating,
  contact_email: '',
  contact_phone: '',
})

const activeLimit = ref<CreditLimitRecord | null>(null)

const drawdownVisible = ref(false)
const drawdownForm = reactive({
  amount: '',
  mode: 'SUBMIT' as DrawdownMode,
  purpose: '',
})

const releaseVisible = ref(false)
const releaseForm = reactive({
  amount: '',
  reference_id: '',
})

const unfreezeApprovalVisible = ref(false)
const unfreezeApprovalForm = reactive({
  decision: 'APPROVE' as ApprovalDecision,
  expected_snapshot_sha256: '',
  comment: '',
})

const ledgerTargetLabel = ref('')
const ledgerDrawer = useDrawerGuard<CreditLimitLedgerEntry[]>()

const drawdownOverLimit = computed(() => {
  if (!activeLimit.value || !drawdownForm.amount.trim()) return false
  if (!isValidDecimalInput(drawdownForm.amount)) return false
  return compareDecimalStrings(drawdownForm.amount, activeLimit.value.available_amount) > 0
})

const releaseOverUtilized = computed(() => {
  if (!activeLimit.value || !releaseForm.amount.trim()) return false
  if (!isValidDecimalInput(releaseForm.amount)) return false
  return compareDecimalStrings(releaseForm.amount, activeLimit.value.utilized_amount) > 0
})

const unfreezeSodBlocked = computed(() =>
  isSelfApprovalBlocked(auth.profile?.user_id, activeLimit.value?.unfreeze_requested_by)
)

function statusTagType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'ACTIVE') return 'success'
  if (status === 'FROZEN' || status === 'PENDING_UNFREEZE') return 'warning'
  if (status === 'REVOKED') return 'danger'
  return 'info'
}

function riskTagType(rating: string): 'success' | 'warning' | 'danger' | 'info' {
  if (rating === 'CRITICAL' || rating === 'HIGH') return 'danger'
  if (rating === 'MEDIUM') return 'warning'
  return 'success'
}

async function loadLimits(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const res = await listCreditLimitsApi({
      customer_code: filters.customer_code.trim() || undefined,
      currency: filters.currency || undefined,
      status: filters.status || undefined,
    })
    limits.value = res.items
    totalsByCurrency.value = res.totals_by_currency || {}
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载授信额度台账失败')
  } finally {
    loading.value = false
  }
}

function resetFilters(): void {
  filters.customer_code = ''
  filters.currency = ''
  filters.status = ''
  void loadLimits()
}

function openCreateDialog(): void {
  createForm.customer_code = ''
  createForm.customer_name = ''
  createForm.currency = 'CNY'
  createForm.credit_limit = ''
  createForm.risk_rating = 'LOW'
  createForm.contact_email = ''
  createForm.contact_phone = ''
  createVisible.value = true
}

async function submitCreateLimit(): Promise<void> {
  if (!createForm.customer_code.trim() || !createForm.customer_name.trim()) {
    ElMessage.warning('请填写客户编码和客户名称')
    return
  }
  if (!isValidDecimalInput(createForm.credit_limit)) {
    ElMessage.warning('请输入合法的大于 0 的 Decimal 授信总额（最多 6 位小数）')
    return
  }
  submitting.value = true
  try {
    await createCreditLimitApi({
      customer_code: createForm.customer_code.trim().toUpperCase(),
      customer_name: createForm.customer_name.trim(),
      currency: createForm.currency,
      credit_limit: createForm.credit_limit.trim(),
      risk_rating: createForm.risk_rating,
      contact_email: createForm.contact_email.trim(),
      contact_phone: createForm.contact_phone.trim(),
    })
    ElMessage.success('客户授信额度已创建')
    createVisible.value = false
    await loadLimits()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建授信额度失败'))
  } finally {
    submitting.value = false
  }
}

function openDrawdownDialog(row: CreditLimitRecord): void {
  activeLimit.value = row
  drawdownForm.amount = ''
  drawdownForm.mode = 'SUBMIT'
  drawdownForm.purpose = ''
  drawdownVisible.value = true
}

async function submitDrawdown(): Promise<void> {
  if (!activeLimit.value) return
  if (!isValidDecimalInput(drawdownForm.amount)) {
    ElMessage.warning('请输入合法的大于 0 的占用金额')
    return
  }
  if (drawdownOverLimit.value) {
    ElMessage.error('输入金额超过可用授信额度')
    return
  }
  submitting.value = true
  try {
    await createCreditDrawdownApi(activeLimit.value.id, {
      amount: drawdownForm.amount.trim(),
      currency: activeLimit.value.currency,
      mode: drawdownForm.mode,
      purpose: drawdownForm.purpose.trim(),
    })
    ElMessage.success(drawdownForm.mode === 'SUBMIT' ? '额度占用/放款成功' : '放款草稿已保存')
    drawdownVisible.value = false
    await loadLimits()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '额度占用失败'))
  } finally {
    submitting.value = false
  }
}

function openReleaseDialog(row: CreditLimitRecord): void {
  activeLimit.value = row
  releaseForm.amount = ''
  releaseForm.reference_id = ''
  releaseVisible.value = true
}

async function submitRelease(): Promise<void> {
  if (!activeLimit.value) return
  if (!isValidDecimalInput(releaseForm.amount)) {
    ElMessage.warning('请输入合法的大于 0 的释放金额')
    return
  }
  if (releaseOverUtilized.value) {
    ElMessage.error('释放金额不能超过已用额度')
    return
  }
  submitting.value = true
  try {
    await releaseCreditApi(activeLimit.value.id, {
      amount: releaseForm.amount.trim(),
      currency: activeLimit.value.currency,
      reference_id: releaseForm.reference_id.trim(),
    })
    ElMessage.success('授信额度已释放')
    releaseVisible.value = false
    await loadLimits()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '释放授信额度失败'))
  } finally {
    submitting.value = false
  }
}

async function handleFreezeOrRevoke(row: CreditLimitRecord, action: 'FREEZE' | 'REVOKE'): Promise<void> {
  const isRevoke = action === 'REVOKE'
  const title = isRevoke ? '二次确认：永久吊销授信额度（不可逆）' : '二次确认：冻结授信额度'
  const promptText = isRevoke
    ? `吊销 ${row.customer_code} (${row.currency}) 为不可逆终态，将立即阻断一切新放款与草稿提交。请输入吊销原因：`
    : `冻结 ${row.customer_code} (${row.currency}) 将立即阻断新放款与草稿提交，后续需集团审批方可解冻。请输入冻结原因：`

  try {
    const { value } = await ElMessageBox.prompt(promptText, title, {
      confirmButtonText: isRevoke ? '确认永久吊销' : '确认冻结',
      cancelButtonText: '取消',
      confirmButtonClass: isRevoke ? 'el-button--danger' : 'el-button--warning',
      inputPattern: /^.{2,512}$/,
      inputErrorMessage: '请输入至少 2 个字符的原因',
    })
    await transitionCreditLimitStatusApi(row.id, { action, reason: value.trim() })
    ElMessage.success(isRevoke ? '授信额度已永久吊销' : '授信额度已冻结')
    await loadLimits()
  } catch (err) {
    if (err === 'cancel' || err === 'close') return
    ElMessage.error(extractErrorMessage(err, '状态变更失败'))
  }
}

async function handleRequestUnfreeze(row: CreditLimitRecord): Promise<void> {
  try {
    const { value } = await ElMessageBox.prompt(
      `为 ${row.customer_code} (${row.currency}) 发起集团审批中心解冻申请，将生成不可篡改的 SHA-256 业务快照。请输入解冻说明：`,
      '发起授信解冻审批申请',
      {
        confirmButtonText: '提交解冻申请',
        cancelButtonText: '取消',
        inputPattern: /^.{2,512}$/,
        inputErrorMessage: '请输入至少 2 个字符的解冻说明',
      }
    )
    await transitionCreditLimitStatusApi(row.id, { action: 'REQUEST_UNFREEZE', reason: value.trim() })
    ElMessage.success('已发起集团解冻审批申请（SHA-256 快照已生成）')
    await loadLimits()
  } catch (err) {
    if (err === 'cancel' || err === 'close') return
    ElMessage.error(extractErrorMessage(err, '发起解冻申请失败'))
  }
}

function openUnfreezeApprovalDialog(row: CreditLimitRecord): void {
  activeLimit.value = row
  unfreezeApprovalForm.decision = 'APPROVE'
  unfreezeApprovalForm.expected_snapshot_sha256 = row.approval_snapshot_sha256 || ''
  unfreezeApprovalForm.comment = ''
  unfreezeApprovalVisible.value = true
}

async function submitUnfreezeApproval(): Promise<void> {
  if (!activeLimit.value) return
  if (unfreezeSodBlocked.value) {
    ElMessage.error('职责分离（SoD）拦截：禁止申请人自审')
    return
  }
  if (!isValidSha256Hex(unfreezeApprovalForm.expected_snapshot_sha256)) {
    ElMessage.warning('请输入 64 位有效的 SHA-256 十六进制摘要')
    return
  }
  submitting.value = true
  try {
    await decideUnfreezeApprovalApi(activeLimit.value.id, {
      decision: unfreezeApprovalForm.decision,
      expected_snapshot_sha256: unfreezeApprovalForm.expected_snapshot_sha256.trim().toLowerCase(),
      comment: unfreezeApprovalForm.comment.trim(),
    })
    ElMessage.success(unfreezeApprovalForm.decision === 'APPROVE' ? '已批准解冻授信额度' : '已驳回解冻申请')
    unfreezeApprovalVisible.value = false
    await loadLimits()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '审批提交失败'))
  } finally {
    submitting.value = false
  }
}

function openLedgerDrawer(row: CreditLimitRecord): void {
  ledgerTargetLabel.value = `${row.customer_code} (${row.currency})`
  void ledgerDrawer.openWith(
    (signal) => listCreditLimitLedgerApi(row.id, signal),
    (err) => extractErrorMessage(err, '加载授信额度流水失败')
  )
}

onMounted(() => {
  void loadLimits()
})
</script>
