<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  getOpsHealthApi,
  listColdArchivesApi,
  runColdArchiveApi,
  verifyColdArchiveApi,
} from '@/api/archives'
import { listDataSourcesApi, listImportBatchesApi } from '@/api/dataCenter'
import { useAuthStore } from '@/stores/auth'
import type {
  ColdArchiveListResponse,
  ColdArchiveRecord,
  ColdArchiveRunResponse,
  ColdArchiveVerifyResponse,
  DataSource,
  ImportBatch,
  OpsHealthSnapshot,
} from '@/types/api'
import {
  copyText,
  extractApiError,
  formatBytes,
  formatDateTime,
  formatMoney,
  formatShortId,
  getArchiveStatusMeta,
} from '@/utils/formatters'

const auth = useAuthStore()
const canRunArchive = computed(() => auth.hasPermission('rule:manage'))

const loading = ref(false)
const errorMsg = ref('')
const successMsg = ref('')

const opsHealth = ref<OpsHealthSnapshot | null>(null)
const archiveList = ref<ColdArchiveListResponse | null>(null)
const sources = ref<DataSource[]>([])
const batches = ref<ImportBatch[]>([])

// Filters & Pagination
const filterStatus = ref('')
const page = ref(1)
const pageSize = ref(20)

// Auto refresh
const autoRefresh = ref(false)
let refreshTimer: number | null = null

// Verify state & receipt
const verifyingId = ref<string | null>(null)
const verifyReceipt = ref<ColdArchiveVerifyResponse | null>(null)
const copiedKey = ref('')

// Archive Trigger Modal
const runModalOpen = ref(false)
const runningArchive = ref(false)
const runResult = ref<ColdArchiveRunResponse | null>(null)
const runForm = reactive({
  mode: 'batch' as 'batch' | 'policy',
  batch_id: '',
  retention_days: 90,
  dry_run: true,
  prune_hot_files: false,
  limit: 50,
})

const sourceMap = computed(() => {
  const m: Record<string, DataSource> = {}
  for (const s of sources.value) m[s.id] = s
  return m
})

const batchMap = computed(() => {
  const m: Record<string, ImportBatch> = {}
  for (const b of batches.value) m[b.id] = b
  return m
})

const completedBatches = computed(() =>
  batches.value.filter((b) => b.status === 'COMPLETED')
)

const records = computed(() => archiveList.value?.items ?? [])
const totalRecords = computed(() => archiveList.value?.total ?? 0)

const QUEUE_META: Array<{ key: string; label: string; desc: string }> = [
  { key: 'q_ingest', label: '数据导入与连接器队列', desc: 'CSV/Excel/SFTP/API 标准化与 PG 批量入库' },
  { key: 'q_reconcile', label: '确定性对账队列', desc: 'DuckDB 1:1 / 1:N / N:1 / 三方联合核对' },
  { key: 'q_ai_analysis', label: 'AI 归因分析队列', desc: 'LangGraph 只读证据检索与处置建议生成' },
  { key: 'q_reverify', label: '复核与冷归档队列', desc: '异常处理复核、跨期巡检与 ZSTD 冷归档' },
]

const SKIP_REASON_LABELS: Record<string, string> = {
  eligible: '符合冷归档条件',
  already_archived: '该批次已完成归档（幂等跳过）',
  unclosed_reconciliation_exceptions: '存在未闭环对账异常（合规守卫拦截）',
  open_cross_period_carryovers: '存在待核销跨期挂账（合规守卫拦截）',
  source_parquet_missing: '热盘源 Parquet 文件不存在',
}

function formatSkipReason(reason?: string): string {
  if (!reason) return '-'
  if (SKIP_REASON_LABELS[reason]) return SKIP_REASON_LABELS[reason]
  if (reason.startsWith('active_reconciliation_job:')) return '存在运行中的对账任务（合规守卫拦截）'
  if (reason.startsWith('batch_status_not_completed:')) return `批次状态非已完成 (${reason.split(':')[1]})`
  return reason
}

function getDepMeta(status?: string): { label: string; tone: 'green' | 'amber' | 'red' | 'gray' } {
  if (status === 'ok' || status === 'healthy') return { label: '运行正常', tone: 'green' }
  if (status === 'optional_offline') return { label: '开发模式离线', tone: 'amber' }
  if (status === 'degraded' || status === 'error') return { label: '异常告警', tone: 'red' }
  return { label: status || '-', tone: 'gray' }
}

async function loadArchivesOnly() {
  try {
    archiveList.value = await listColdArchivesApi({
      status: filterStatus.value || undefined,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
    })
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载冷归档台账失败')
  }
}

async function loadAll() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [health, list, dsList, batchList] = await Promise.all([
      getOpsHealthApi(),
      listColdArchivesApi({
        status: filterStatus.value || undefined,
        limit: pageSize.value,
        offset: (page.value - 1) * pageSize.value,
      }),
      auth.hasPermission('datasource:read') ? listDataSourcesApi(true) : Promise.resolve([]),
      auth.hasPermission('import:read') ? listImportBatchesApi() : Promise.resolve([]),
    ])
    opsHealth.value = health
    archiveList.value = list
    sources.value = dsList
    batches.value = batchList
    if (!runForm.batch_id && batchList.length > 0) {
      const firstCompleted = batchList.find((b) => b.status === 'COMPLETED')
      if (firstCompleted) runForm.batch_id = firstCompleted.id
    }
    if (health.cold_archive_policy) {
      runForm.retention_days = health.cold_archive_policy.retention_days
    }
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载系统观测与冷归档数据失败')
  } finally {
    loading.value = false
  }
}

watch([filterStatus], () => {
  page.value = 1
  loadArchivesOnly()
})

watch([page, pageSize], () => {
  loadArchivesOnly()
})

watch(autoRefresh, (enabled) => {
  if (refreshTimer !== null) {
    window.clearInterval(refreshTimer)
    refreshTimer = null
  }
  if (enabled) {
    refreshTimer = window.setInterval(() => {
      if (!loading.value) loadAll()
    }, 30000)
  }
})

function openRunModal(defaultDryRun: boolean) {
  errorMsg.value = ''
  successMsg.value = ''
  runResult.value = null
  runForm.dry_run = defaultDryRun
  runForm.prune_hot_files = false
  runForm.mode = completedBatches.value.length > 0 ? 'batch' : 'policy'
  if (!runForm.batch_id && completedBatches.value.length > 0) {
    runForm.batch_id = completedBatches.value[0].id
  }
  runModalOpen.value = true
}

async function submitArchiveRun() {
  if (runForm.mode === 'batch' && !runForm.batch_id) {
    errorMsg.value = '请选择要归档的已完成账单批次'
    return
  }
  runningArchive.value = true
  errorMsg.value = ''
  successMsg.value = ''
  runResult.value = null
  try {
    const res = await runColdArchiveApi({
      batch_id: runForm.mode === 'batch' ? runForm.batch_id : null,
      retention_days: runForm.mode === 'policy' ? Number(runForm.retention_days) : null,
      dry_run: runForm.dry_run,
      prune_hot_files: runForm.dry_run ? false : runForm.prune_hot_files,
      limit: Number(runForm.limit) || 50,
    })
    runResult.value = res
    if (res.dry_run) {
      successMsg.value = `试运行扫描完成：共检测 ${res.scanned} 个批次，其中 ${res.archived} 个符合归档条件，${res.skipped} 个被守卫拦截或跳过。`
    } else {
      successMsg.value = `冷归档执行完成：成功归档校验 ${res.archived} 个批次，跳过 ${res.skipped} 个，失败 ${res.failed} 个。`
      await loadAll()
    }
  } catch (err) {
    errorMsg.value = extractApiError(err, '执行冷归档失败')
  } finally {
    runningArchive.value = false
  }
}

async function onVerifyArchive(rec: ColdArchiveRecord) {
  verifyingId.value = rec.id
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const res = await verifyColdArchiveApi(rec.id)
    verifyReceipt.value = res
    if (res.verified) {
      successMsg.value = `DuckDB 复核通过：SHA-256 指纹一致、行数准确，净额差额严格为 ${res.diff_amount}。`
    } else {
      errorMsg.value = `DuckDB 复核发现完整性异常：SHA-256=${res.sha256_match ? '一致' : '不匹配'}，差额=${res.diff_amount}。`
    }
    await loadAll()
  } catch (err) {
    errorMsg.value = extractApiError(err, '执行 DuckDB 冷归档复核失败')
  } finally {
    verifyingId.value = null
  }
}

async function onCopySha(id: string, sha: string) {
  await copyText(sha)
  copiedKey.value = id
  window.setTimeout(() => {
    if (copiedKey.value === id) copiedKey.value = ''
  }, 1800)
}

onMounted(loadAll)
onUnmounted(() => {
  if (refreshTimer !== null) {
    window.clearInterval(refreshTimer)
    refreshTimer = null
  }
})
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">冷归档与系统观测</h1>
        <p class="page-desc">
          ZSTD Parquet 历史冷归档台账、DuckDB 0.0000 金额复核与基础设施实时观测。
        </p>
      </div>
      <div class="page-actions">
        <label class="check-inline refresh-toggle">
          <input v-model="autoRefresh" type="checkbox" />
          <span>30s 自动刷新</span>
        </label>
        <button class="btn btn-outline" :disabled="loading" @click="loadAll">
          {{ loading ? '探测中...' : '刷新观测' }}
        </button>
        <button v-if="canRunArchive" class="btn btn-outline" @click="openRunModal(true)">
          试运行扫描
        </button>
        <button v-if="canRunArchive" class="btn btn-primary" @click="openRunModal(false)">
          执行 ZSTD 归档
        </button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <!-- DuckDB Verification Receipt Banner -->
    <div
      v-if="verifyReceipt"
      class="verify-banner"
      :class="verifyReceipt.verified ? 'verify-ok' : 'verify-fail'"
    >
      <div class="verify-head">
        <div class="verify-title">
          <StatusBadge
            :label="verifyReceipt.verified ? 'DuckDB 三重复核通过' : '完整性校验告警'"
            :tone="verifyReceipt.verified ? 'green' : 'red'"
            dot
          />
          <span>批次 <code class="mono">{{ formatShortId(verifyReceipt.batch_id) }}</code></span>
          <span class="muted">核验时间：{{ formatDateTime(verifyReceipt.verified_at) }}</span>
        </div>
        <button class="btn btn-ghost btn-sm" @click="verifyReceipt = null">收起回执</button>
      </div>
      <div class="verify-metrics">
        <div class="verify-item">
          <span class="muted">SHA-256 指纹</span>
          <strong :class="verifyReceipt.sha256_match ? 'text-ok' : 'text-err'">
            {{ verifyReceipt.sha256_match ? '一致匹配' : '校验不匹配' }}
          </strong>
        </div>
        <div class="verify-item">
          <span class="muted">Parquet 行数核对</span>
          <strong :class="verifyReceipt.row_count_match ? 'text-ok' : 'text-err'">
            {{ verifyReceipt.row_count_match ? '精确一致' : '行数偏差' }}
          </strong>
        </div>
        <div class="verify-item">
          <span class="muted">台账基准净额</span>
          <strong class="mono">{{ formatMoney(verifyReceipt.expected_amount, '¥', 4) }}</strong>
        </div>
        <div class="verify-item">
          <span class="muted">DuckDB 复算净额</span>
          <strong class="mono">{{ formatMoney(verifyReceipt.actual_amount, '¥', 4) }}</strong>
        </div>
        <div class="verify-item">
          <span class="muted">Decimal 守恒差额</span>
          <strong class="mono" :class="verifyReceipt.amount_exact_zero ? 'text-ok' : 'text-err'">
            {{ formatMoney(verifyReceipt.diff_amount, '¥', 4) }}
          </strong>
        </div>
      </div>
    </div>

    <!-- 4 Real-time Observability & Cold Archive KPI Cards -->
    <div class="kpi-grid-4">
      <div class="kpi-card">
        <div class="kpi-label">
          <span>基础设施健康状态</span>
          <StatusBadge
            :label="getDepMeta(opsHealth?.overall_status).label"
            :tone="getDepMeta(opsHealth?.overall_status).tone"
            dot
          />
        </div>
        <div class="kpi-value kpi-value-sm">
          PG16 {{ opsHealth?.database === 'ok' ? '正常' : '异常' }} · Redis
          {{ opsHealth?.redis === 'ok' ? '正常' : opsHealth?.redis === 'optional_offline' ? '开发离线' : '异常' }}
        </div>
        <div class="kpi-foot">
          <span>v{{ opsHealth?.version || '1.2.1' }} · 最近探测 {{ formatDateTime(opsHealth?.checked_at) }}</span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>连接池与监控边界</span>
          <span class="badge badge-green">外网 403 隔离</span>
        </div>
        <div class="kpi-value">
          {{ opsHealth?.db_pool?.checked_out ?? 0 }}
          <span class="kpi-unit">/ {{ (opsHealth?.db_pool?.checked_in ?? 0) + (opsHealth?.db_pool?.checked_out ?? 0) }} 活跃</span>
        </div>
        <div class="kpi-foot">
          <span>空闲 {{ opsHealth?.db_pool?.checked_in ?? 0 }} · 溢出 {{ opsHealth?.db_pool?.overflow ?? 0 }} · /metrics 仅内网</span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>已核验冷归档批次</span>
          <span v-if="(opsHealth?.tenant_archive_summary?.failed_count ?? 0) > 0" class="badge badge-red">
            异常 {{ opsHealth?.tenant_archive_summary?.failed_count }}
          </span>
          <span v-else class="badge badge-blue">FORCE RLS</span>
        </div>
        <div class="kpi-value">{{ opsHealth?.tenant_archive_summary?.verified_count ?? 0 }}</div>
        <div class="kpi-foot">
          <span>
            已完成批次 {{ opsHealth?.tenant_archive_summary?.completed_batches_total ?? 0 }} · 未归档
            {{ opsHealth?.tenant_archive_summary?.unarchived_completed_batches ?? 0 }}
          </span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">
          <span>冷归档累计节省空间</span>
          <span class="badge badge-purple">ZSTD L{{ opsHealth?.cold_archive_policy?.zstd_level ?? 6 }}</span>
        </div>
        <div class="kpi-value">
          {{ formatBytes(opsHealth?.tenant_archive_summary?.total_saved_bytes ?? 0) }}
        </div>
        <div class="kpi-foot">
          <span>
            源 {{ formatBytes(opsHealth?.tenant_archive_summary?.total_source_bytes ?? 0) }} → 冷
            {{ formatBytes(opsHealth?.tenant_archive_summary?.total_archived_bytes ?? 0) }}
            <template v-if="(opsHealth?.tenant_archive_summary?.compression_ratio ?? 0) > 0">
              ({{ opsHealth?.tenant_archive_summary?.compression_ratio }}x)
            </template>
          </span>
        </div>
      </div>
    </div>

    <!-- 2-Column Live Observability & Governance Policy Panels -->
    <div class="ops-split-grid">
      <section class="card">
        <div class="panel-head">
          <div>
            <h2 class="panel-title">Celery 异步队列实时积压</h2>
            <p class="panel-sub">
              实时采样 Redis Broker <code class="mono">LLEN</code>，与内网 Prometheus <code class="mono">reconcilex_celery_queue_depth</code> 同源
            </p>
          </div>
          <span class="badge badge-gray">4 队列隔离</span>
        </div>
        <div class="queue-list">
          <div v-for="q in QUEUE_META" :key="q.key" class="queue-row">
            <div class="queue-info">
              <div class="queue-name-line">
                <code class="mono queue-code">{{ q.key }}</code>
                <span class="queue-label">{{ q.label }}</span>
              </div>
              <div class="queue-desc">{{ q.desc }}</div>
            </div>
            <div class="queue-depth">
              <span
                class="depth-num mono"
                :class="(opsHealth?.celery_queues?.[q.key] ?? 0) > 20 ? 'depth-warn' : 'depth-ok'"
              >
                {{ opsHealth?.celery_queues?.[q.key] ?? 0 }}
              </span>
              <span class="muted">排队</span>
            </div>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="panel-head">
          <div>
            <h2 class="panel-title">冷归档合规策略与安全护栏</h2>
            <p class="panel-sub">Celery Beat 每 6 小时自动巡检，所有归档均受 PG16 Append-Only 与闭环守卫约束</p>
          </div>
          <StatusBadge
            :label="opsHealth?.cold_archive_policy?.enabled ? '自动巡检启用' : '自动巡检关闭'"
            :tone="opsHealth?.cold_archive_policy?.enabled ? 'green' : 'gray'"
            dot
          />
        </div>
        <div class="policy-grid">
          <div class="policy-item">
            <span class="policy-k">默认归档保留期</span>
            <strong class="policy-v">{{ opsHealth?.cold_archive_policy?.retention_days ?? 90 }} 天</strong>
          </div>
          <div class="policy-item">
            <span class="policy-k">冷存储后端 / 编码</span>
            <strong class="policy-v mono">
              {{ opsHealth?.cold_archive_policy?.backend || 'LOCAL_COLD' }} · ZSTD L{{ opsHealth?.cold_archive_policy?.zstd_level ?? 6 }}
            </strong>
          </div>
          <div class="policy-item">
            <span class="policy-k">热盘副本清理默认策略</span>
            <strong class="policy-v">
              {{ opsHealth?.cold_archive_policy?.prune_hot_files_default ? '校验通过后清理' : '保守保留（仅手动开启清理）' }}
            </strong>
          </div>
          <div class="policy-item">
            <span class="policy-k">PG16 流水账本保护</span>
            <strong class="policy-v text-ok">Append-Only 永不删改</strong>
          </div>
        </div>
        <div class="prom-note">
          <span class="badge badge-blue">Prometheus 内网采集</span>
          <span class="muted">
            指标地址 <code class="mono">http://reconcilex-api:8000/metrics</code>（Nginx <code>:8088/metrics</code> 已强制 403 拦截，禁止外网直抓）。
          </span>
        </div>
      </section>
    </div>

    <!-- Cold Archive Ledger Table -->
    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select v-model="filterStatus" class="select select-sm" style="width: 170px">
            <option value="">全部归档状态</option>
            <option value="VERIFIED">已校验归档 (VERIFIED)</option>
            <option value="FAILED">校验失败 (FAILED)</option>
          </select>
          <span class="muted" style="font-size: 12.5px">
            共 {{ totalRecords }} 条冷归档台账（台账受 FORCE RLS 与 NO DELETE 保护）
          </span>
        </div>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>批次与数据源</th>
              <th>归档状态</th>
              <th style="text-align: right">行数 / 核验净额</th>
              <th style="text-align: right">源体积 → ZSTD</th>
              <th>SHA-256 指纹</th>
              <th>最近核验时间</th>
              <th style="width: 128px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="rec in records" :key="rec.id">
              <td>
                <div class="cell-primary">
                  <span class="mono" :title="rec.batch_id">{{ formatShortId(rec.batch_id) }}</span>
                  <span class="badge badge-gray" style="margin-left: 6px">
                    {{ sourceMap[rec.data_source_id]?.code || formatShortId(rec.data_source_id, 6) }}
                  </span>
                </div>
                <div class="cell-sub">
                  {{ batchMap[rec.batch_id]?.file_name || rec.archive_backend }} · {{ rec.business_date_start }} ~ {{ rec.business_date_end }}
                </div>
              </td>
              <td>
                <StatusBadge
                  :label="getArchiveStatusMeta(rec.status).label"
                  :tone="getArchiveStatusMeta(rec.status).tone"
                  dot
                />
                <div class="cell-sub" style="margin-top: 3px">
                  <span v-if="rec.hot_source_pruned" style="color: #0369a1">已安全释放热盘副本</span>
                  <span v-else-if="rec.error_message" style="color: #b91c1c" :title="rec.error_message">
                    {{ rec.error_message.slice(0, 32) }}...
                  </span>
                  <span v-else>热盘副本保留 · {{ rec.compression_codec.toUpperCase() }}</span>
                </div>
              </td>
              <td style="text-align: right">
                <div class="mono" style="font-weight: 600">{{ formatMoney(rec.total_amount, '¥', 4) }}</div>
                <div class="cell-sub mono">{{ rec.row_count.toLocaleString() }} 行</div>
              </td>
              <td style="text-align: right">
                <div class="mono">
                  {{ formatBytes(rec.source_file_bytes) }} → <strong>{{ formatBytes(rec.archived_file_bytes) }}</strong>
                </div>
                <div class="cell-sub">
                  节省 {{ formatBytes(rec.saved_bytes) }}
                  <span v-if="rec.compression_ratio > 0">({{ rec.compression_ratio }}x)</span>
                </div>
              </td>
              <td>
                <div v-if="rec.archive_sha256" class="sha-cell">
                  <code class="mono" :title="rec.archive_sha256">{{ rec.archive_sha256.slice(0, 12) }}…</code>
                  <button
                    class="btn btn-ghost btn-sm"
                    style="padding: 2px 6px; font-size: 11px"
                    @click="onCopySha(rec.id, rec.archive_sha256)"
                  >
                    {{ copiedKey === rec.id ? '已复制' : '复制' }}
                  </button>
                </div>
                <span v-else class="muted">-</span>
              </td>
              <td class="mono" style="font-size: 12.5px">
                {{ formatDateTime(rec.verified_at || rec.updated_at) }}
              </td>
              <td>
                <button
                  class="btn btn-outline btn-sm"
                  :disabled="verifyingId === rec.id"
                  @click="onVerifyArchive(rec)"
                >
                  {{ verifyingId === rec.id ? '复核中...' : 'DuckDB 复核' }}
                </button>
              </td>
            </tr>
            <tr v-if="!loading && records.length === 0">
              <td colspan="7" class="empty-cell">
                暂无冷归档记录。可点击右上角「试运行扫描」或「执行 ZSTD 归档」对已闭环账单批次执行冷归档。
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <PaginationBar
        :total="totalRecords"
        :page="page"
        :page-size="pageSize"
        @update:page="page = $event"
        @update:page-size="pageSize = $event"
      />
    </section>

    <!-- Trigger Cold Archive Modal -->
    <ModalDialog
      :open="runModalOpen"
      :title="runForm.dry_run ? '冷归档试运行评估（Dry-Run）' : '执行 ZSTD Parquet 冷归档'"
      subtitle="仅归档已完成且无未闭环异常/无待核销跨期挂账的批次；PostgreSQL 账本行永不删改。"
      width="620px"
      @close="runModalOpen = false"
    >
      <div class="form-stack">
        <div class="mode-tabs">
          <button
            type="button"
            class="mode-tab"
            :class="{ active: runForm.mode === 'batch' }"
            @click="runForm.mode = 'batch'"
          >
            指定单批次归档
          </button>
          <button
            type="button"
            class="mode-tab"
            :class="{ active: runForm.mode === 'policy' }"
            @click="runForm.mode = 'policy'"
          >
            按保留天数批量扫描
          </button>
        </div>

        <div v-if="runForm.mode === 'batch'" class="form-field">
          <label class="field-label">选择已完成账单批次</label>
          <select v-model="runForm.batch_id" class="select">
            <option value="">-- 请选择批次 --</option>
            <option v-for="b in completedBatches" :key="b.id" :value="b.id">
              [{{ sourceMap[b.data_source_id]?.code || 'DS' }}] {{ b.file_name }} · {{ b.business_date_end }} · {{ b.valid_rows }} 行 · {{ formatMoney(b.total_amount, '¥', 2) }}
            </option>
          </select>
          <p v-if="completedBatches.length === 0" class="field-hint">
            当前租户暂无 COMPLETED 状态账单批次。
          </p>
        </div>

        <div v-else class="form-row-2">
          <div class="form-field">
            <label class="field-label">保留天数（超过该天数即扫描）</label>
            <input v-model.number="runForm.retention_days" type="number" min="0" max="3650" class="input" />
            <p class="field-hint">设为 0 可评估所有历史已完成批次。</p>
          </div>
          <div class="form-field">
            <label class="field-label">单次扫描上限</label>
            <input v-model.number="runForm.limit" type="number" min="1" max="200" class="input" />
          </div>
        </div>

        <div class="guard-box">
          <label class="check-inline">
            <input v-model="runForm.dry_run" type="checkbox" />
            <span><strong>仅试运行评估（Dry-Run）</strong>：只检查闭环条件，不写冷存储文件、不入台账</span>
          </label>
          <label class="check-inline" :class="{ disabled: runForm.dry_run }">
            <input v-model="runForm.prune_hot_files" type="checkbox" :disabled="runForm.dry_run" />
            <span>三重校验（SHA-256 + 行数 + 0.0000 金额守恒）通过后，安全清理热盘中间副本</span>
          </label>
        </div>

        <!-- Inline Execution Result Table -->
        <div v-if="runResult" class="result-panel">
          <div class="result-summary">
            <span>扫描 <strong>{{ runResult.scanned }}</strong></span>
            <span class="text-ok">{{ runResult.dry_run ? '符合条件' : '成功归档' }} <strong>{{ runResult.archived }}</strong></span>
            <span style="color: #b45309">跳过/拦截 <strong>{{ runResult.skipped }}</strong></span>
            <span :class="runResult.failed > 0 ? 'text-err' : 'muted'">失败 <strong>{{ runResult.failed }}</strong></span>
          </div>
          <div v-if="runResult.details.length > 0" class="result-list">
            <div v-for="(d, idx) in runResult.details" :key="idx" class="result-item">
              <div class="result-item-top">
                <code class="mono">{{ formatShortId(d.batch_id) }}</code>
                <StatusBadge
                  :label="d.outcome === 'ARCHIVED' ? '已归档' : d.outcome === 'ELIGIBLE' ? '可归档' : d.outcome === 'SKIPPED' ? '已跳过' : '失败'"
                  :tone="d.outcome === 'ARCHIVED' || d.outcome === 'ELIGIBLE' ? 'green' : d.outcome === 'SKIPPED' ? 'amber' : 'red'"
                />
              </div>
              <div class="result-item-sub">
                <template v-if="d.outcome === 'ARCHIVED'">
                  ZSTD {{ formatBytes(d.archived_file_bytes) }}（节省 {{ formatBytes(d.saved_bytes) }}）
                  {{ d.hot_source_pruned ? '· 已清理热盘副本' : '· 保留热盘副本' }}
                </template>
                <template v-else>
                  {{ formatSkipReason(d.reason) }}
                </template>
              </div>
            </div>
          </div>
        </div>
      </div>

      <template #footer>
        <button class="btn btn-outline" type="button" @click="runModalOpen = false">关闭</button>
        <button
          class="btn btn-primary"
          type="button"
          :disabled="runningArchive"
          @click="submitArchiveRun"
        >
          {{ runningArchive ? '执行中...' : runForm.dry_run ? '运行闭环评估' : '确认执行冷归档' }}
        </button>
      </template>
    </ModalDialog>
  </AppLayout>
</template>

<style scoped>
.refresh-toggle {
  margin-right: 4px;
  font-size: 12.5px;
  color: var(--text-muted);
}

.kpi-value-sm {
  font-size: 19px;
  line-height: 1.35;
}

.kpi-unit {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-muted);
}

.ops-split-grid {
  display: grid;
  grid-template-columns: 1.15fr 1fr;
  gap: 16px;
  margin-bottom: 18px;
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.panel-title {
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  color: var(--text-main);
}

.panel-sub {
  margin: 3px 0 0;
  font-size: 12px;
  color: var(--text-muted);
}

.queue-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.queue-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: 9px;
  background: #fafbfd;
}

.queue-name-line {
  display: flex;
  align-items: center;
  gap: 8px;
}

.queue-code {
  font-size: 12px;
  background: #e2e8f0;
  color: #1e293b;
  padding: 1px 6px;
  border-radius: 4px;
}

.queue-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-main);
}

.queue-desc {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-muted);
}

.queue-depth {
  display: flex;
  align-items: baseline;
  gap: 4px;
  flex-shrink: 0;
}

.depth-num {
  font-size: 18px;
  font-weight: 700;
}

.depth-ok {
  color: #0f766e;
}

.depth-warn {
  color: #b45309;
}

.policy-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}

.policy-item {
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: 9px;
  background: #fafbfd;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.policy-k {
  font-size: 11.5px;
  color: var(--text-muted);
}

.policy-v {
  font-size: 13px;
  color: var(--text-main);
}

.prom-note {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 9px 12px;
  border-radius: 8px;
  background: #f1f5f9;
  font-size: 12px;
}

.verify-banner {
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 16px;
  border: 1px solid;
}

.verify-ok {
  background: #f0fdf4;
  border-color: #86efac;
}

.verify-fail {
  background: #fef2f2;
  border-color: #fca5a5;
}

.verify-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
}

.verify-title {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  flex-wrap: wrap;
}

.verify-metrics {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}

.verify-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12px;
}

.text-ok {
  color: #15803d;
}

.text-err {
  color: #b91c1c;
}

.cell-primary {
  font-weight: 600;
  color: var(--text-main);
  font-size: 13px;
}

.cell-sub {
  font-size: 11.5px;
  color: var(--text-muted);
  margin-top: 2px;
}

.sha-cell {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.empty-cell {
  text-align: center;
  padding: 36px 16px;
  color: var(--text-muted);
  font-size: 13px;
}

.form-stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.mode-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.mode-tab {
  padding: 9px 12px;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  background: #ffffff;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-muted);
  cursor: pointer;
}

.mode-tab.active {
  border-color: var(--primary);
  background: #eff6ff;
  color: var(--primary);
  font-weight: 600;
}

.form-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.form-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-main);
}

.field-hint {
  margin: 0;
  font-size: 11.5px;
  color: var(--text-muted);
}

.guard-box {
  padding: 12px 14px;
  border-radius: 9px;
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12.5px;
}

.check-inline.disabled {
  opacity: 0.55;
}

.result-panel {
  border: 1px solid var(--border-color);
  border-radius: 9px;
  background: #fafbfd;
  padding: 12px;
}

.result-summary {
  display: flex;
  gap: 16px;
  font-size: 12.5px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border-color);
  margin-bottom: 8px;
}

.result-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 200px;
  overflow-y: auto;
}

.result-item {
  padding: 7px 10px;
  border-radius: 7px;
  background: #ffffff;
  border: 1px solid var(--border-color);
}

.result-item-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.result-item-sub {
  margin-top: 3px;
  font-size: 12px;
  color: var(--text-muted);
}

@media (max-width: 1100px) {
  .ops-split-grid {
    grid-template-columns: 1fr;
  }
  .verify-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
