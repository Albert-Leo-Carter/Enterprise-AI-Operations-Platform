<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import MoneyText from '@/components/MoneyText.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import SlideDrawer from '@/components/SlideDrawer.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { listImportBatchesApi } from '@/api/dataCenter'
import {
  createJobApi,
  downloadExceptionsCsvApi,
  getJobReportApi,
  listJobMatchesApi,
  listJobsApi,
  listRulesApi,
  resumeJobApi,
  reverifyJobApi,
} from '@/api/reconciliation'
import { useAuthStore } from '@/stores/auth'
import type {
  ImportBatch,
  JobSummaryReport,
  ReconciliationJob,
  ReconciliationMatch,
  ReconciliationRule,
} from '@/types/api'
import {
  extractApiError,
  formatDateTime,
  formatShortId,
  getExceptionTypeMeta,
  getJobStatusMeta,
  getMatchRelationMeta,
  getMatchStatusMeta,
  getReconScopeMeta,
  sumMoneyStrings,
} from '@/utils/formatters'

const auth = useAuthStore()
const router = useRouter()
const canExecute = computed(() => auth.hasPermission('recon_job:run'))

const rules = ref<ReconciliationRule[]>([])
const batches = ref<ImportBatch[]>([])
const jobs = ref<ReconciliationJob[]>([])
const loading = ref(false)
const errorMsg = ref('')
const successMsg = ref('')

// Filters
const filterRuleId = ref('')
const filterStatus = ref('')

// Create Job Modal
const createOpen = ref(false)
const running = ref(false)
const today = new Date().toISOString().slice(0, 10)
const form = reactive({
  rule_id: '',
  left_batch_id: '',
  right_batch_id: '',
  third_batch_id: '',
  biz_date_start: today,
  biz_date_end: today,
})

// Match Detail SlideDrawer
const drawerOpen = ref(false)
const selectedJob = ref<ReconciliationJob | null>(null)
const jobReport = ref<JobSummaryReport | null>(null)
const matches = ref<ReconciliationMatch[]>([])
const matchTotal = ref(0)
const matchPage = ref(1)
const matchPageSize = ref(20)
const matchStatusFilter = ref('')
const matchLoading = ref(false)

const selectedRule = computed(() => rules.value.find((r) => r.id === form.rule_id) || null)

const completedBatches = computed(() => batches.value.filter((b) => b.status === 'COMPLETED'))
const leftBatches = computed(() => {
  if (!selectedRule.value) return completedBatches.value
  return completedBatches.value.filter((b) => b.data_source_id === selectedRule.value!.left_source_id)
})
const rightBatches = computed(() => {
  if (!selectedRule.value) return completedBatches.value
  return completedBatches.value.filter((b) => b.data_source_id === selectedRule.value!.right_source_id)
})
const thirdBatches = computed(() => {
  if (!selectedRule.value?.third_source_id) return []
  return completedBatches.value.filter((b) => b.data_source_id === selectedRule.value!.third_source_id)
})

watch(
  () => form.rule_id,
  () => {
    form.left_batch_id = leftBatches.value[0]?.id || ''
    form.right_batch_id = rightBatches.value[0]?.id || ''
    form.third_batch_id = thirdBatches.value[0]?.id || ''
    if (leftBatches.value[0]) {
      form.biz_date_start = leftBatches.value[0].business_date_start
      form.biz_date_end = leftBatches.value[0].business_date_end
    }
  }
)

watch(
  () => form.left_batch_id,
  (id) => {
    const b = completedBatches.value.find((x) => x.id === id)
    if (b) {
      form.biz_date_start = b.business_date_start
      form.biz_date_end = b.business_date_end
    }
  }
)

const filteredJobs = computed(() =>
  jobs.value.filter((j) => {
    if (filterRuleId.value && j.rule_id !== filterRuleId.value) return false
    if (filterStatus.value && j.status !== filterStatus.value) return false
    return true
  })
)

const kpi = computed(() => ({
  total: jobs.value.length,
  matchedAmount: sumMoneyStrings(jobs.value.map((j) => j.matched_amount)),
  carryoverAmount: sumMoneyStrings(jobs.value.map((j) => j.carryover_settled_amount || '0.0000')),
  netDiff: sumMoneyStrings(jobs.value.map((j) => j.net_diff_amount)),
}))

function calcJobRate(j: ReconciliationJob): number {
  const matched = j.matched_count + (j.carryover_settled_count || 0)
  const total = matched + j.exception_count
  return total > 0 ? Math.round((matched / total) * 100) : 0
}

const hasInFlightJobs = computed(() =>
  jobs.value.some((j) => j.status === 'PENDING' || j.status === 'RUNNING')
)

let jobPollTimer: number | null = null
function syncJobPolling() {
  if (hasInFlightJobs.value && jobPollTimer === null) {
    jobPollTimer = window.setInterval(async () => {
      try {
        jobs.value = await listJobsApi()
        if (!hasInFlightJobs.value && jobPollTimer !== null) {
          window.clearInterval(jobPollTimer)
          jobPollTimer = null
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 2500)
  } else if (!hasInFlightJobs.value && jobPollTimer !== null) {
    window.clearInterval(jobPollTimer)
    jobPollTimer = null
  }
}

watch(hasInFlightJobs, syncJobPolling)
onUnmounted(() => {
  if (jobPollTimer !== null) {
    window.clearInterval(jobPollTimer)
    jobPollTimer = null
  }
})

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [r, b, j] = await Promise.all([listRulesApi(), listImportBatchesApi(), listJobsApi()])
    rules.value = r
    batches.value = b
    jobs.value = j
    syncJobPolling()
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载对账任务失败')
  } finally {
    loading.value = false
  }
}

function openCreateModal() {
  errorMsg.value = ''
  form.rule_id = rules.value[0]?.id || ''
  createOpen.value = true
}

async function submitJob() {
  if (!form.rule_id || !form.left_batch_id || !form.right_batch_id) {
    errorMsg.value = '请选择对账规则及左右侧导入批次'
    return
  }
  running.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const input_batch_ids: Record<string, string[]> = {
      left: [form.left_batch_id],
      right: [form.right_batch_id],
    }
    if (selectedRule.value?.recon_scope === 'THREE_WAY' && form.third_batch_id) {
      input_batch_ids.third = [form.third_batch_id]
    }
    const job = await createJobApi({
      rule_id: form.rule_id,
      biz_date_start: form.biz_date_start,
      biz_date_end: form.biz_date_end,
      input_batch_ids,
    })
    createOpen.value = false
    successMsg.value = `对账任务已创建（状态：${getJobStatusMeta(job.status).label}），匹配 ${job.matched_count} 组，生成异常 ${job.exception_count} 笔。`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '发起对账任务失败')
  } finally {
    running.value = false
  }
}

async function loadMatches() {
  if (!selectedJob.value) return
  matchLoading.value = true
  try {
    const res = await listJobMatchesApi(selectedJob.value.id, {
      match_status: matchStatusFilter.value || undefined,
      page: matchPage.value,
      page_size: matchPageSize.value,
    })
    matches.value = res.items
    matchTotal.value = res.total
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载匹配明细失败')
  } finally {
    matchLoading.value = false
  }
}

async function openMatchDrawer(job: ReconciliationJob) {
  selectedJob.value = job
  jobReport.value = null
  matchPage.value = 1
  matchStatusFilter.value = ''
  drawerOpen.value = true
  await Promise.all([
    loadMatches(),
    getJobReportApi(job.id)
      .then((rep) => {
        jobReport.value = rep
      })
      .catch(() => {
        jobReport.value = null
      }),
  ])
}

async function runReverify(jobId: string) {
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const runs = await reverifyJobApi(jobId)
    successMsg.value = `已完成批量复核，共校验 ${runs.length} 笔已审批处置单。`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '批量复核失败')
  }
}

async function runResume(jobId: string) {
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await resumeJobApi(jobId)
    successMsg.value = '任务已触发断点恢复执行'
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '恢复任务失败')
  }
}

function goExceptions(jobId: string) {
  router.push({ path: '/exceptions', query: { job_id: jobId } })
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">对账任务与匹配明细</h1>
        <p class="page-desc">由确定性对账引擎执行 1:1 / 1:N / N:1 精确核对与跨期自动冲销，支持异常钻取、复核与报表导出。</p>
      </div>
      <div class="page-actions">
        <span v-if="hasInFlightJobs" class="badge badge-blue">对账引擎执行中 · 自动刷新</span>
        <button class="btn btn-outline" :disabled="loading" @click="load">刷新列表</button>
        <button v-if="canExecute" class="btn btn-primary" @click="openCreateModal">+ 发起对账任务</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <div class="kpi-grid-4">
      <div class="kpi-card">
        <div class="kpi-label"><span>累计对账任务</span></div>
        <div class="kpi-value">{{ kpi.total }}</div>
        <div class="kpi-foot"><span>支持断点恢复与幂等防重</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>当期匹配总金额</span></div>
        <div class="kpi-value"><MoneyText :amount="kpi.matchedAmount" /></div>
        <div class="kpi-foot"><span>确定性精准平账</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>跨期自动冲销金额</span></div>
        <div class="kpi-value"><MoneyText :amount="kpi.carryoverAmount" /></div>
        <div class="kpi-foot"><span>T+N 挂账池自动核销</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>累计未平账净差额</span></div>
        <div class="kpi-value"><MoneyText :amount="kpi.netDiff" tone="danger" /></div>
        <div class="kpi-foot"><span>待异常处理闭环</span></div>
      </div>
    </div>

    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select v-model="filterRuleId" class="select select-sm" style="width: 240px">
            <option value="">全部对账规则</option>
            <option v-for="r in rules" :key="r.id" :value="r.id">{{ r.name }}</option>
          </select>
          <select v-model="filterStatus" class="select select-sm" style="width: 160px">
            <option value="">全部任务状态</option>
            <option value="COMPLETED">对账完成</option>
            <option value="RUNNING">对账执行中</option>
            <option value="PENDING">排队等待</option>
            <option value="FAILED">执行失败</option>
          </select>
        </div>
        <span class="muted" style="font-size: 12.5px">共 {{ filteredJobs.length }} 个任务</span>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>规则与任务编号</th>
              <th>业务周期 / 创建</th>
              <th>状态</th>
              <th style="min-width: 140px">平账率 / 匹配</th>
              <th class="col-num">异常/待办</th>
              <th class="col-num">未平账差额</th>
              <th style="width: 148px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="j in filteredJobs" :key="j.id">
              <td>
                <div class="cell-primary">{{ j.rule_snapshot?.name || '-' }}</div>
                <div class="job-sub-row">
                  <StatusBadge :meta="getReconScopeMeta(String(j.rule_snapshot?.recon_scope || ''))" />
                  <code class="mono">{{ formatShortId(j.id) }}</code>
                </div>
              </td>
              <td class="col-nowrap">
                <div>
                  {{
                    j.biz_date_start === j.biz_date_end
                      ? j.biz_date_start
                      : `${j.biz_date_start} ~ ${j.biz_date_end}`
                  }}
                </div>
                <div class="cell-sub muted">{{ formatDateTime(j.created_at).slice(0, 16) }}</div>
              </td>
              <td><StatusBadge :meta="getJobStatusMeta(j.status)" dot /></td>
              <td>
                <div class="rate-head">
                  <strong>{{ calcJobRate(j) }}%</strong>
                  <span class="muted">{{ j.matched_count }} 组 · <MoneyText :amount="j.matched_amount" /></span>
                </div>
                <div class="progress-track" style="margin: 5px 0">
                  <div
                    class="progress-fill"
                    :class="calcJobRate(j) >= 95 ? 'progress-fill-green' : calcJobRate(j) >= 60 ? 'progress-fill-amber' : 'progress-fill-red'"
                    :style="{ width: `${Math.max(calcJobRate(j), 3)}%` }"
                  />
                </div>
                <div v-if="(j.carryover_settled_count || 0) > 0" class="cell-sub" style="color: #059669">
                  + 跨期冲销 {{ j.carryover_settled_count }} 笔 (<MoneyText :amount="j.carryover_settled_amount || '0.0000'" />)
                </div>
              </td>
              <td class="col-num col-nowrap">
                <span>{{ j.exception_count }}</span>
                <span class="muted">/</span>
                <strong :style="{ color: j.unresolved_exception_count > 0 ? '#dc2626' : '#059669' }">
                  {{ j.unresolved_exception_count }}
                </strong>
              </td>
              <td class="col-num col-nowrap"><MoneyText :amount="j.net_diff_amount" tone="danger" /></td>
              <td>
                <div class="job-actions">
                  <button class="btn btn-outline btn-sm" @click="openMatchDrawer(j)">明细</button>
                  <button
                    v-if="j.exception_count > 0"
                    class="btn btn-primary btn-sm"
                    @click="goExceptions(j.id)"
                  >
                    异常
                  </button>
                  <button v-if="canExecute" class="btn btn-outline btn-sm" @click="runReverify(j.id)">复核</button>
                  <button class="btn btn-ghost btn-sm" @click="downloadExceptionsCsvApi(j.id)">CSV</button>
                  <button
                    v-if="canExecute && j.status === 'FAILED'"
                    class="btn btn-danger-outline btn-sm"
                    @click="runResume(j.id)"
                  >
                    恢复
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="filteredJobs.length === 0">
              <td colspan="7" class="empty-state">
                <div class="empty-state-title">暂无对账任务</div>
                <div class="empty-state-desc">点击右上角「发起对账任务」执行自动核对。</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Create Job Modal -->
    <ModalDialog
      :open="createOpen"
      title="发起自动对账任务"
      subtitle="选择对账规则与对应的标准化导入批次，引擎将自动过滤同源批次防止误选"
      width="640px"
      @close="createOpen = false"
    >
      <form id="create-job-form" @submit.prevent="submitJob">
        <div class="form-group">
          <label class="field-label">对账规则 *</label>
          <select v-model="form.rule_id" class="select" required>
            <option value="" disabled>请选择对账规则</option>
            <option v-for="r in rules" :key="r.id" :value="r.id">
              {{ r.name }}（{{ getReconScopeMeta(r.recon_scope).label }}）
            </option>
          </select>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">左侧基准批次 *</label>
            <select v-model="form.left_batch_id" class="select" required>
              <option value="" disabled>请选择左侧批次</option>
              <option v-for="b in leftBatches" :key="b.id" :value="b.id">
                {{ b.file_name }}（{{ b.business_date_start }} · {{ b.valid_rows }} 笔）
              </option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">右侧核对批次 *</label>
            <select v-model="form.right_batch_id" class="select" required>
              <option value="" disabled>请选择右侧批次</option>
              <option v-for="b in rightBatches" :key="b.id" :value="b.id">
                {{ b.file_name }}（{{ b.business_date_start }} · {{ b.valid_rows }} 笔）
              </option>
            </select>
          </div>
        </div>

        <div v-if="selectedRule?.recon_scope === 'THREE_WAY'" class="form-group">
          <label class="field-label">第三系统（ERP）批次 *</label>
          <select v-model="form.third_batch_id" class="select" required>
            <option value="" disabled>请选择 ERP 批次</option>
            <option v-for="b in thirdBatches" :key="b.id" :value="b.id">
              {{ b.file_name }}（{{ b.business_date_start }} · {{ b.valid_rows }} 笔）
            </option>
          </select>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">对账业务起始日 *</label>
            <input v-model="form.biz_date_start" class="input" type="date" required />
          </div>
          <div class="form-group">
            <label class="field-label">对账业务结束日 *</label>
            <input v-model="form.biz_date_end" class="input" type="date" required />
          </div>
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="createOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="create-job-form" :disabled="running">
          {{ running ? '正在执行确定性对账...' : '立即执行对账' }}
        </button>
      </template>
    </ModalDialog>

    <!-- Match Results SlideDrawer -->
    <SlideDrawer
      :open="drawerOpen"
      :title="selectedJob ? `匹配明细 · ${selectedJob.rule_snapshot?.name || ''}` : '匹配明细'"
      :subtitle="
        selectedJob
          ? `任务 ${formatShortId(selectedJob.id)} · 业务日 ${selectedJob.biz_date_start} ~ ${selectedJob.biz_date_end}`
          : ''
      "
      width="860px"
      @close="drawerOpen = false"
    >
      <div v-if="selectedJob" class="stack-md">
        <div v-if="jobReport" class="report-summary-box">
          <div class="report-kpi-row">
            <div class="report-kpi">
              <span class="muted">左侧基准汇总</span>
              <strong>{{ jobReport.left_total_count }} 笔 · <MoneyText :amount="jobReport.left_total_amount" tone="neutral" /></strong>
            </div>
            <div class="report-kpi">
              <span class="muted">右侧核对汇总</span>
              <strong>{{ jobReport.right_total_count }} 笔 · <MoneyText :amount="jobReport.right_total_amount" tone="neutral" /></strong>
            </div>
            <div class="report-kpi">
              <span class="muted">自动平账率</span>
              <strong style="color: #059669">
                {{ jobReport.match_rate_pct.endsWith('%') ? jobReport.match_rate_pct : `${jobReport.match_rate_pct}%` }}
              </strong>
            </div>
            <div class="report-kpi">
              <span class="muted">未平账净差额</span>
              <strong><MoneyText :amount="jobReport.net_diff_amount" tone="danger" /></strong>
            </div>
          </div>
          <div class="report-pills-row">
            <div v-if="Object.keys(jobReport.relation_breakdown || {}).length > 0" class="pill-group">
              <span class="muted" style="font-size: 11.5px">匹配结构：</span>
              <span v-for="(cnt, rel) in jobReport.relation_breakdown" :key="rel" class="badge badge-blue">
                {{ getMatchRelationMeta(String(rel)).label }} {{ cnt }}
              </span>
            </div>
            <div v-if="Object.keys(jobReport.exception_breakdown || {}).length > 0" class="pill-group">
              <span class="muted" style="font-size: 11.5px">异常构成：</span>
              <span v-for="(cnt, et) in jobReport.exception_breakdown" :key="et" class="badge badge-amber">
                {{ getExceptionTypeMeta(String(et)).label }} {{ cnt }}
              </span>
            </div>
          </div>
        </div>

        <div class="drawer-filter-row">
          <select
            v-model="matchStatusFilter"
            class="select select-sm"
            style="width: 190px"
            @change="matchPage = 1; loadMatches()"
          >
            <option value="">全部匹配状态</option>
            <option value="EXACT_MATCH">精确一致</option>
            <option value="TOLERANCE_MATCH">容差平账</option>
            <option value="AMOUNT_DIFF">金额差异</option>
            <option value="STATUS_DIFF">状态冲突</option>
            <option value="CANDIDATE_PENDING">待人工确认</option>
          </select>
          <span class="muted" style="font-size: 12.5px">共 {{ matchTotal }} 组匹配记录</span>
        </div>

        <div class="card card-flush">
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>匹配键值</th>
                  <th>匹配关系</th>
                  <th>匹配状态</th>
                  <th class="col-num">左侧基准额</th>
                  <th class="col-num">右侧核对额</th>
                  <th class="col-num">净差额</th>
                  <th class="col-num">关联笔数</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="m in matches" :key="m.id">
                  <td class="mono" style="font-weight: 600">{{ m.match_key_value }}</td>
                  <td><StatusBadge :meta="getMatchRelationMeta(m.match_relation)" /></td>
                  <td><StatusBadge :meta="getMatchStatusMeta(m.match_status)" /></td>
                  <td class="col-num"><MoneyText :amount="m.left_amount" tone="neutral" /></td>
                  <td class="col-num"><MoneyText :amount="m.right_amount" tone="neutral" /></td>
                  <td class="col-num"><MoneyText :amount="m.diff_amount" tone="danger" /></td>
                  <td class="col-num">{{ m.items.length }} 笔</td>
                </tr>
                <tr v-if="!matchLoading && matches.length === 0">
                  <td colspan="7" class="empty-state">该筛选条件下无匹配明细</td>
                </tr>
              </tbody>
            </table>
          </div>
          <PaginationBar
            :total="matchTotal"
            :page="matchPage"
            :page-size="matchPageSize"
            @update:page="(p) => { matchPage = p; loadMatches() }"
            @update:page-size="(s) => { matchPageSize = s; matchPage = 1; loadMatches() }"
          />
        </div>
      </div>
    </SlideDrawer>
  </AppLayout>
</template>

<style scoped>
.job-sub-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
}

.rate-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px 8px;
  font-size: 12px;
}

.job-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.drawer-filter-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.report-summary-box {
  padding: 12px 14px;
  border-radius: 9px;
  border: 1px solid var(--border-color);
  background: #f8fafc;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.report-kpi-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.report-kpi {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 12px;
}

.report-pills-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 18px;
  padding-top: 8px;
  border-top: 1px dashed var(--border-color);
}

.pill-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}
</style>
