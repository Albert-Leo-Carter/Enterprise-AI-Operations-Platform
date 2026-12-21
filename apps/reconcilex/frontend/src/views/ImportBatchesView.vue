<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import MoneyText from '@/components/MoneyText.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import SlideDrawer from '@/components/SlideDrawer.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  listBatchErrorsApi,
  listBatchTransactionsApi,
  listDataSourcesApi,
  listImportBatchesApi,
  listMappingTemplatesApi,
  uploadImportBatchApi,
} from '@/api/dataCenter'
import { useAuthStore } from '@/stores/auth'
import type {
  DataSource,
  ImportBatch,
  ImportRowError,
  MappingTemplate,
  StandardizedTransaction,
} from '@/types/api'
import {
  extractApiError,
  formatDateTime,
  getBatchStatusMeta,
  getDuplicateFlagMeta,
  getStandardStatusMeta,
  getSystemTypeMeta,
} from '@/utils/formatters'

const auth = useAuthStore()
const canExecute = computed(() => auth.hasPermission('import:execute'))
const canForceReimport = computed(() => auth.hasPermission('datasource:manage'))

const sources = ref<DataSource[]>([])
const templates = ref<MappingTemplate[]>([])
const batches = ref<ImportBatch[]>([])
const loading = ref(false)
const errorMsg = ref('')
const successMsg = ref('')

// Filters
const filterSourceId = ref('')
const filterStatus = ref('')
const keyword = ref('')

// Upload Modal
const uploadOpen = ref(false)
const uploading = ref(false)
const fileObj = ref<File | null>(null)
const today = new Date().toISOString().slice(0, 10)
const form = reactive({
  data_source_id: '',
  mapping_template_id: '',
  business_date_start: today,
  business_date_end: today,
  import_mode: 'NORMAL' as 'NORMAL' | 'FORCE_REIMPORT',
})

// Detail Drawer
const drawerOpen = ref(false)
const selectedBatch = ref<ImportBatch | null>(null)
const drawerTab = ref<'tx' | 'errors'>('tx')

const txList = ref<StandardizedTransaction[]>([])
const txTotal = ref(0)
const txPage = ref(1)
const txPageSize = ref(20)
const duplicateOnly = ref(false)
const txLoading = ref(false)

const errList = ref<ImportRowError[]>([])
const errTotal = ref(0)
const errPage = ref(1)
const errPageSize = ref(20)
const errLoading = ref(false)

const sourceMap = computed(() => {
  const m: Record<string, DataSource> = {}
  for (const s of sources.value) m[s.id] = s
  return m
})

const availableTemplates = computed(() =>
  templates.value.filter((t) => !form.data_source_id || t.data_source_id === form.data_source_id)
)

watch(
  () => form.data_source_id,
  () => {
    const first = availableTemplates.value[0]
    form.mapping_template_id = first ? first.id : ''
  }
)

const filteredBatches = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  return batches.value.filter((b) => {
    if (filterSourceId.value && b.data_source_id !== filterSourceId.value) return false
    if (filterStatus.value && b.status !== filterStatus.value) return false
    if (q && !b.file_name.toLowerCase().includes(q) && !b.file_sha256.toLowerCase().includes(q)) {
      return false
    }
    return true
  })
})

const kpiStats = computed(() => ({
  totalBatches: batches.value.length,
  totalValidRows: batches.value.reduce((s, b) => s + b.valid_rows, 0),
  totalDupRows: batches.value.reduce((s, b) => s + b.duplicate_rows, 0),
  totalErrRows: batches.value.reduce((s, b) => s + b.error_rows, 0),
}))

const hasInFlightBatches = computed(() =>
  batches.value.some((b) => b.status === 'UPLOADED' || b.status === 'PARSING' || b.status === 'PROCESSING')
)

let pollTimer: number | null = null
function syncPolling() {
  if (hasInFlightBatches.value && pollTimer === null) {
    pollTimer = window.setInterval(async () => {
      try {
        batches.value = await listImportBatchesApi()
        if (!hasInFlightBatches.value && pollTimer !== null) {
          window.clearInterval(pollTimer)
          pollTimer = null
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 2500)
  } else if (!hasInFlightBatches.value && pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

watch(hasInFlightBatches, syncPolling)
onUnmounted(() => {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
})

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [ds, tpls, list] = await Promise.all([
      listDataSourcesApi(true),
      listMappingTemplatesApi(),
      listImportBatchesApi(),
    ])
    sources.value = ds
    templates.value = tpls
    batches.value = list
    syncPolling()
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载导入批次失败')
  } finally {
    loading.value = false
  }
}

function openUploadModal() {
  errorMsg.value = ''
  fileObj.value = null
  const activeSources = sources.value.filter((s) => s.is_active)
  if (!form.data_source_id && activeSources.length > 0) {
    form.data_source_id = activeSources[0].id
  }
  const firstTpl = availableTemplates.value[0]
  if (firstTpl) form.mapping_template_id = firstTpl.id
  uploadOpen.value = true
}

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  fileObj.value = input.files?.[0] ?? null
}

async function submitUpload() {
  if (!fileObj.value) {
    errorMsg.value = '请先选择需要上传的账单文件'
    return
  }
  uploading.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const b = await uploadImportBatchApi({
      data_source_id: form.data_source_id,
      mapping_template_id: form.mapping_template_id,
      business_date_start: form.business_date_start,
      business_date_end: form.business_date_end,
      import_mode: form.import_mode,
      file: fileObj.value,
    })
    uploadOpen.value = false
    successMsg.value = `账单「${b.file_name}」导入完成：有效 ${b.valid_rows} 条，重复 ${b.duplicate_rows} 条，错误 ${b.error_rows} 条。`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '账单上传失败')
  } finally {
    uploading.value = false
  }
}

async function loadDrawerTransactions() {
  if (!selectedBatch.value) return
  txLoading.value = true
  try {
    const res = await listBatchTransactionsApi(selectedBatch.value.id, {
      duplicate_only: duplicateOnly.value,
      page: txPage.value,
      page_size: txPageSize.value,
    })
    txList.value = res.items
    txTotal.value = res.total
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载标准化流水失败')
  } finally {
    txLoading.value = false
  }
}

async function loadDrawerErrors() {
  if (!selectedBatch.value) return
  errLoading.value = true
  try {
    const res = await listBatchErrorsApi(selectedBatch.value.id, {
      page: errPage.value,
      page_size: errPageSize.value,
    })
    errList.value = res.items
    errTotal.value = res.total
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载错误行明细失败')
  } finally {
    errLoading.value = false
  }
}

async function openBatchDrawer(batch: ImportBatch, tab: 'tx' | 'errors' = 'tx') {
  selectedBatch.value = batch
  drawerTab.value = tab
  txPage.value = 1
  errPage.value = 1
  duplicateOnly.value = false
  drawerOpen.value = true
  await Promise.all([loadDrawerTransactions(), loadDrawerErrors()])
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">账单导入与去重中心</h1>
        <p class="page-desc">基于 SHA-256 文件指纹防重复导入，自动按字段模板标准化入库并隔离重复流水与错误行。</p>
      </div>
      <div class="page-actions">
        <span v-if="hasInFlightBatches" class="badge badge-blue">后台标准化处理中 · 自动刷新</span>
        <button class="btn btn-outline" :disabled="loading" @click="load">刷新批次</button>
        <button v-if="canExecute" class="btn btn-primary" @click="openUploadModal">+ 上传导入账单</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <div class="kpi-grid-4">
      <div class="kpi-card">
        <div class="kpi-label"><span>历史导入批次</span></div>
        <div class="kpi-value">{{ kpiStats.totalBatches }}</div>
        <div class="kpi-foot"><span>SHA-256 全文件幂等校验</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>标准化有效流水</span></div>
        <div class="kpi-value" style="color: #059669">{{ kpiStats.totalValidRows.toLocaleString() }}</div>
        <div class="kpi-foot"><span>已写入不可变标准流水表</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>去重拦截流水</span></div>
        <div class="kpi-value" :style="{ color: kpiStats.totalDupRows > 0 ? '#b45309' : '#64748b' }">
          {{ kpiStats.totalDupRows.toLocaleString() }}
        </div>
        <div class="kpi-foot"><span>重复业务键自动标记隔离</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>解析失败错误行</span></div>
        <div class="kpi-value" :style="{ color: kpiStats.totalErrRows > 0 ? '#dc2626' : '#64748b' }">
          {{ kpiStats.totalErrRows.toLocaleString() }}
        </div>
        <div class="kpi-foot"><span>支持行级溯源与原始报文核查</span></div>
      </div>
    </div>

    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select v-model="filterSourceId" class="select select-sm" style="width: 210px">
            <option value="">全部数据源</option>
            <option v-for="s in sources" :key="s.id" :value="s.id">{{ s.name }} ({{ s.code }})</option>
          </select>
          <select v-model="filterStatus" class="select select-sm" style="width: 155px">
            <option value="">全部状态</option>
            <option value="COMPLETED">已完成</option>
            <option value="PARSING">标准化解析中</option>
            <option value="UPLOADED">已上传排队</option>
            <option value="FAILED">导入失败</option>
            <option value="SUPERSEDED">已被覆盖重导</option>
          </select>
          <input
            v-model="keyword"
            class="input input-sm"
            style="width: 240px"
            placeholder="搜索文件名或 SHA-256 指纹..."
          />
        </div>
        <span class="muted" style="font-size: 12.5px">共 {{ filteredBatches.length }} 个批次</span>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>账单文件与指纹</th>
              <th>所属数据源</th>
              <th>业务日期 / 导入时间</th>
              <th>状态</th>
              <th class="col-num">总/有效/重/错</th>
              <th class="col-num">标准化净额</th>
              <th style="width: 112px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="b in filteredBatches" :key="b.id">
              <td class="file-cell">
                <div class="cell-primary file-name">{{ b.file_name }}</div>
                <div class="cell-sub mono">{{ b.file_sha256.slice(0, 10) }}…</div>
              </td>
              <td class="col-nowrap">
                <div v-if="sourceMap[b.data_source_id]" class="source-cell">
                  <span class="cell-primary">{{ sourceMap[b.data_source_id].name }}</span>
                  <StatusBadge :meta="getSystemTypeMeta(sourceMap[b.data_source_id].system_type)" />
                </div>
                <span v-else class="muted">{{ b.data_source_id.slice(0, 8) }}</span>
              </td>
              <td class="col-nowrap">
                <div>
                  {{
                    b.business_date_start === b.business_date_end
                      ? b.business_date_start
                      : `${b.business_date_start} ~ ${b.business_date_end}`
                  }}
                </div>
                <div class="cell-sub muted">{{ formatDateTime(b.created_at).slice(0, 16) }}</div>
              </td>
              <td><StatusBadge :meta="getBatchStatusMeta(b.status)" dot /></td>
              <td class="col-num col-nowrap">
                <span>{{ b.total_rows }}</span>
                <span class="muted">/</span>
                <span style="color: #059669; font-weight: 600">{{ b.valid_rows }}</span>
                <span class="muted">/</span>
                <span :style="{ color: b.duplicate_rows > 0 ? '#b45309' : '#64748b' }">{{ b.duplicate_rows }}</span>
                <span class="muted">/</span>
                <button
                  v-if="b.error_rows > 0"
                  type="button"
                  class="err-link"
                  @click="openBatchDrawer(b, 'errors')"
                >
                  {{ b.error_rows }}
                </button>
                <span v-else class="muted">0</span>
              </td>
              <td class="col-num col-nowrap"><MoneyText :amount="b.total_amount" tone="neutral" /></td>
              <td>
                <div class="batch-actions">
                  <button class="btn btn-outline btn-sm" @click="openBatchDrawer(b, 'tx')">明细</button>
                  <button
                    v-if="b.error_rows > 0"
                    class="btn btn-danger-outline btn-sm"
                    @click="openBatchDrawer(b, 'errors')"
                  >
                    错误({{ b.error_rows }})
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="filteredBatches.length === 0">
              <td colspan="7" class="empty-state">
                <div class="empty-state-title">暂无账单导入批次</div>
                <div class="empty-state-desc">点击右上角「上传导入账单」开始标准化入库。</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Upload Modal -->
    <ModalDialog
      :open="uploadOpen"
      title="上传账单文件并标准化入库"
      subtitle="系统将自动计算文件 SHA-256 哈希，默认拦截同一数据源的重复文件提交"
      width="620px"
      @close="uploadOpen = false"
    >
      <form id="upload-batch-form" @submit.prevent="submitUpload">
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">数据源 *</label>
            <select v-model="form.data_source_id" class="select" required>
              <option value="" disabled>请选择活跃数据源</option>
              <option v-for="s in sources.filter((i) => i.is_active)" :key="s.id" :value="s.id">
                {{ s.name }} ({{ s.code }})
              </option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">字段映射模板 *</label>
            <select v-model="form.mapping_template_id" class="select" required>
              <option value="" disabled>请选择映射模板</option>
              <option v-for="t in availableTemplates" :key="t.id" :value="t.id">
                {{ t.name }} (v{{ t.version }} · {{ t.file_format }})
              </option>
            </select>
          </div>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">业务起始日 *</label>
            <input v-model="form.business_date_start" class="input" type="date" required />
          </div>
          <div class="form-group">
            <label class="field-label">业务结束日 *</label>
            <input v-model="form.business_date_end" class="input" type="date" required />
          </div>
        </div>

        <div class="form-group">
          <label class="field-label">导入幂等策略</label>
          <select v-model="form.import_mode" class="select">
            <option value="NORMAL">标准模式（自动拦截同源重复 SHA-256 文件）</option>
            <option v-if="canForceReimport" value="FORCE_REIMPORT">强制重导（仅限数据源管理员）</option>
          </select>
        </div>

        <div class="form-group">
          <label class="field-label">选择账单文件（CSV / XLSX / JSON）*</label>
          <input type="file" accept=".csv,.xlsx,.json" class="input" required @change="onFileChange" />
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="uploadOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="upload-batch-form" :disabled="uploading || !fileObj">
          {{ uploading ? '正在上传并标准化...' : '开始导入' }}
        </button>
      </template>
    </ModalDialog>

    <!-- Batch Detail SlideDrawer -->
    <SlideDrawer
      :open="drawerOpen"
      :title="selectedBatch ? `批次明细 · ${selectedBatch.file_name}` : '批次明细'"
      :subtitle="
        selectedBatch
          ? `业务日 ${selectedBatch.business_date_start} ~ ${selectedBatch.business_date_end} · SHA-256: ${selectedBatch.file_sha256.slice(0, 16)}`
          : ''
      "
      width="860px"
      @close="drawerOpen = false"
    >
      <div v-if="selectedBatch" class="stack-md">
        <div class="drawer-toolbar">
          <div class="tab-bar">
            <button
              type="button"
              class="tab-btn"
              :class="{ active: drawerTab === 'tx' }"
              @click="drawerTab = 'tx'"
            >
              标准化流水 ({{ txTotal }})
            </button>
            <button
              type="button"
              class="tab-btn"
              :class="{ active: drawerTab === 'errors' }"
              @click="drawerTab = 'errors'"
            >
              导入异常错误行 ({{ errTotal }})
            </button>
          </div>

          <label v-if="drawerTab === 'tx'" class="dup-toggle">
            <input
              v-model="duplicateOnly"
              type="checkbox"
              @change="txPage = 1; loadDrawerTransactions()"
            />
            <span>仅查看重复数据</span>
          </label>
        </div>

        <div v-if="drawerTab === 'tx'" class="card card-flush">
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>行号</th>
                  <th>业务单号</th>
                  <th>关联父单</th>
                  <th class="col-num">交易原额</th>
                  <th class="col-num">手续费</th>
                  <th class="col-num">标准净额</th>
                  <th>标准状态</th>
                  <th>去重标记</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="tx in txList" :key="tx.id">
                  <td class="muted">#{{ tx.raw_row_number }}</td>
                  <td class="mono" style="font-weight: 600">{{ tx.business_key }}</td>
                  <td class="mono muted">{{ tx.parent_business_key || '-' }}</td>
                  <td class="col-num"><MoneyText :amount="tx.gross_amount" /></td>
                  <td class="col-num"><MoneyText :amount="tx.fee_amount" /></td>
                  <td class="col-num"><MoneyText :amount="tx.net_amount" /></td>
                  <td><StatusBadge :meta="getStandardStatusMeta(tx.standard_status)" /></td>
                  <td>
                    <StatusBadge :meta="getDuplicateFlagMeta(tx.duplicate_flag)" />
                  </td>
                </tr>
                <tr v-if="!txLoading && txList.length === 0">
                  <td colspan="8" class="empty-state">暂无匹配的标准化流水</td>
                </tr>
              </tbody>
            </table>
          </div>
          <PaginationBar
            :total="txTotal"
            :page="txPage"
            :page-size="txPageSize"
            @update:page="(p) => { txPage = p; loadDrawerTransactions() }"
            @update:page-size="(s) => { txPageSize = s; txPage = 1; loadDrawerTransactions() }"
          />
        </div>

        <div v-else class="card card-flush">
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th style="width: 80px">源行号</th>
                  <th style="width: 240px">失败原因</th>
                  <th>原始行报文（Raw Payload）</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="er in errList" :key="er.id">
                  <td class="col-nowrap"><strong>第 {{ er.row_number }} 行</strong></td>
                  <td style="color: #b91c1c; font-weight: 500">{{ er.error_message }}</td>
                  <td>
                    <pre class="json-pre" style="max-height: 120px">{{ JSON.stringify(er.raw_payload, null, 2) }}</pre>
                  </td>
                </tr>
                <tr v-if="!errLoading && errList.length === 0">
                  <td colspan="3" class="empty-state">该批次解析无错误行，全部格式校验通过。</td>
                </tr>
              </tbody>
            </table>
          </div>
          <PaginationBar
            v-if="errTotal > 0"
            :total="errTotal"
            :page="errPage"
            :page-size="errPageSize"
            @update:page="(p) => { errPage = p; loadDrawerErrors() }"
            @update:page-size="(s) => { errPageSize = s; errPage = 1; loadDrawerErrors() }"
          />
        </div>
      </div>
    </SlideDrawer>
  </AppLayout>
</template>

<style scoped>
.source-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
}

.file-cell {
  max-width: 210px;
}

.file-name {
  word-break: break-all;
}

.batch-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.err-link {
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #dc2626;
  font-weight: 700;
  border-radius: 4px;
  padding: 0 6px;
  cursor: pointer;
}

.drawer-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.dup-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
}
</style>
