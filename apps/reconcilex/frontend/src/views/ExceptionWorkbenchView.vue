<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AiEvidencePanel from '@/components/AiEvidencePanel.vue'
import AppLayout from '@/components/AppLayout.vue'
import ApprovalTimeline from '@/components/ApprovalTimeline.vue'
import DiffCompareDrawer from '@/components/DiffCompareDrawer.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import MoneyText from '@/components/MoneyText.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import SlideDrawer from '@/components/SlideDrawer.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  getExceptionDetailApi,
  listBatchResolutionsApi,
  listClusterAiAnalysesApi,
  listExceptionsApi,
  proposeBatchResolutionApi,
  proposeResolutionApi,
  reverifyBatchResolutionApi,
  reverifyExceptionApi,
  triggerAiAnalysisApi,
  triggerClusterAiAnalysisApi,
} from '@/api/exceptions'
import { computeJobClustersApi, listJobClustersApi, listJobsApi } from '@/api/reconciliation'
import { useAuthStore } from '@/stores/auth'
import type {
  AiAnalysisRun,
  BatchResolution,
  ExceptionCluster,
  ExceptionDetail,
  ReconciliationException,
  ReconciliationJob,
} from '@/types/api'
import {
  absMoneyString,
  compareMoneyStrings,
  extractApiError,
  formatDateTime,
  formatShortId,
  getActionTypeMeta,
  getExceptionStatusMeta,
  getExceptionTypeMeta,
  getResolutionStatusMeta,
  getRiskLevelMeta,
  getRiskPatternMeta,
  getSeverityMeta,
} from '@/utils/formatters'

const auth = useAuthStore()
const route = useRoute()

const activeMode = ref<'single' | 'cluster'>('single')
const jobs = ref<ReconciliationJob[]>([])
const jobMap = computed(() => {
  const m: Record<string, ReconciliationJob> = {}
  for (const j of jobs.value) m[j.id] = j
  return m
})
const canReverify = computed(() => auth.hasPermission('recon_job:run'))

function riskPatternOf(ex: ReconciliationException): string | null {
  const rp = ex.diff_detail?.risk_pattern
  return typeof rp === 'string' && rp ? rp : null
}

// Single mode state
const items = ref<ReconciliationException[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const jobFilter = ref('')
const statusFilter = ref('')
const typeFilter = ref('')
const severityFilter = ref('')
const businessKeyFilter = ref('')
const listLoading = ref(false)

// Detail Drawer
const detailDrawerOpen = ref(false)
const detail = ref<ExceptionDetail | null>(null)
const detailLoading = ref(false)
const aiRunning = ref(false)
const submittingRes = ref(false)

const errorMsg = ref('')
const successMsg = ref('')

const resForm = reactive({
  action_type: 'WRITE_OFF_FEE',
  adjustment_amount: '0.0000',
  reason: '',
  attachment: '',
  ai_analysis_id: null as string | null,
})

const MONETARY_ACTIONS = new Set(['WRITE_OFF_FEE', 'MANUAL_ADJUSTMENT'])
const HIGH_RISK_ACTIONS = new Set(['TRIGGER_ERP_SYNC'])

watch(
  () => resForm.action_type,
  (act) => {
    if (!MONETARY_ACTIONS.has(act)) {
      resForm.adjustment_amount = '0.0000'
    } else if (detail.value && resForm.adjustment_amount === '0.0000') {
      resForm.adjustment_amount = detail.value.exception.diff_amount
    }
  }
)

let aiPollTimer: number | null = null
let clusterAiPollTimer: number | null = null
function stopAiPolling() {
  if (aiPollTimer !== null) {
    window.clearInterval(aiPollTimer)
    aiPollTimer = null
  }
}
function stopClusterAiPolling() {
  if (clusterAiPollTimer !== null) {
    window.clearInterval(clusterAiPollTimer)
    clusterAiPollTimer = null
  }
}
onUnmounted(() => {
  stopAiPolling()
  stopClusterAiPolling()
})

// Cluster mode state
const selectedJobId = ref('')
const clusters = ref<ExceptionCluster[]>([])
const batchResolutions = ref<BatchResolution[]>([])
const clusterLoading = ref(false)
const clusterAiRunningId = ref<string | null>(null)
const activeCluster = ref<ExceptionCluster | null>(null)
const batchModalOpen = ref(false)
const batchSubmitting = ref(false)
const lastBatchResolution = ref<BatchResolution | null>(null)

const batchForm = reactive({
  action_type: 'WRITE_OFF_FEE',
  adjustment_mode: 'MATCH_EXCEPTION_DIFF' as 'MATCH_EXCEPTION_DIFF' | 'ZERO_NON_MONETARY',
  reason: '',
  attachment: '',
  ai_cluster_run_id: null as string | null,
})

watch(
  () => batchForm.action_type,
  (act) => {
    batchForm.adjustment_mode = MONETARY_ACTIONS.has(act)
      ? 'MATCH_EXCEPTION_DIFF'
      : 'ZERO_NON_MONETARY'
  }
)

const lowThreshold = computed(() => auth.profile?.approval_policy?.low_risk_threshold || '10000.0000')
const highThreshold = computed(() => auth.profile?.approval_policy?.high_risk_threshold || '50000.0000')

const singleRiskPreview = computed(() => {
  const amt = absMoneyString(resForm.adjustment_amount || '0')
  if (HIGH_RISK_ACTIONS.has(resForm.action_type)) {
    return {
      level: 'HIGH',
      text: '高危敏感操作（补推 ERP 履约）：无论金额大小均强制 L1 + L2 双人异人复核，且必传凭证',
      tone: 'red' as const,
      needsVoucher: true,
    }
  }
  if (compareMoneyStrings(amt, highThreshold.value) > 0) {
    return {
      level: 'HIGH',
      text: `高风险（超过 ¥${Number(highThreshold.value).toLocaleString()}）：需 L1 + L2 双人异人复核，且必须填写凭证附件`,
      tone: 'red' as const,
      needsVoucher: true,
    }
  }
  if (compareMoneyStrings(amt, lowThreshold.value) > 0) {
    return {
      level: 'MEDIUM',
      text: `中风险（超过 ¥${Number(lowThreshold.value).toLocaleString()}）：需 L1 初审，且必须填写佐证凭证`,
      tone: 'amber' as const,
      needsVoucher: true,
    }
  }
  return {
    level: 'LOW',
    text: `低风险（≤ ¥${Number(lowThreshold.value).toLocaleString()}）：L1 审批通过即可进入复核`,
    tone: 'green' as const,
    needsVoucher: false,
  }
})

const clusterRiskPreview = computed(() => {
  if (!activeCluster.value) return null
  if (HIGH_RISK_ACTIONS.has(batchForm.action_type)) {
    return {
      text: '高危敏感批量动作（补推 ERP）：强制 L1 + L2 双人异人复核且必传凭证',
      tone: 'red' as const,
    }
  }
  const amt =
    batchForm.adjustment_mode === 'ZERO_NON_MONETARY'
      ? '0.0000'
      : absMoneyString(activeCluster.value.total_abs_diff_amount)
  if (compareMoneyStrings(amt, highThreshold.value) > 0) {
    return {
      text: `累计批量总额超过 ¥${Number(highThreshold.value).toLocaleString()}，自动升级 L1 + L2 双人复核且必传凭证`,
      tone: 'red' as const,
    }
  }
  if (compareMoneyStrings(amt, lowThreshold.value) > 0) {
    return {
      text: `累计批量总额超过 ¥${Number(lowThreshold.value).toLocaleString()}，需 L1 初审且必传佐证凭证`,
      tone: 'amber' as const,
    }
  }
  return {
    text: '累计金额在低风险范围内，L1 审批后即可一键批量复核',
    tone: 'green' as const,
  }
})

async function loadList() {
  listLoading.value = true
  errorMsg.value = ''
  try {
    const res = await listExceptionsApi({
      job_id: jobFilter.value || undefined,
      status: statusFilter.value || undefined,
      exception_type: typeFilter.value || undefined,
      severity: severityFilter.value || undefined,
      business_key: businessKeyFilter.value.trim() || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    items.value = res.items
    total.value = res.total
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载异常列表失败')
  } finally {
    listLoading.value = false
  }
}

async function openDetail(ex: ReconciliationException) {
  errorMsg.value = ''
  successMsg.value = ''
  detailDrawerOpen.value = true
  detailLoading.value = true
  try {
    detail.value = await getExceptionDetailApi(ex.id)
    resForm.adjustment_amount = ex.diff_amount
    resForm.reason = ''
    resForm.attachment = ''
    resForm.ai_analysis_id = null
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载异常详情失败')
  } finally {
    detailLoading.value = false
  }
}

async function runAi() {
  if (!detail.value) return
  stopAiPolling()
  const excId = detail.value.exception.id
  const prevCount = detail.value.ai_analyses.length
  aiRunning.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await triggerAiAnalysisApi(excId)
    detail.value = await getExceptionDetailApi(excId)
    if (detail.value.ai_analyses.length > prevCount) {
      successMsg.value = 'AI 只读取证归因已完成，已生成结构化证据链与处置草案'
      aiRunning.value = false
      await loadList()
      return
    }
    // Async Celery worker queued (HTTP 202 / background) — poll automatically
    successMsg.value = 'AI 归因任务已入队，正在后台只读取证分析（完成后将自动刷新）...'
    let attempts = 0
    aiPollTimer = window.setInterval(async () => {
      attempts += 1
      try {
        const refreshed = await getExceptionDetailApi(excId)
        if (detail.value?.exception.id === excId) {
          detail.value = refreshed
        }
        if (refreshed.ai_analyses.length > prevCount || attempts >= 15) {
          stopAiPolling()
          aiRunning.value = false
          if (refreshed.ai_analyses.length > prevCount) {
            successMsg.value = 'AI 只读取证归因已完成，已生成结构化证据链与处置草案'
            await loadList()
          }
        }
      } catch {
        if (attempts >= 15) {
          stopAiPolling()
          aiRunning.value = false
        }
      }
    }, 2000)
  } catch (err) {
    errorMsg.value = extractApiError(err, 'AI 归因执行失败')
    aiRunning.value = false
  }
}

function adoptSuggestion(act: AiAnalysisRun['suggested_actions'][number], analysisId: string) {
  resForm.action_type = act.action_type
  resForm.adjustment_amount = act.adjustment_amount
  resForm.reason = `[采纳 AI 建议] ${act.rationale}`
  resForm.ai_analysis_id = analysisId
}

async function submitResolution() {
  if (!detail.value) return
  submittingRes.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await proposeResolutionApi(detail.value.exception.id, {
      action_type: resForm.action_type,
      adjustment_amount: resForm.adjustment_amount.trim(),
      reason: resForm.reason.trim(),
      attachments: resForm.attachment.trim() ? [resForm.attachment.trim()] : [],
      ai_analysis_id: resForm.ai_analysis_id,
    })
    successMsg.value = '处置单已提交并路由至分级审批中心'
    detail.value = await getExceptionDetailApi(detail.value.exception.id)
    await loadList()
  } catch (err) {
    errorMsg.value = extractApiError(err, '提交处置单失败')
  } finally {
    submittingRes.value = false
  }
}

async function runReverify() {
  if (!detail.value) return
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const run = await reverifyExceptionApi(detail.value.exception.id)
    successMsg.value = `复核结果：${run.verify_result === 'PASSED' ? '通过（已自动平账闭环）' : '未通过'}，复核后差额 ¥${run.after_diff_amount}`
    detail.value = await getExceptionDetailApi(detail.value.exception.id)
    await loadList()
  } catch (err) {
    errorMsg.value = extractApiError(err, '单笔复核失败')
  }
}

// Cluster functions
async function loadJobsAndClusters() {
  try {
    jobs.value = await listJobsApi()
    if (!selectedJobId.value && jobs.value.length > 0) {
      selectedJobId.value = jobFilter.value || jobs.value[0].id
    }
    if (selectedJobId.value) {
      await loadClusters()
    }
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载对账任务列表失败')
  }
}

async function loadClusters() {
  if (!selectedJobId.value) return
  clusterLoading.value = true
  errorMsg.value = ''
  try {
    const [cls, batches] = await Promise.all([
      listJobClustersApi(selectedJobId.value),
      listBatchResolutionsApi({ job_id: selectedJobId.value, limit: 50 }),
    ])
    clusters.value = cls
    batchResolutions.value = batches
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载异常聚类失败')
  } finally {
    clusterLoading.value = false
  }
}

async function recomputeClusters() {
  if (!selectedJobId.value) return
  clusterLoading.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    clusters.value = await computeJobClustersApi(selectedJobId.value)
    successMsg.value = `聚类计算完成，共识别 ${clusters.value.length} 个同类异常集群。`
  } catch (err) {
    errorMsg.value = extractApiError(err, '重新计算异常聚类失败')
  } finally {
    clusterLoading.value = false
  }
}

async function runClusterAi(cluster: ExceptionCluster) {
  stopClusterAiPolling()
  const prevRunId = cluster.latest_ai_run?.id ?? null
  clusterAiRunningId.value = cluster.id
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await triggerClusterAiAnalysisApi(cluster.id)
    const runs = await listClusterAiAnalysesApi(cluster.id)
    if (runs.length > 0 && runs[0].id !== prevRunId) {
      successMsg.value = `聚类「${cluster.cluster_label}」5 样本 AI 归因完成。`
      clusterAiRunningId.value = null
      await loadClusters()
      return
    }
    // Async Celery worker queued (HTTP 202) — poll automatically until finished
    successMsg.value = `聚类「${cluster.cluster_label}」AI 归因任务已入队，完成后将自动刷新...`
    let attempts = 0
    clusterAiPollTimer = window.setInterval(async () => {
      attempts += 1
      try {
        const polled = await listClusterAiAnalysesApi(cluster.id)
        if ((polled.length > 0 && polled[0].id !== prevRunId) || attempts >= 15) {
          stopClusterAiPolling()
          clusterAiRunningId.value = null
          if (polled.length > 0 && polled[0].id !== prevRunId) {
            successMsg.value = `聚类「${cluster.cluster_label}」5 样本 AI 归因已完成。`
            await loadClusters()
          }
        }
      } catch {
        if (attempts >= 15) {
          stopClusterAiPolling()
          clusterAiRunningId.value = null
        }
      }
    }, 2000)
  } catch (err) {
    errorMsg.value = extractApiError(err, '聚类 AI 归因失败')
    clusterAiRunningId.value = null
  }
}

function openBatchModal(cluster: ExceptionCluster) {
  activeCluster.value = cluster
  const firstAction = cluster.latest_ai_run?.suggested_actions?.[0]
  const validActions = new Set([
    'WRITE_OFF_FEE',
    'MANUAL_ADJUSTMENT',
    'MARK_CROSS_PERIOD',
    'IGNORE_DUPLICATE',
    'REQUEST_REIMPORT',
    'TRIGGER_ERP_SYNC',
  ])
  batchForm.action_type =
    firstAction?.action_type && validActions.has(firstAction.action_type)
      ? firstAction.action_type
      : 'WRITE_OFF_FEE'
  batchForm.adjustment_mode =
    firstAction?.adjustment_mode === 'ZERO_NON_MONETARY' || !MONETARY_ACTIONS.has(batchForm.action_type)
      ? 'ZERO_NON_MONETARY'
      : 'MATCH_EXCEPTION_DIFF'
  batchForm.reason = firstAction?.rationale
    ? `[批量采纳聚类 AI 归因] ${firstAction.rationale}`
    : `对同类聚类「${cluster.cluster_label}」发起统一批量处置`
  batchForm.attachment = ''
  batchForm.ai_cluster_run_id = cluster.latest_ai_run?.id ?? null
  batchModalOpen.value = true
}

async function submitBatchResolution() {
  if (!activeCluster.value || !selectedJobId.value) return
  batchSubmitting.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const res = await proposeBatchResolutionApi({
      job_id: selectedJobId.value,
      cluster_id: activeCluster.value.id,
      ai_cluster_run_id: batchForm.ai_cluster_run_id,
      exception_ids: activeCluster.value.open_exception_ids,
      action_type: batchForm.action_type,
      adjustment_mode: batchForm.adjustment_mode,
      reason: batchForm.reason.trim(),
      attachments: batchForm.attachment.trim() ? [batchForm.attachment.trim()] : [],
    })
    lastBatchResolution.value = res
    batchModalOpen.value = false
    successMsg.value = `批量处置单已提交：共 ${res.item_count} 笔，累计金额 ¥${res.total_abs_diff_amount}，风险等级 ${getRiskLevelMeta(res.risk_level).label}。`
    await loadClusters()
    await loadList()
  } catch (err) {
    errorMsg.value = extractApiError(err, '提交批量处置单失败')
  } finally {
    batchSubmitting.value = false
  }
}

async function reverifyBatch(batchId: string) {
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const res = await reverifyBatchResolutionApi(batchId)
    lastBatchResolution.value = res
    successMsg.value = `批量复核已完成，最新状态：${res.status}`
    await loadClusters()
    await loadList()
  } catch (err) {
    errorMsg.value = extractApiError(err, '批量复核失败')
  }
}

onMounted(async () => {
  const qJob = route.query.job_id
  if (typeof qJob === 'string' && qJob) {
    jobFilter.value = qJob
    selectedJobId.value = qJob
  }
  await Promise.all([loadList(), loadJobsAndClusters()])
})
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">异常与 AI 归因工作台</h1>
        <p class="page-desc">
          支持单笔三方流水分栏核查、LangGraph 只读取证归因，以及同类异常聚类 5 样本归因与一键批量处置。
        </p>
      </div>
      <div class="page-actions">
        <div class="tab-bar">
          <button
            type="button"
            class="tab-btn"
            :class="{ active: activeMode === 'single' }"
            @click="activeMode = 'single'"
          >
            单笔明细排查 ({{ total }})
          </button>
          <button
            type="button"
            class="tab-btn"
            :class="{ active: activeMode === 'cluster' }"
            @click="activeMode = 'cluster'; loadClusters()"
          >
            同类聚类批量处置
          </button>
        </div>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <!-- Single Exception Mode -->
    <section v-if="activeMode === 'single'" class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select
            v-model="jobFilter"
            class="select select-sm"
            style="width: 240px"
            @change="page = 1; loadList()"
          >
            <option value="">全部对账任务</option>
            <option v-for="j in jobs" :key="j.id" :value="j.id">
              {{ j.rule_snapshot?.name || formatShortId(j.id) }} ({{ j.biz_date_start }})
            </option>
          </select>
          <select
            v-model="statusFilter"
            class="select select-sm"
            style="width: 145px"
            @change="page = 1; loadList()"
          >
            <option value="">全部状态</option>
            <option value="OPEN">待排查</option>
            <option value="AI_ANALYZED">AI 已归因</option>
            <option value="PENDING_APPROVAL">审批中</option>
            <option value="PENDING_REVERIFY">已批待复核</option>
            <option value="CARRIED_OVER">已转跨期挂账</option>
            <option value="CLOSED_VERIFIED">复核平账</option>
            <option value="REJECTED">审批驳回</option>
          </select>
          <select
            v-model="typeFilter"
            class="select select-sm"
            style="width: 145px"
            @change="page = 1; loadList()"
          >
            <option value="">全部异常类型</option>
            <option value="AMOUNT_DIFF">金额差异</option>
            <option value="MISSING_LEFT">基准侧缺失</option>
            <option value="MISSING_RIGHT">核对侧缺失</option>
            <option value="MISSING_THIRD">ERP 侧缺失</option>
            <option value="STATUS_DIFF">状态冲突</option>
            <option value="DUPLICATE_DATA">重复数据冲突</option>
            <option value="CROSS_PERIOD">跨期在途</option>
            <option value="THREE_WAY_MISMATCH">三方高危冲突</option>
            <option value="AMBIGUOUS_MATCH">疑似待确认匹配</option>
          </select>
          <select
            v-model="severityFilter"
            class="select select-sm"
            style="width: 120px"
            @change="page = 1; loadList()"
          >
            <option value="">全部严重度</option>
            <option value="CRITICAL">紧急</option>
            <option value="HIGH">高危</option>
            <option value="MEDIUM">中危</option>
            <option value="LOW">低危</option>
          </select>
          <input
            v-model="businessKeyFilter"
            class="input input-sm"
            style="width: 200px"
            placeholder="搜索业务单号..."
            @keyup.enter="page = 1; loadList()"
          />
          <button class="btn btn-outline btn-sm" @click="page = 1; loadList()">筛选</button>
        </div>
      </div>

      <div class="table-wrap">
        <table class="table table-clickable">
          <thead>
            <tr>
              <th style="min-width: 155px">业务单号</th>
              <th>异常类型</th>
              <th>严重度</th>
              <th class="col-num">基准额</th>
              <th class="col-num">对端额</th>
              <th class="col-num">差异金额</th>
              <th>闭环状态</th>
              <th>发现时间</th>
              <th style="width: 102px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="ex in items" :key="ex.id" @click="openDetail(ex)">
              <td>
                <div class="cell-primary mono col-nowrap">{{ ex.primary_business_key }}</div>
                <div v-if="!jobFilter && jobMap[ex.job_id]" class="cell-sub muted cell-truncate" style="max-width: 175px">
                  {{ jobMap[ex.job_id].rule_snapshot?.name || formatShortId(ex.job_id) }} · {{ jobMap[ex.job_id].biz_date_start.slice(5) }}
                </div>
              </td>
              <td>
                <div style="display: flex; flex-direction: column; align-items: flex-start; gap: 3px">
                  <StatusBadge :meta="getExceptionTypeMeta(ex.exception_type)" />
                  <StatusBadge v-if="riskPatternOf(ex)" :meta="getRiskPatternMeta(riskPatternOf(ex))" />
                </div>
              </td>
              <td><StatusBadge :meta="getSeverityMeta(ex.severity)" /></td>
              <td class="col-num col-nowrap"><MoneyText :amount="ex.expected_amount" tone="neutral" /></td>
              <td class="col-num col-nowrap"><MoneyText :amount="ex.actual_amount" tone="neutral" /></td>
              <td class="col-num col-nowrap"><MoneyText :amount="ex.diff_amount" tone="danger" /></td>
              <td><StatusBadge :meta="getExceptionStatusMeta(ex.status)" dot /></td>
              <td class="col-nowrap muted">{{ formatDateTime(ex.created_at).slice(0, 16) }}</td>
              <td class="col-nowrap" @click.stop>
                <button class="btn btn-outline btn-sm" @click="openDetail(ex)">排查 / AI</button>
              </td>
            </tr>
            <tr v-if="!listLoading && items.length === 0">
              <td colspan="9" class="empty-state">
                <div class="empty-state-title">暂无匹配的异常记录</div>
                <div class="empty-state-desc">请调整筛选条件，或前往「对账任务」执行新的自动对账。</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar
        :total="total"
        :page="page"
        :page-size="pageSize"
        @update:page="(p) => { page = p; loadList() }"
        @update:page-size="(s) => { pageSize = s; page = 1; loadList() }"
      />
    </section>

    <!-- Cluster Batch Mode -->
    <div v-else class="stack-lg">
      <section class="card">
        <div class="toolbar" style="padding: 0; border: none; background: transparent">
          <div class="toolbar-group">
            <label class="field-label" style="margin: 0">选择对账任务：</label>
            <select
              v-model="selectedJobId"
              class="select select-sm"
              style="width: 340px"
              @change="loadClusters"
            >
              <option v-for="j in jobs" :key="j.id" :value="j.id">
                {{ j.rule_snapshot?.name || formatShortId(j.id) }} · {{ j.biz_date_start }}（待处理 {{ j.unresolved_exception_count }} 笔）
              </option>
            </select>
            <button class="btn btn-primary btn-sm" :disabled="clusterLoading || !selectedJobId" @click="recomputeClusters">
              {{ clusterLoading ? '正在聚类计算...' : '重新计算同类异常聚类' }}
            </button>
          </div>
          <span class="muted" style="font-size: 12.5px">
            风控规则：批量处置按<strong>累计绝对差额之和</strong>计算审批风险等级，杜绝拆单规避双人复核。
          </span>
        </div>
      </section>

      <div v-if="lastBatchResolution && batchResolutions.length === 0" class="alert-info">
        <div>
          最近提交的批量处置单 <code>{{ formatShortId(lastBatchResolution.id) }}</code>：
          状态 <strong>{{ getResolutionStatusMeta(lastBatchResolution.status).label }}</strong> · 覆盖 {{ lastBatchResolution.item_count }} 笔 ·
          累计 <MoneyText :amount="lastBatchResolution.total_abs_diff_amount" tone="danger" />
        </div>
        <button
          v-if="lastBatchResolution.status === 'APPROVED' && canReverify"
          class="btn btn-primary btn-sm"
          @click="reverifyBatch(lastBatchResolution.id)"
        >
          执行批量复核平账
        </button>
      </div>

      <!-- Persisted Batch Resolutions Ledger (always recoverable across page reloads & approvals) -->
      <section v-if="batchResolutions.length > 0" class="card">
        <div class="card-header" style="margin-bottom: 12px">
          <div>
            <h2 class="card-title">当前任务批量处置单进度（{{ batchResolutions.length }} 单）</h2>
            <div class="card-subtitle">已审批通过（APPROVED）的批量单可直接在此触发批量复核平账闭环</div>
          </div>
        </div>
        <div class="stack-md">
          <div v-for="br in batchResolutions" :key="br.id" class="history-card">
            <div class="history-top">
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                <code class="mono">{{ formatShortId(br.id) }}</code>
                <StatusBadge :meta="getActionTypeMeta(br.action_type)" />
                <StatusBadge :meta="getRiskLevelMeta(br.risk_level)" />
                <StatusBadge :meta="getResolutionStatusMeta(br.status)" dot />
                <span class="badge badge-gray">{{ br.item_count }} 笔</span>
                <span>累计 <MoneyText :amount="br.total_abs_diff_amount" tone="danger" /></span>
              </div>
              <div style="display: flex; align-items: center; gap: 8px">
                <span class="muted" style="font-size: 12px">{{ formatDateTime(br.created_at) }}</span>
                <button
                  v-if="br.status === 'APPROVED' && canReverify"
                  class="btn btn-success btn-sm"
                  @click="reverifyBatch(br.id)"
                >
                  执行批量复核平账
                </button>
              </div>
            </div>
            <div class="history-reason">{{ br.reason }}</div>
            <ApprovalTimeline
              :required-levels="br.required_approval_levels"
              :current-level="br.current_approval_level"
              :status="br.status"
              :approvals="br.approvals"
            />
          </div>
        </div>
      </section>

      <div v-if="clusters.length === 0" class="card">
        <div class="empty-state">
          <div class="empty-state-title">当前任务暂无待处理异常聚类</div>
          <div class="empty-state-desc">点击上方「重新计算同类异常聚类」可基于异常类型、差额方向与系统特征自动聚合。</div>
        </div>
      </div>

      <div v-for="c in clusters" :key="c.id" class="card">
        <div class="cluster-head">
          <div>
            <div class="cluster-title-row">
              <strong style="font-size: 15px">{{ c.cluster_label }}</strong>
              <StatusBadge :meta="getExceptionTypeMeta(c.exception_type)" />
              <StatusBadge :meta="getSeverityMeta(c.severity)" />
              <span class="badge badge-gray">{{ c.system_pattern }}</span>
            </div>
            <div class="cell-sub" style="margin-top: 6px">
              聚类成员：<strong>{{ c.member_count }} 笔</strong>（待处理
              <strong :style="{ color: c.open_member_count > 0 ? '#dc2626' : '#059669' }">{{ c.open_member_count }}</strong> 笔）·
              累计绝对差额：<MoneyText :amount="c.total_abs_diff_amount" /> ·
              净差额：<MoneyText :amount="c.net_diff_amount" />
            </div>
          </div>

          <div class="row-actions">
            <button
              v-if="auth.hasPermission('exception:ai_analyze')"
              class="btn btn-outline btn-sm"
              :disabled="clusterAiRunningId === c.id"
              @click="runClusterAi(c)"
            >
              {{ clusterAiRunningId === c.id ? 'AI 归因中...' : '5 样本 AI 聚类归因' }}
            </button>
            <button
              v-if="auth.hasPermission('resolution:propose') && c.open_member_count > 0"
              class="btn btn-primary btn-sm"
              @click="openBatchModal(c)"
            >
              批量发起处置 ({{ c.open_member_count }} 笔)
            </button>
          </div>
        </div>

        <div v-if="c.latest_ai_run" class="cluster-ai-box">
          <div class="cluster-ai-top">
            <div>
              <span class="badge badge-purple">AI 聚类结论</span>
              <strong style="margin-left: 8px">{{ c.latest_ai_run.root_cause_category || '已分析' }}</strong>
              <span class="muted" style="margin-left: 8px; font-size: 12px">
                采样 {{ c.latest_ai_run.sampled_exception_ids.length }} / {{ c.latest_ai_run.target_exception_count }} 笔 ·
                置信度 {{ c.latest_ai_run.confidence_score || '-' }}
              </span>
            </div>
            <span class="badge" :class="c.latest_ai_run.guardrail_report?.passed ? 'badge-green' : 'badge-red'">
              {{ c.latest_ai_run.guardrail_report?.passed ? '安全护栏通过' : '护栏拦截' }}
            </span>
          </div>
          <p class="cluster-ai-summary">{{ c.latest_ai_run.root_cause_summary }}</p>
        </div>
      </div>
    </div>

    <!-- Single Exception Detail SlideDrawer -->
    <SlideDrawer
      :open="detailDrawerOpen"
      :title="detail ? `异常排查 · ${detail.exception.primary_business_key}` : '异常详情'"
      :subtitle="
        detail
          ? `${getExceptionTypeMeta(detail.exception.exception_type).label} · 当前状态：${getExceptionStatusMeta(detail.exception.status).label}`
          : ''
      "
      width="880px"
      @close="detailDrawerOpen = false"
    >
      <template v-if="detail" #header-actions>
        <button
          v-if="auth.hasPermission('exception:ai_analyze')"
          class="btn btn-primary btn-sm"
          :disabled="aiRunning"
          @click="runAi"
        >
          {{ aiRunning ? 'AI 分析中...' : '触发 AI 归因' }}
        </button>
        <button
          v-if="(detail.exception.status === 'PENDING_REVERIFY' || detail.exception.status === 'APPROVED') && canReverify"
          class="btn btn-success btn-sm"
          @click="runReverify"
        >
          执行复核平账
        </button>
      </template>

      <div v-if="detailLoading" class="empty-state">正在加载三方流水证据与历史处置记录...</div>

      <div v-else-if="detail" class="stack-lg">
        <!-- Key metrics strip inside drawer -->
        <div class="drawer-kpi">
          <div class="dk-item">
            <span class="muted">左侧基准额</span>
            <strong><MoneyText :amount="detail.exception.expected_amount" tone="neutral" /></strong>
          </div>
          <div class="dk-item">
            <span class="muted">右侧核对额</span>
            <strong><MoneyText :amount="detail.exception.actual_amount" tone="neutral" /></strong>
          </div>
          <div class="dk-item">
            <span class="muted">净差异金额</span>
            <strong><MoneyText :amount="detail.exception.diff_amount" tone="danger" /></strong>
          </div>
          <div class="dk-item">
            <span class="muted">状态 / 严重度</span>
            <div style="display: flex; gap: 6px; margin-top: 2px; flex-wrap: wrap">
              <StatusBadge :meta="getExceptionStatusMeta(detail.exception.status)" />
              <StatusBadge :meta="getSeverityMeta(detail.exception.severity)" />
              <StatusBadge v-if="riskPatternOf(detail.exception)" :meta="getRiskPatternMeta(riskPatternOf(detail.exception))" />
            </div>
          </div>
        </div>

        <!-- 3-Way Diff -->
        <section>
          <div class="drawer-sec-title">1. 三方标准化流水明细对照</div>
          <DiffCompareDrawer
            :left="detail.transactions.left"
            :right="detail.transactions.right"
            :third="detail.transactions.third"
            :show-third="detail.exception.exception_type === 'THREE_WAY_MISMATCH' || detail.exception.exception_type === 'MISSING_THIRD'"
          />
        </section>

        <!-- AI Analyses -->
        <section>
          <div class="drawer-sec-title">2. LangGraph AI 只读取证归因（{{ detail.ai_analyses.length }} 次记录）</div>
          <div v-if="detail.ai_analyses.length === 0" class="muted" style="font-size: 13px">
            尚未执行 AI 归因；点击右上角「触发 AI 归因」自动检索关联流水、手续费规则与历史相似案例。
          </div>
          <AiEvidencePanel
            v-for="ai in detail.ai_analyses"
            :key="ai.id"
            :analysis="ai"
            @adopt="(act) => adoptSuggestion(act, ai.id)"
          />
        </section>

        <!-- Single-item Reverify Callout (RX06) -->
        <section
          v-if="detail.exception.status === 'PENDING_REVERIFY' || detail.exception.status === 'APPROVED'"
          class="propose-box"
        >
          <div class="drawer-sec-title">3. 审批已通过，待执行单笔复核平账</div>
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap">
            <span class="muted" style="font-size: 13px">
              该异常处置单已完成分级审批；点击右侧按钮触发确定性复核引擎校验差额并闭环（重导/ERP 补推需等待新流水到账）。
            </span>
            <button
              v-if="canReverify"
              class="btn btn-success btn-sm"
              @click="runReverify"
            >
              执行单笔复核平账
            </button>
          </div>
        </section>

        <!-- Propose Resolution (strictly limited to OPEN / AI_ANALYZED / REJECTED) -->
        <section
          v-if="['OPEN', 'AI_ANALYZED', 'REJECTED'].includes(detail.exception.status)"
          class="propose-box"
        >
          <div class="drawer-sec-title">3. 提交人工处置单（经分级审批后生效）</div>
          <div v-if="!auth.hasPermission('resolution:propose')" class="alert-info" style="margin-bottom: 0">
            当前账号角色具备异常排查与 AI 归因权限；依据职责分离（SoD）内控规范，提交资金调账或跨期挂账处置单需具备「对账专员（RECON_OPERATOR）」或「L1 财务初审（FINANCE_APPROVER）」角色。
          </div>
          <template v-else>
            <div :class="`alert-${singleRiskPreview.tone === 'red' ? 'error' : singleRiskPreview.tone === 'amber' ? 'warning' : 'info'}`">
              {{ singleRiskPreview.text }}
            </div>
            <form @submit.prevent="submitResolution">
              <div class="grid-2">
                <div class="form-group">
                  <label class="field-label">处置动作类型 *</label>
                  <select v-model="resForm.action_type" class="select">
                    <option value="WRITE_OFF_FEE">手续费差异核销（资金调账）</option>
                    <option value="MANUAL_ADJUSTMENT">手工财务调账（资金调账）</option>
                    <option value="MARK_CROSS_PERIOD">确认跨期挂账（入池滚存）</option>
                    <option value="IGNORE_DUPLICATE">确认重复流水忽略</option>
                    <option value="REQUEST_REIMPORT">要求源系统重导账单</option>
                    <option value="TRIGGER_ERP_SYNC">授权补推 ERP 履约（高危双复核）</option>
                  </select>
                </div>
                <div class="form-group">
                  <label class="field-label">调整金额（Decimal 字符串）*</label>
                  <input v-model="resForm.adjustment_amount" class="input mono" required />
                </div>
              </div>
              <div class="form-group">
                <label class="field-label">处置说明与财务依据 *</label>
                <textarea v-model="resForm.reason" class="textarea" rows="2" placeholder="请说明差异原因、核查依据及账务处理方式" required />
              </div>
              <div class="form-group">
                <label class="field-label">
                  凭证 / 佐证编号 {{ singleRiskPreview.needsVoucher ? '（中高风险必传 *）' : '（可选）' }}
                </label>
                <input
                  v-model="resForm.attachment"
                  class="input"
                  placeholder="如：VOUCHER-202612-001 或附件 URL"
                  :required="singleRiskPreview.needsVoucher"
                />
              </div>
              <button class="btn btn-primary" type="submit" :disabled="submittingRes">
                {{ submittingRes ? '提交中...' : '提交处置单并送审' }}
              </button>
            </form>
          </template>
        </section>

        <!-- Resolutions & Approvals -->
        <section v-if="detail.resolutions.length > 0">
          <div class="drawer-sec-title">4. 历史处置单与审批链（{{ detail.resolutions.length }} 条）</div>
          <div v-for="r in detail.resolutions" :key="r.id" class="history-card">
            <div class="history-top">
              <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
                <StatusBadge :meta="getActionTypeMeta(r.action_type)" />
                <StatusBadge :meta="getRiskLevelMeta(r.risk_level)" />
                <span>调账额 <MoneyText :amount="r.adjustment_amount" /></span>
              </div>
              <span class="muted" style="font-size: 12px">{{ formatDateTime(r.created_at) }}</span>
            </div>
            <div class="history-reason">{{ r.reason }}</div>
            <ApprovalTimeline
              :required-levels="r.required_approval_levels"
              :current-level="r.current_approval_level"
              :status="r.status"
              :approvals="r.approvals"
            />
          </div>
        </section>
      </div>
    </SlideDrawer>

    <!-- Batch Resolution Modal -->
    <ModalDialog
      :open="batchModalOpen"
      title="提交同类异常批量处置单"
      :subtitle="
        activeCluster
          ? `聚类「${activeCluster.cluster_label}」· 覆盖 ${activeCluster.open_member_count} 笔待处理异常 · 累计 ¥${activeCluster.total_abs_diff_amount}`
          : ''
      "
      width="620px"
      @close="batchModalOpen = false"
    >
      <form id="batch-res-form" @submit.prevent="submitBatchResolution">
        <div v-if="clusterRiskPreview" :class="`alert-${clusterRiskPreview.tone === 'red' ? 'error' : clusterRiskPreview.tone === 'amber' ? 'warning' : 'info'}`">
          {{ clusterRiskPreview.text }}
        </div>
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">批量处置动作 *</label>
            <select v-model="batchForm.action_type" class="select">
              <option value="WRITE_OFF_FEE">手续费差异核销（资金调账）</option>
              <option value="MANUAL_ADJUSTMENT">手工财务调账（资金调账）</option>
              <option value="MARK_CROSS_PERIOD">批量转入跨期挂账池</option>
              <option value="IGNORE_DUPLICATE">批量确认重复流水忽略</option>
              <option value="REQUEST_REIMPORT">批量要求重导账单</option>
              <option value="TRIGGER_ERP_SYNC">批量授权补推 ERP（高危双复核）</option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">金额调整计算模式 *</label>
            <select v-model="batchForm.adjustment_mode" class="select">
              <option value="MATCH_EXCEPTION_DIFF">逐笔按原差额精准调平（含资金调账）</option>
              <option value="ZERO_NON_MONETARY">零金额非资金处置（如跨期挂账/去重）</option>
            </select>
          </div>
        </div>
        <div class="form-group">
          <label class="field-label">批量处置理由 *</label>
          <textarea v-model="batchForm.reason" class="textarea" rows="3" required />
        </div>
        <div class="form-group">
          <label class="field-label">批量佐证凭证编号（中高风险必填）</label>
          <input v-model="batchForm.attachment" class="input" placeholder="如：BATCH-VOUCHER-202612" />
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="batchModalOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="batch-res-form" :disabled="batchSubmitting">
          {{ batchSubmitting ? '正在提交批量单...' : '确认提交批量处置单' }}
        </button>
      </template>
    </ModalDialog>
  </AppLayout>
</template>

<style scoped>
.drawer-kpi {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  padding: 12px 14px;
  background: #f8fafc;
  border: 1px solid var(--border-color);
  border-radius: 9px;
}

.dk-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 12px;
}

.dk-item strong {
  font-size: 15px;
}

.drawer-sec-title {
  font-size: 13.5px;
  font-weight: 700;
  color: var(--text-main);
  margin-bottom: 10px;
}

.propose-box {
  padding: 16px;
  background: #fafbfd;
  border: 1px solid var(--border-color);
  border-radius: 9px;
}

.history-card {
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 12px 14px;
  margin-bottom: 10px;
  background: #ffffff;
}

.history-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.history-reason {
  font-size: 13px;
  color: var(--text-secondary);
  margin: 8px 0;
}

.cluster-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.cluster-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.cluster-ai-box {
  margin-top: 14px;
  padding: 12px 14px;
  background: #f5f3ff;
  border: 1px solid #ddd6fe;
  border-radius: 8px;
}

.cluster-ai-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.cluster-ai-summary {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--text-main);
  line-height: 1.6;
}
</style>
