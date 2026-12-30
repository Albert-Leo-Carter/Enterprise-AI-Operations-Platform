<template>
  <div class="finx-page">
    <div class="finx-page-header">
      <div>
        <h1 class="finx-page-title">实时交易风控规则与反欺诈试算</h1>
        <p class="finx-page-subtitle">
          版本化风控规则（单笔限额 / 频次窗口 / 黑名单 / 跨币种高危地区）配置与交易实时评估试算，支持 Idempotency-Key 防重回放与自动建案。
        </p>
      </div>
    </div>

    <div class="finx-card">
      <el-tabs v-model="activeTab">
        <!-- Tab 1: Versioned Risk Rules -->
        <el-tab-pane label="版本化风控规则" name="rules">
          <div class="finx-toolbar">
            <el-switch v-model="activeOnly" active-text="仅显示生效版本" inactive-text="含历史版本" @change="loadRules" />
            <el-button plain :loading="loadingRules" @click="loadRules">刷新规则</el-button>
            <el-button
              type="primary"
              :disabled="!canManageRules"
              data-testid="create-rule-btn"
              @click="openRuleDialog"
            >
              发布新规则 / 升级版本
            </el-button>
          </div>

          <el-alert v-if="rulesError" type="error" :title="rulesError" show-icon :closable="false" style="margin-bottom: 12px" />

          <div class="finx-table-scroll">
            <el-table :data="rules" v-loading="loadingRules" border stripe>
              <template #empty>
                <el-empty description="暂无风控规则（请点击发布新规则）" />
              </template>
              <el-table-column prop="rule_code" label="规则码" min-width="140" />
              <el-table-column label="版本" width="75">
                <template #default="{ row }">v{{ row.version }}</template>
              </el-table-column>
              <el-table-column prop="name" label="规则名称" min-width="160" show-overflow-tooltip />
              <el-table-column prop="rule_type" label="类型" min-width="180" />
              <el-table-column label="阈值 / 参数" min-width="180">
                <template #default="{ row }">
                  <span v-if="row.rule_type === 'SINGLE_TXN_LIMIT'" class="finx-mono">
                    {{ formatCurrencyAmount(row.currency || '', row.threshold_amount) }}
                  </span>
                  <span v-else-if="row.rule_type === 'VELOCITY_WINDOW'" class="finx-mono">
                    {{ row.window_seconds }}s 内最多 {{ row.max_count_in_window }} 笔
                  </span>
                  <span v-else-if="row.rule_type === 'CROSS_CURRENCY_COUNTERPARTY'">
                    高危国家：{{ formatHighRiskCountries(row.config) }}
                  </span>
                  <span v-else>匹配黑名单库</span>
                </template>
              </el-table-column>
              <el-table-column label="权重分" width="90" align="right">
                <template #default="{ row }">
                  <span class="finx-mono">{{ row.score_weight }}</span>
                </template>
              </el-table-column>
              <el-table-column label="命中动作" width="135">
                <template #default="{ row }">
                  <el-tag :type="actionTagType(row.action_on_hit)" size="small">{{ row.action_on_hit }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="90">
                <template #default="{ row }">
                  <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
                    {{ row.is_active ? '生效' : '历史' }}
                  </el-tag>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <!-- Tab 2: Anti-Fraud Blacklist -->
        <el-tab-pane label="反欺诈黑名单库" name="blacklist">
          <div class="finx-toolbar">
            <el-button plain :loading="loadingBlacklist" @click="loadBlacklist">刷新黑名单</el-button>
            <el-button
              type="primary"
              :disabled="!canManageRules"
              data-testid="create-blacklist-btn"
              @click="openBlacklistDialog"
            >
              新增黑名单条目
            </el-button>
          </div>

          <el-alert v-if="blacklistError" type="error" :title="blacklistError" show-icon :closable="false" style="margin-bottom: 12px" />

          <div class="finx-table-scroll">
            <el-table :data="blacklist" v-loading="loadingBlacklist" border stripe>
              <template #empty>
                <el-empty description="暂无反欺诈黑名单条目" />
              </template>
              <el-table-column prop="entity_type" label="实体类型" width="140" />
              <el-table-column prop="entity_value" label="实体值" min-width="180" />
              <el-table-column label="风险等级" width="110">
                <template #default="{ row }">
                  <el-tag :type="row.severity === 'CRITICAL' ? 'danger' : 'warning'" size="small">{{ row.severity }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="reason" label="拉黑原因" min-width="220" show-overflow-tooltip />
              <el-table-column label="创建时间" width="170">
                <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>

        <!-- Tab 3: Real-Time Transaction Evaluation & History -->
        <el-tab-pane label="交易实时评估试算" name="evaluate">
          <el-row :gutter="16">
            <el-col :xs="24" :lg="10">
              <div class="finx-card" style="margin-bottom: 14px">
                <h3 style="margin: 0 0 12px; font-size: 15px">实时反欺诈评估试算台</h3>
                <el-form :model="evalForm" label-position="top" size="default">
                  <el-row :gutter="10">
                    <el-col :span="12">
                      <el-form-item label="交易流水号 *" required>
                        <el-input v-model="evalForm.transaction_ref" placeholder="TXN-2026-0001" data-testid="eval-txn-ref" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="12">
                      <el-form-item label="客户编码 *" required>
                        <el-input v-model="evalForm.customer_code" placeholder="CUST-CN-001" data-testid="eval-customer-code" />
                      </el-form-item>
                    </el-col>
                  </el-row>
                  <el-row :gutter="10">
                    <el-col :span="12">
                      <el-form-item label="交易对手方 *" required>
                        <el-input v-model="evalForm.counterparty_code" placeholder="CP-SH-01" data-testid="eval-counterparty" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="12">
                      <el-form-item label="对手方国家/地区">
                        <el-input v-model="evalForm.counterparty_country" placeholder="CN / US / KY" data-testid="eval-country" />
                      </el-form-item>
                    </el-col>
                  </el-row>
                  <el-row :gutter="10">
                    <el-col :span="8">
                      <el-form-item label="币种 *" required>
                        <el-select v-model="evalForm.currency" style="width: 100%" data-testid="eval-currency">
                          <el-option v-for="c in CURRENCIES" :key="c" :label="c" :value="c" />
                        </el-select>
                      </el-form-item>
                    </el-col>
                    <el-col :span="8">
                      <el-form-item label="交易金额 *" required>
                        <el-input v-model="evalForm.amount" placeholder="120000.00" data-testid="eval-amount" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="8">
                      <el-form-item label="交易渠道">
                        <el-select v-model="evalForm.channel" style="width: 100%">
                          <el-option label="WIRE" value="WIRE" />
                          <el-option label="SWIFT" value="SWIFT" />
                          <el-option label="API" value="API" />
                          <el-option label="POS" value="POS" />
                        </el-select>
                      </el-form-item>
                    </el-col>
                  </el-row>
                  <el-form-item label="账号（可选，用于黑名单核验）">
                    <el-input v-model="evalForm.account_no" placeholder="6222..." />
                  </el-form-item>
                  <el-form-item label="Idempotency-Key（留空自动生成，同键同载幂等回放）">
                    <el-input v-model="evalForm.idempotency_key" placeholder="可选，指定后可测试幂等防重" />
                  </el-form-item>
                  <el-button
                    type="primary"
                    :loading="evaluating"
                    :disabled="!canEvaluateTxn"
                    data-testid="run-eval-btn"
                    style="width: 100%"
                    @click="submitEvaluation"
                  >
                    执行实时风控评估
                  </el-button>
                </el-form>
              </div>
            </el-col>

            <el-col :xs="24" :lg="14">
              <!-- Real-time Evaluation Result Banner -->
              <div v-if="latestEval" class="finx-card" style="margin-bottom: 14px" data-testid="eval-result-card">
                <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; margin-bottom: 10px">
                  <div style="display: flex; align-items: center; gap: 10px">
                    <el-tag :type="decisionTagType(latestEval.decision)" effect="dark" size="large" data-testid="eval-decision-tag">
                      决策：{{ latestEval.decision }}
                    </el-tag>
                    <span class="finx-mono" style="font-weight: 700; font-size: 16px">
                      风险分：{{ latestEval.risk_score }} / 100.00
                    </span>
                  </div>
                  <el-tag v-if="latestEval.idempotent_replay" type="info" size="small">幂等回放 (Replay)</el-tag>
                </div>

                <el-descriptions :column="2" border size="small">
                  <el-descriptions-item label="交易流水">{{ latestEval.transaction_ref }}</el-descriptions-item>
                  <el-descriptions-item label="金额">
                    <span class="finx-mono">{{ formatCurrencyAmount(latestEval.currency, latestEval.amount) }}</span>
                  </el-descriptions-item>
                  <el-descriptions-item label="自动建案 Case ID">{{ latestEval.case_id || '未触发建案' }}</el-descriptions-item>
                  <el-descriptions-item label="预警 Alert ID">{{ latestEval.alert_id || '未触发预警' }}</el-descriptions-item>
                </el-descriptions>

                <div style="margin-top: 10px">
                  <div style="font-size: 12px; color: var(--finx-muted); margin-bottom: 6px">命中规则明细：</div>
                  <el-tag
                    v-for="(hit, idx) in latestEval.matched_rules"
                    :key="idx"
                    :type="actionTagType(hit.action_on_hit || 'FLAG')"
                    size="small"
                    style="margin-right: 6px; margin-bottom: 4px"
                  >
                    {{ hit.rule_code }} (+{{ hit.score_weight || '0' }}): {{ hit.reason || hit.rule_type }}
                  </el-tag>
                  <span v-if="!latestEval.matched_rules || latestEval.matched_rules.length === 0" style="font-size: 13px; color: #16a34a">
                    未命中风险规则，交易放行。
                  </span>
                </div>
              </div>

              <!-- Evaluation History Table -->
              <div class="finx-card">
                <div class="finx-toolbar">
                  <el-input v-model="evalFilters.customer_code" placeholder="按客户编码筛选" clearable style="width: 160px" />
                  <el-select v-model="evalFilters.decision" placeholder="全部决策" clearable style="width: 145px">
                    <el-option label="ALLOW" value="ALLOW" />
                    <el-option label="MANUAL_REVIEW" value="MANUAL_REVIEW" />
                    <el-option label="BLOCK" value="BLOCK" />
                  </el-select>
                  <el-button plain :loading="loadingEvals" @click="loadEvaluations">刷新记录</el-button>
                </div>

                <div class="finx-table-scroll">
                  <el-table :data="evaluations" v-loading="loadingEvals" border stripe size="small">
                    <template #empty>
                      <el-empty description="暂无交易风控评估历史" />
                    </template>
                    <el-table-column prop="transaction_ref" label="交易流水" min-width="130" />
                    <el-table-column prop="customer_code" label="客户" width="110" />
                    <el-table-column label="金额" width="130" align="right">
                      <template #default="{ row }">
                        <span class="finx-mono">{{ formatCurrencyAmount(row.currency, row.amount) }}</span>
                      </template>
                    </el-table-column>
                    <el-table-column label="评分" width="75" align="right">
                      <template #default="{ row }"><span class="finx-mono">{{ row.risk_score }}</span></template>
                    </el-table-column>
                    <el-table-column label="决策" width="135">
                      <template #default="{ row }">
                        <el-tag :type="decisionTagType(row.decision)" size="small">{{ row.decision }}</el-tag>
                      </template>
                    </el-table-column>
                    <el-table-column label="评估时间" min-width="150">
                      <template #default="{ row }">{{ formatDateTime(row.evaluated_at) }}</template>
                    </el-table-column>
                  </el-table>
                </div>
              </div>
            </el-col>
          </el-row>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- Create / Version Risk Rule Dialog -->
    <el-dialog v-model="ruleDialogVisible" title="发布 / 升级版本化风控规则" width="540px" destroy-on-close>
      <el-form :model="ruleForm" label-position="top">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="规则编码（同码自动递增版本）*" required>
              <el-input v-model="ruleForm.rule_code" placeholder="RULE-SINGLE-CNY" data-testid="rule-code-input" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="规则名称 *" required>
              <el-input v-model="ruleForm.name" placeholder="单笔大额人民币限额拦截" data-testid="rule-name-input" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="规则类型 *" required>
              <el-select v-model="ruleForm.rule_type" style="width: 100%" data-testid="rule-type-select">
                <el-option label="单笔同币种限额 (SINGLE_TXN_LIMIT)" value="SINGLE_TXN_LIMIT" />
                <el-option label="时间窗口频次 (VELOCITY_WINDOW)" value="VELOCITY_WINDOW" />
                <el-option label="反欺诈黑名单 (BLACKLIST)" value="BLACKLIST" />
                <el-option label="跨币种/高危国家 (CROSS_CURRENCY_COUNTERPARTY)" value="CROSS_CURRENCY_COUNTERPARTY" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="命中动作">
              <el-select v-model="ruleForm.action_on_hit" style="width: 100%">
                <el-option label="BLOCK (直接拦截并建案)" value="BLOCK" />
                <el-option label="MANUAL_REVIEW (人工复核并建案)" value="MANUAL_REVIEW" />
                <el-option label="FLAG (标记累加评分)" value="FLAG" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row v-if="ruleForm.rule_type === 'SINGLE_TXN_LIMIT'" :gutter="12">
          <el-col :span="12">
            <el-form-item label="限制币种 *" required>
              <el-select v-model="ruleForm.currency" style="width: 100%">
                <el-option v-for="c in CURRENCIES" :key="c" :label="c" :value="c" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="单笔阈值金额 (Decimal) *" required>
              <el-input v-model="ruleForm.threshold_amount" placeholder="100000.00" data-testid="rule-threshold-input" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row v-if="ruleForm.rule_type === 'VELOCITY_WINDOW'" :gutter="12">
          <el-col :span="12">
            <el-form-item label="时间窗口（秒，10-86400）*" required>
              <el-input-number v-model="ruleForm.window_seconds" :min="10" :max="86400" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="窗口内最大交易笔数 *" required>
              <el-input-number v-model="ruleForm.max_count_in_window" :min="1" :max="10000" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item
          v-if="ruleForm.rule_type === 'CROSS_CURRENCY_COUNTERPARTY'"
          label="高危国家/地区代码（逗号分隔，如 KP,IR,SY,KY）"
        >
          <el-input v-model="ruleForm.high_risk_countries" placeholder="KP,IR,SY,KY" />
        </el-form-item>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="风险权重分 (1.00 - 100.00)">
              <el-input v-model="ruleForm.score_weight" placeholder="55.00" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="立即激活">
              <el-switch v-model="ruleForm.activate" active-text="激活并停用旧版本" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="ruleDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingRule" data-testid="submit-rule-btn" @click="submitRule">
          发布规则
        </el-button>
      </template>
    </el-dialog>

    <!-- Create Blacklist Entry Dialog -->
    <el-dialog v-model="blacklistDialogVisible" title="新增反欺诈黑名单条目" width="460px" destroy-on-close>
      <el-form :model="blacklistForm" label-position="top">
        <el-form-item label="实体类型">
          <el-select v-model="blacklistForm.entity_type" style="width: 100%">
            <el-option label="COUNTERPARTY (交易对手方)" value="COUNTERPARTY" />
            <el-option label="ACCOUNT (银行账号)" value="ACCOUNT" />
            <el-option label="CUSTOMER (客户编码)" value="CUSTOMER" />
            <el-option label="COUNTRY (高危国家/地区)" value="COUNTRY" />
          </el-select>
        </el-form-item>
        <el-form-item label="实体值 *" required>
          <el-input v-model="blacklistForm.entity_value" placeholder="例如：CP-BAD-999" data-testid="blacklist-value-input" />
        </el-form-item>
        <el-form-item label="风险等级">
          <el-select v-model="blacklistForm.severity" style="width: 100%">
            <el-option label="CRITICAL" value="CRITICAL" />
            <el-option label="HIGH" value="HIGH" />
            <el-option label="MEDIUM" value="MEDIUM" />
          </el-select>
        </el-form-item>
        <el-form-item label="拉黑原因 *" required>
          <el-input v-model="blacklistForm.reason" type="textarea" :rows="2" placeholder="制裁名单 / 涉诈账户" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="blacklistDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingBlacklist" data-testid="submit-blacklist-btn" @click="submitBlacklist">
          确认添加
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  createBlacklistEntryApi,
  createRiskRuleApi,
  evaluateTransactionApi,
  listBlacklistEntriesApi,
  listRiskRulesApi,
  listTransactionEvaluationsApi,
} from '@/api/finx'
import { extractErrorMessage } from '@/api/client'
import type {
  BlacklistEntityType,
  BlacklistEntryRecord,
  BlacklistSeverity,
  RiskRuleRecord,
  RiskRuleType,
  RuleActionOnHit,
  TransactionEvaluationRecord,
} from '@/types/finx'
import { formatCurrencyAmount, formatDateTime, isValidDecimalInput } from '@/utils/format'

const CURRENCIES = ['CNY', 'USD', 'EUR', 'HKD', 'GBP', 'JPY', 'SGD']

const auth = useAuthStore()
const canManageRules = computed(() => auth.canWrite('finx:rule:manage'))
const canEvaluateTxn = computed(() => auth.canWrite('finx:txn:evaluate'))

const activeTab = ref<'rules' | 'blacklist' | 'evaluate'>('rules')

const activeOnly = ref(true)
const loadingRules = ref(false)
const rulesError = ref('')
const rules = ref<RiskRuleRecord[]>([])

const loadingBlacklist = ref(false)
const blacklistError = ref('')
const blacklist = ref<BlacklistEntryRecord[]>([])

const loadingEvals = ref(false)
const evaluating = ref(false)
const evaluations = ref<TransactionEvaluationRecord[]>([])
const latestEval = ref<TransactionEvaluationRecord | null>(null)

const evalFilters = reactive({
  customer_code: '',
  decision: '',
})

const evalForm = reactive({
  transaction_ref: '',
  customer_code: '',
  counterparty_code: '',
  counterparty_country: 'CN',
  currency: 'CNY',
  amount: '',
  channel: 'WIRE',
  account_no: '',
  idempotency_key: '',
})

const ruleDialogVisible = ref(false)
const savingRule = ref(false)
const ruleForm = reactive({
  rule_code: '',
  name: '',
  rule_type: 'SINGLE_TXN_LIMIT' as RiskRuleType,
  currency: 'CNY',
  threshold_amount: '',
  window_seconds: 300,
  max_count_in_window: 5,
  high_risk_countries: 'KP,IR,SY',
  score_weight: '55.00',
  action_on_hit: 'MANUAL_REVIEW' as RuleActionOnHit,
  activate: true,
})

const blacklistDialogVisible = ref(false)
const savingBlacklist = ref(false)
const blacklistForm = reactive({
  entity_type: 'COUNTERPARTY' as BlacklistEntityType,
  entity_value: '',
  severity: 'CRITICAL' as BlacklistSeverity,
  reason: '',
})

function actionTagType(action: string): 'danger' | 'warning' | 'info' {
  if (action === 'BLOCK') return 'danger'
  if (action === 'MANUAL_REVIEW') return 'warning'
  return 'info'
}

function decisionTagType(decision: string): 'success' | 'warning' | 'danger' {
  if (decision === 'ALLOW') return 'success'
  if (decision === 'MANUAL_REVIEW') return 'warning'
  return 'danger'
}

function formatHighRiskCountries(config: Record<string, unknown>): string {
  const arr = config?.high_risk_countries
  if (Array.isArray(arr) && arr.length > 0) {
    return arr.join(', ')
  }
  return '默认跨币种监控'
}

async function loadRules(): Promise<void> {
  loadingRules.value = true
  rulesError.value = ''
  try {
    rules.value = await listRiskRulesApi(activeOnly.value)
  } catch (err) {
    rulesError.value = extractErrorMessage(err, '加载风控规则失败')
  } finally {
    loadingRules.value = false
  }
}

async function loadBlacklist(): Promise<void> {
  loadingBlacklist.value = true
  blacklistError.value = ''
  try {
    blacklist.value = await listBlacklistEntriesApi()
  } catch (err) {
    blacklistError.value = extractErrorMessage(err, '加载反欺诈黑名单失败')
  } finally {
    loadingBlacklist.value = false
  }
}

async function loadEvaluations(): Promise<void> {
  loadingEvals.value = true
  try {
    evaluations.value = await listTransactionEvaluationsApi({
      customer_code: evalFilters.customer_code.trim() || undefined,
      decision: evalFilters.decision || undefined,
      limit: 100,
    })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载交易评估历史失败'))
  } finally {
    loadingEvals.value = false
  }
}

function openRuleDialog(): void {
  ruleForm.rule_code = ''
  ruleForm.name = ''
  ruleForm.rule_type = 'SINGLE_TXN_LIMIT'
  ruleForm.currency = 'CNY'
  ruleForm.threshold_amount = ''
  ruleForm.window_seconds = 300
  ruleForm.max_count_in_window = 5
  ruleForm.high_risk_countries = 'KP,IR,SY'
  ruleForm.score_weight = '55.00'
  ruleForm.action_on_hit = 'MANUAL_REVIEW'
  ruleForm.activate = true
  ruleDialogVisible.value = true
}

async function submitRule(): Promise<void> {
  if (!ruleForm.rule_code.trim() || !ruleForm.name.trim()) {
    ElMessage.warning('请填写规则编码和规则名称')
    return
  }
  const config: Record<string, unknown> = {}
  if (ruleForm.rule_type === 'SINGLE_TXN_LIMIT') {
    if (!isValidDecimalInput(ruleForm.threshold_amount)) {
      ElMessage.warning('单笔限额规则须填写大于 0 的 Decimal 阈值金额')
      return
    }
  }
  if (ruleForm.rule_type === 'CROSS_CURRENCY_COUNTERPARTY') {
    const countries = ruleForm.high_risk_countries
      .split(',')
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean)
    if (countries.length > 0) {
      config.high_risk_countries = countries
    }
  }

  savingRule.value = true
  try {
    await createRiskRuleApi({
      rule_code: ruleForm.rule_code.trim().toUpperCase(),
      name: ruleForm.name.trim(),
      rule_type: ruleForm.rule_type,
      currency: ruleForm.rule_type === 'SINGLE_TXN_LIMIT' ? ruleForm.currency : null,
      threshold_amount: ruleForm.rule_type === 'SINGLE_TXN_LIMIT' ? ruleForm.threshold_amount.trim() : null,
      window_seconds: ruleForm.rule_type === 'VELOCITY_WINDOW' ? ruleForm.window_seconds : null,
      max_count_in_window: ruleForm.rule_type === 'VELOCITY_WINDOW' ? ruleForm.max_count_in_window : null,
      score_weight: ruleForm.score_weight.trim() || '35.00',
      action_on_hit: ruleForm.action_on_hit,
      config,
      activate: ruleForm.activate,
    })
    ElMessage.success('风控规则已发布')
    ruleDialogVisible.value = false
    await loadRules()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '发布风控规则失败'))
  } finally {
    savingRule.value = false
  }
}

function openBlacklistDialog(): void {
  blacklistForm.entity_type = 'COUNTERPARTY'
  blacklistForm.entity_value = ''
  blacklistForm.severity = 'CRITICAL'
  blacklistForm.reason = ''
  blacklistDialogVisible.value = true
}

async function submitBlacklist(): Promise<void> {
  if (!blacklistForm.entity_value.trim() || blacklistForm.reason.trim().length < 2) {
    ElMessage.warning('请填写实体值和拉黑原因')
    return
  }
  savingBlacklist.value = true
  try {
    await createBlacklistEntryApi({
      entity_type: blacklistForm.entity_type,
      entity_value: blacklistForm.entity_value.trim(),
      severity: blacklistForm.severity,
      reason: blacklistForm.reason.trim(),
    })
    ElMessage.success('已添加反欺诈黑名单条目')
    blacklistDialogVisible.value = false
    await loadBlacklist()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '添加黑名单失败'))
  } finally {
    savingBlacklist.value = false
  }
}

async function submitEvaluation(): Promise<void> {
  if (!evalForm.transaction_ref.trim() || !evalForm.customer_code.trim() || !evalForm.counterparty_code.trim()) {
    ElMessage.warning('请填写交易流水号、客户编码与交易对手方')
    return
  }
  if (!isValidDecimalInput(evalForm.amount)) {
    ElMessage.warning('请输入合法的大于 0 的交易金额')
    return
  }
  evaluating.value = true
  try {
    const res = await evaluateTransactionApi({
      transaction_ref: evalForm.transaction_ref.trim(),
      customer_code: evalForm.customer_code.trim().toUpperCase(),
      counterparty_code: evalForm.counterparty_code.trim(),
      counterparty_country: evalForm.counterparty_country.trim().toUpperCase() || 'CN',
      currency: evalForm.currency,
      amount: evalForm.amount.trim(),
      channel: evalForm.channel,
      account_no: evalForm.account_no.trim(),
      idempotency_key: evalForm.idempotency_key.trim() || undefined,
    })
    latestEval.value = res
    ElMessage.success(`评估完成：${res.decision}（风险分 ${res.risk_score}）`)
    await loadEvaluations()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '实时交易风控评估失败'))
  } finally {
    evaluating.value = false
  }
}

onMounted(() => {
  void Promise.all([loadRules(), loadBlacklist(), loadEvaluations()])
})
</script>
