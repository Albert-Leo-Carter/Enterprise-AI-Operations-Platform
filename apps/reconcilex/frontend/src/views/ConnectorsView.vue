<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import SlideDrawer from '@/components/SlideDrawer.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  createConnectorApi,
  listConnectorRunsApi,
  listConnectorsApi,
  testConnectorApi,
  triggerConnectorApi,
  updateConnectorApi,
} from '@/api/connectors'
import { listDataSourcesApi, listMappingTemplatesApi } from '@/api/dataCenter'
import { useAuthStore } from '@/stores/auth'
import type {
  ConnectorRun,
  DataConnector,
  DataSource,
  MappingTemplate,
} from '@/types/api'
import {
  copyText,
  extractApiError,
  formatDateTime,
  formatShortId,
  getConnectorRunStatusMeta,
  getConnectorTypeMeta,
  getTriggerModeMeta,
} from '@/utils/formatters'

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('datasource:manage'))
const canExecute = computed(() => auth.hasPermission('import:execute'))

const sources = ref<DataSource[]>([])
const templates = ref<MappingTemplate[]>([])
const connectors = ref<DataConnector[]>([])
const loading = ref(false)
const errorMsg = ref('')
const successMsg = ref('')

// Filters
const filterType = ref('')
const includeInactive = ref(true)
const keyword = ref('')

// Secret reveal banner (shown strictly once after webhook creation or rotation)
const revealedSecret = ref<{ name: string; ingestPath: string; secret: string } | null>(null)
const copiedKey = ref('')

// Create / Edit modal
const modalOpen = ref(false)
const modalMode = ref<'create' | 'edit'>('create')
const editingTarget = ref<DataConnector | null>(null)
const saving = ref(false)

const form = reactive({
  data_source_id: '',
  mapping_template_id: '',
  name: '',
  connector_type: 'SFTP' as 'SFTP' | 'HTTP_API' | 'WEBHOOK',
  // SFTP config
  host: '',
  port: 22,
  remote_dir: '/bills',
  file_glob: '*.csv',
  host_key_fingerprint_sha256: '',
  date_offset_days: 1,
  // HTTP API config
  endpoint_url: '',
  http_method: 'GET' as 'GET' | 'POST',
  auth_type: 'BEARER' as 'BEARER' | 'API_KEY' | 'NONE',
  api_key_header: 'X-API-Key',
  records_path: 'items',
  next_cursor_path: 'next_cursor',
  max_pages: 20,
  // Credentials (encrypted via Fernet on backend)
  username: '',
  password: '',
  private_key: '',
  api_token: '',
  api_key: '',
  rotate_webhook_secret: false,
  // Schedule
  schedule_cron: '0 2 * * *',
  schedule_enabled: false,
  is_active: true,
})

// Run Logs SlideDrawer
const runsDrawerOpen = ref(false)
const activeConnector = ref<DataConnector | null>(null)
const runs = ref<ConnectorRun[]>([])
const runsTotal = ref(0)
const runsPage = ref(1)
const runsPageSize = ref(20)
const runsLoading = ref(false)
const testingId = ref<string | null>(null)
const triggeringId = ref<string | null>(null)

const sourceMap = computed(() => {
  const m: Record<string, DataSource> = {}
  for (const s of sources.value) m[s.id] = s
  return m
})

const templateMap = computed(() => {
  const m: Record<string, MappingTemplate> = {}
  for (const t of templates.value) m[t.id] = t
  return m
})

const availableTemplates = computed(() =>
  templates.value.filter(
    (t) => t.is_active && (!form.data_source_id || t.data_source_id === form.data_source_id)
  )
)

watch(
  () => form.data_source_id,
  () => {
    if (modalMode.value === 'create') {
      form.mapping_template_id = availableTemplates.value[0]?.id || ''
    }
  }
)

const filteredConnectors = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  return connectors.value.filter((c) => {
    if (!includeInactive.value && !c.is_active) return false
    if (filterType.value && c.connector_type !== filterType.value) return false
    if (q && !c.name.toLowerCase().includes(q)) return false
    return true
  })
})

const kpi = computed(() => ({
  active: connectors.value.filter((c) => c.is_active).length,
  scheduled: connectors.value.filter((c) => c.is_active && c.schedule_enabled).length,
  pullers: connectors.value.filter((c) => c.is_active && c.connector_type !== 'WEBHOOK').length,
  webhooks: connectors.value.filter((c) => c.is_active && c.connector_type === 'WEBHOOK').length,
}))

const hasInFlightRuns = computed(() =>
  runs.value.some((r) => r.status === 'PENDING' || r.status === 'RUNNING')
)

let runPollTimer: number | null = null
function stopRunPolling() {
  if (runPollTimer !== null) {
    window.clearInterval(runPollTimer)
    runPollTimer = null
  }
}

watch(hasInFlightRuns, (inFlight) => {
  if (inFlight && runsDrawerOpen.value && runPollTimer === null) {
    runPollTimer = window.setInterval(async () => {
      if (!activeConnector.value || !runsDrawerOpen.value) {
        stopRunPolling()
        return
      }
      await loadRuns()
      if (!hasInFlightRuns.value) {
        stopRunPolling()
        await load()
      }
    }, 2500)
  } else if (!inFlight) {
    stopRunPolling()
  }
})

watch(runsDrawerOpen, (open) => {
  if (!open) stopRunPolling()
})
onUnmounted(stopRunPolling)

function endpointSummary(c: DataConnector): string {
  const cfg = c.config_json || {}
  if (c.connector_type === 'SFTP') {
    return `sftp://${cfg.host || '-'}:${cfg.port || 22}${cfg.remote_dir || '/'} (${cfg.file_glob || '*'})`
  }
  if (c.connector_type === 'HTTP_API') {
    return `${cfg.http_method || 'GET'} ${cfg.endpoint_url || '-'}`
  }
  return c.webhook_ingest_path || '/api/v1/webhooks/ingest/...'
}

function credSummaryText(c: DataConnector): string {
  const s = c.credentials_summary || {}
  if (c.connector_type === 'WEBHOOK') {
    return s.has_webhook_secret ? `HMAC 密钥 ${s.webhook_secret_prefix || '已加密'}` : '未配置密钥'
  }
  if (c.connector_type === 'SFTP') {
    const authPart = s.has_private_key ? 'SSH 私钥' : s.has_password ? '密码认证' : '未配凭据'
    return `${s.username || '-'} · ${authPart}`
  }
  if (s.has_api_token) return `Bearer ${s.api_token_hint || '****'}`
  if (s.has_api_key) return `API Key ${s.api_key_hint || '****'}`
  return '无认证头'
}

async function onCopy(key: string, text: string) {
  if (await copyText(text)) {
    copiedKey.value = key
    setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = ''
    }, 1600)
  }
}

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [ds, tpls, conns] = await Promise.all([
      listDataSourcesApi(true),
      listMappingTemplatesApi(undefined, true),
      listConnectorsApi(true),
    ])
    sources.value = ds
    templates.value = tpls
    connectors.value = conns
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载自动化连接器失败')
  } finally {
    loading.value = false
  }
}

function openCreateModal() {
  errorMsg.value = ''
  modalMode.value = 'create'
  editingTarget.value = null
  const firstActiveDs = sources.value.find((s) => s.is_active)
  form.data_source_id = firstActiveDs?.id || ''
  form.mapping_template_id = availableTemplates.value[0]?.id || ''
  form.name = ''
  form.connector_type = 'SFTP'
  form.host = ''
  form.port = 22
  form.remote_dir = '/bills'
  form.file_glob = '*.csv'
  form.host_key_fingerprint_sha256 = ''
  form.date_offset_days = 1
  form.endpoint_url = ''
  form.http_method = 'GET'
  form.auth_type = 'BEARER'
  form.api_key_header = 'X-API-Key'
  form.records_path = 'items'
  form.next_cursor_path = 'next_cursor'
  form.max_pages = 20
  form.username = ''
  form.password = ''
  form.private_key = ''
  form.api_token = ''
  form.api_key = ''
  form.rotate_webhook_secret = false
  form.schedule_cron = '0 2 * * *'
  form.schedule_enabled = false
  form.is_active = true
  modalOpen.value = true
}

function openEditModal(c: DataConnector) {
  errorMsg.value = ''
  modalMode.value = 'edit'
  editingTarget.value = c
  const cfg = c.config_json || {}
  form.data_source_id = c.data_source_id
  form.mapping_template_id = c.mapping_template_id
  form.name = c.name
  form.connector_type = c.connector_type
  form.host = String(cfg.host || '')
  form.port = Number(cfg.port || 22)
  form.remote_dir = String(cfg.remote_dir || '/bills')
  form.file_glob = String(cfg.file_glob || '*.csv')
  form.host_key_fingerprint_sha256 = String(cfg.host_key_fingerprint_sha256 || '')
  form.date_offset_days = Number(cfg.date_offset_days ?? 1)
  form.endpoint_url = String(cfg.endpoint_url || '')
  form.http_method = (String(cfg.http_method || 'GET').toUpperCase() as 'GET' | 'POST')
  form.auth_type = (String(cfg.auth_type || 'BEARER').toUpperCase() as 'BEARER' | 'API_KEY' | 'NONE')
  form.api_key_header = String(cfg.api_key_header || 'X-API-Key')
  form.records_path = String(cfg.records_path || 'items')
  form.next_cursor_path = String(cfg.next_cursor_path || 'next_cursor')
  form.max_pages = Number(cfg.max_pages || 20)
  form.username = c.credentials_summary?.username || ''
  form.password = ''
  form.private_key = ''
  form.api_token = ''
  form.api_key = ''
  form.rotate_webhook_secret = false
  form.schedule_cron = c.schedule_cron || '0 2 * * *'
  form.schedule_enabled = c.schedule_enabled
  form.is_active = c.is_active
  modalOpen.value = true
}

function buildConfigAndCreds() {
  const config_json: Record<string, unknown> = {}
  const credentials: Record<string, unknown> = {}
  if (form.connector_type === 'SFTP') {
    config_json.host = form.host.trim()
    config_json.port = Number(form.port)
    config_json.remote_dir = form.remote_dir.trim()
    config_json.file_glob = form.file_glob.trim()
    config_json.date_offset_days = Number(form.date_offset_days)
    if (form.host_key_fingerprint_sha256.trim()) {
      config_json.host_key_fingerprint_sha256 = form.host_key_fingerprint_sha256.trim()
    }
    if (form.username.trim()) credentials.username = form.username.trim()
    if (form.password) credentials.password = form.password
    if (form.private_key.trim()) credentials.private_key = form.private_key.trim()
  } else if (form.connector_type === 'HTTP_API') {
    config_json.endpoint_url = form.endpoint_url.trim()
    config_json.http_method = form.http_method
    config_json.auth_type = form.auth_type
    config_json.api_key_header = form.api_key_header.trim() || 'X-API-Key'
    config_json.records_path = form.records_path.trim() || 'items'
    config_json.next_cursor_path = form.next_cursor_path.trim() || 'next_cursor'
    config_json.max_pages = Number(form.max_pages)
    config_json.date_offset_days = Number(form.date_offset_days)
    if (form.api_token.trim()) credentials.api_token = form.api_token.trim()
    if (form.api_key.trim()) credentials.api_key = form.api_key.trim()
  } else {
    config_json.payload_format = 'JSON'
  }
  return { config_json, credentials }
}

async function submitModal() {
  saving.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const { config_json, credentials } = buildConfigAndCreds()
    let saved: DataConnector
    if (modalMode.value === 'create') {
      saved = await createConnectorApi({
        data_source_id: form.data_source_id,
        mapping_template_id: form.mapping_template_id,
        name: form.name.trim(),
        connector_type: form.connector_type,
        config_json,
        credentials,
        schedule_cron: form.connector_type === 'WEBHOOK' ? null : form.schedule_cron.trim() || null,
        schedule_enabled: form.connector_type === 'WEBHOOK' ? false : form.schedule_enabled,
      })
      successMsg.value = `连接器「${saved.name}」已创建，凭据已通过 Fernet 加密存储。`
    } else if (editingTarget.value) {
      saved = await updateConnectorApi(editingTarget.value.id, {
        name: form.name.trim(),
        mapping_template_id: form.mapping_template_id,
        config_json,
        credentials: Object.keys(credentials).length > 0 ? credentials : undefined,
        rotate_webhook_secret: form.rotate_webhook_secret,
        schedule_cron: form.connector_type === 'WEBHOOK' ? null : form.schedule_cron.trim() || null,
        schedule_enabled: form.connector_type === 'WEBHOOK' ? false : form.schedule_enabled,
        is_active: form.is_active,
      })
      successMsg.value = `连接器「${saved.name}」配置已更新。`
    } else {
      return
    }

    if (saved.webhook_secret_once && saved.webhook_ingest_path) {
      revealedSecret.value = {
        name: saved.name,
        ingestPath: `${window.location.origin}${saved.webhook_ingest_path}`,
        secret: saved.webhook_secret_once,
      }
    }
    modalOpen.value = false
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '保存连接器失败')
  } finally {
    saving.value = false
  }
}

async function runTest(c: DataConnector) {
  testingId.value = c.id
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const res = await testConnectorApi(c.id)
    if (res.ok) {
      successMsg.value = `连接器「${c.name}」连通性探测通过：${JSON.stringify(res.detail)}`
    } else {
      errorMsg.value = `连接器「${c.name}」连通性探测失败：${res.detail?.error || JSON.stringify(res.detail)}`
    }
  } catch (err) {
    errorMsg.value = extractApiError(err, '连通性探测失败')
  } finally {
    testingId.value = null
  }
}

async function triggerNow(c: DataConnector, resumeRunId?: string) {
  triggeringId.value = c.id
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const run = await triggerConnectorApi(
      c.id,
      resumeRunId ? { resume_from_run_id: resumeRunId } : undefined
    )
    successMsg.value = resumeRunId
      ? `已发起断点续拉任务 ${formatShortId(run.id)}（状态：${getConnectorRunStatusMeta(run.status).label}）。`
      : `已触发拉取任务 ${formatShortId(run.id)}（状态：${getConnectorRunStatusMeta(run.status).label}）。`
    await load()
    if (runsDrawerOpen.value && activeConnector.value?.id === c.id) {
      await loadRuns()
    }
  } catch (err) {
    errorMsg.value = extractApiError(err, '触发拉取失败')
  } finally {
    triggeringId.value = null
  }
}

async function loadRuns() {
  if (!activeConnector.value) return
  runsLoading.value = true
  try {
    const res = await listConnectorRunsApi(activeConnector.value.id, {
      page: runsPage.value,
      page_size: runsPageSize.value,
    })
    runs.value = res.items
    runsTotal.value = res.total
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载连接器运行日志失败')
  } finally {
    runsLoading.value = false
  }
}

async function openRunsDrawer(c: DataConnector) {
  activeConnector.value = c
  runsPage.value = 1
  runsDrawerOpen.value = true
  await loadRuns()
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">自动化数据接入连接器</h1>
        <p class="page-desc">
          配置 SFTP 定时拉取、HTTP API 分页同步与 HMAC-SHA256 签名 Webhook，凭据由 MultiFernet 加密并全自动汇入标准对账管线。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn btn-outline" :disabled="loading" @click="load">刷新列表</button>
        <button v-if="canManage" class="btn btn-primary" @click="openCreateModal">+ 新增自动化连接器</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <!-- One-time Webhook Secret Reveal Banner -->
    <div v-if="revealedSecret" class="secret-banner">
      <div class="secret-banner-head">
        <strong>请立即保存 Webhook 签名密钥（仅展示一次）· {{ revealedSecret.name }}</strong>
        <button class="btn btn-ghost btn-sm" @click="revealedSecret = null">我已妥善保存</button>
      </div>
      <div class="secret-row">
        <span class="muted">推送地址：</span>
        <code class="mono">{{ revealedSecret.ingestPath }}</code>
        <button class="btn btn-outline btn-sm" @click="onCopy('url', revealedSecret.ingestPath)">
          {{ copiedKey === 'url' ? '已复制' : '复制地址' }}
        </button>
      </div>
      <div class="secret-row">
        <span class="muted">HMAC 密钥：</span>
        <code class="mono" style="color: #b91c1c; font-weight: 700">{{ revealedSecret.secret }}</code>
        <button class="btn btn-outline btn-sm" @click="onCopy('sec', revealedSecret.secret)">
          {{ copiedKey === 'sec' ? '已复制' : '复制密钥' }}
        </button>
      </div>
      <div class="muted" style="font-size: 12px; margin-top: 6px">
        签名头：<code>X-ReconcileX-Signature: v1=HMAC_SHA256(secret, "{timestamp}.{sha256(body)}")</code>，
        同时携带 <code>X-ReconcileX-Timestamp</code>（±300s 防重放）与 <code>X-ReconcileX-Event-Id</code>（幂等键）。
      </div>
    </div>

    <!-- 4 KPI Cards -->
    <div class="kpi-grid-4">
      <div class="kpi-card">
        <div class="kpi-label"><span>活跃连接器</span></div>
        <div class="kpi-value">{{ kpi.active }}</div>
        <div class="kpi-foot"><span>Fernet 加密凭据 · RLS 隔离</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>定时 Cron 调度开启</span><span class="badge badge-blue">Celery Beat</span></div>
        <div class="kpi-value">{{ kpi.scheduled }}</div>
        <div class="kpi-foot"><span>每 60s 自动巡检到期任务</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>主动拉取通道（SFTP / API）</span></div>
        <div class="kpi-value">{{ kpi.pullers }}</div>
        <div class="kpi-foot"><span>逐文件 / 逐页断点续拉</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>签名 Webhook 推送</span><span class="badge badge-green">HMAC-SHA256</span></div>
        <div class="kpi-value">{{ kpi.webhooks }}</div>
        <div class="kpi-foot"><span>±300s 防重放 · 事件幂等</span></div>
      </div>
    </div>

    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select v-model="filterType" class="select select-sm" style="width: 170px">
            <option value="">全部接入类型</option>
            <option value="SFTP">SFTP 定时拉取</option>
            <option value="HTTP_API">HTTP API 拉取</option>
            <option value="WEBHOOK">HMAC Webhook</option>
          </select>
          <input
            v-model="keyword"
            class="input input-sm"
            style="width: 230px"
            placeholder="搜索连接器名称..."
          />
          <label class="check-inline">
            <input v-model="includeInactive" type="checkbox" />
            <span>显示已停用</span>
          </label>
        </div>
        <span class="muted" style="font-size: 12.5px">共 {{ filteredConnectors.length }} 个连接器</span>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>连接器与数据源</th>
              <th>接入方式</th>
              <th>端点与加密凭据</th>
              <th>调度策略 / 下次执行</th>
              <th>最近运行状态</th>
              <th style="width: 245px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="c in filteredConnectors" :key="c.id">
              <td>
                <div class="cell-primary">
                  {{ c.name }}
                  <span v-if="!c.is_active" class="badge badge-gray" style="margin-left: 6px">已停用</span>
                </div>
                <div class="cell-sub">
                  {{ sourceMap[c.data_source_id]?.name || formatShortId(c.data_source_id) }} ·
                  模板 {{ templateMap[c.mapping_template_id]?.name || formatShortId(c.mapping_template_id) }}
                </div>
              </td>
              <td class="col-nowrap">
                <StatusBadge :meta="getConnectorTypeMeta(c.connector_type)" />
              </td>
              <td>
                <div class="cell-truncate mono" style="max-width: 250px; font-size: 12px" :title="endpointSummary(c)">
                  {{ endpointSummary(c) }}
                </div>
                <div class="cell-sub">
                  <span class="badge badge-gray" style="font-size: 11px">Fernet 加密</span>
                  <span style="margin-left: 6px">{{ credSummaryText(c) }}</span>
                </div>
              </td>
              <td class="col-nowrap">
                <template v-if="c.connector_type === 'WEBHOOK'">
                  <span class="badge badge-green">实时被动接收</span>
                </template>
                <template v-else-if="c.schedule_enabled && c.schedule_cron">
                  <div><code class="mono">{{ c.schedule_cron }}</code></div>
                  <div class="cell-sub">下次: {{ formatDateTime(c.next_run_at).slice(5, 16) }}</div>
                </template>
                <template v-else>
                  <span class="muted">仅手动触发</span>
                </template>
              </td>
              <td class="col-nowrap">
                <template v-if="c.last_run_status">
                  <StatusBadge :meta="getConnectorRunStatusMeta(c.last_run_status)" dot />
                  <div class="cell-sub muted">{{ formatDateTime(c.last_run_at).slice(5, 16) }}</div>
                </template>
                <span v-else class="muted">尚未运行</span>
              </td>
              <td class="col-nowrap">
                <div class="row-actions">
                  <button
                    v-if="canManage"
                    class="btn btn-outline btn-sm"
                    :disabled="testingId === c.id"
                    @click="runTest(c)"
                  >
                    {{ testingId === c.id ? '探测中' : '测试' }}
                  </button>
                  <button
                    v-if="canExecute && c.connector_type !== 'WEBHOOK' && c.is_active"
                    class="btn btn-primary btn-sm"
                    :disabled="triggeringId === c.id"
                    @click="triggerNow(c)"
                  >
                    {{ triggeringId === c.id ? '拉取中' : '立即拉取' }}
                  </button>
                  <button class="btn btn-outline btn-sm" @click="openRunsDrawer(c)">日志</button>
                  <button v-if="canManage" class="btn btn-ghost btn-sm" @click="openEditModal(c)">编辑</button>
                </div>
              </td>
            </tr>
            <tr v-if="!loading && filteredConnectors.length === 0">
              <td colspan="6" class="empty-state">
                <div class="empty-state-title">尚未配置自动化数据连接器</div>
                <div class="empty-state-desc">
                  点击右上角「新增自动化连接器」，接入 SFTP 账单服务器、HTTP 支付/ERP 接口或 HMAC 签名 Webhook。
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Create / Edit Connector Modal -->
    <ModalDialog
      :open="modalOpen"
      :title="modalMode === 'create' ? '新增自动化数据连接器' : '编辑连接器配置与调度'"
      subtitle="所有密码、SSH 私钥、API Token 与 Webhook 密钥均通过 MultiFernet 加密后落库"
      width="700px"
      @close="modalOpen = false"
    >
      <form id="connector-form" @submit.prevent="submitModal">
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">连接器名称 *</label>
            <input v-model="form.name" class="input" placeholder="如：支付宝日账单 SFTP 自动拉取" required />
          </div>
          <div class="form-group">
            <label class="field-label">接入协议类型 *</label>
            <select v-model="form.connector_type" class="select" :disabled="modalMode === 'edit'">
              <option value="SFTP">SFTP 服务器定时拉取</option>
              <option value="HTTP_API">HTTP API 分页接口拉取</option>
              <option value="WEBHOOK">HMAC-SHA256 签名 Webhook 推送</option>
            </select>
          </div>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">关联数据源 *</label>
            <select v-model="form.data_source_id" class="select" :disabled="modalMode === 'edit'" required>
              <option value="" disabled>请选择活跃数据源</option>
              <option v-for="s in sources.filter((x) => x.is_active)" :key="s.id" :value="s.id">
                {{ s.name }} ({{ s.code }})
              </option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">字段映射模板 *</label>
            <select v-model="form.mapping_template_id" class="select" required>
              <option value="" disabled>请选择该数据源对应的模板</option>
              <option v-for="t in availableTemplates" :key="t.id" :value="t.id">
                {{ t.name }} (v{{ t.version }} · {{ t.file_format }})
              </option>
            </select>
          </div>
        </div>

        <!-- SFTP fields -->
        <template v-if="form.connector_type === 'SFTP'">
          <div class="sec-divider">SFTP 服务器与加密认证</div>
          <div class="grid-3">
            <div class="form-group">
              <label class="field-label">SFTP 主机地址 *</label>
              <input v-model="form.host" class="input" placeholder="sftp.merchant.com" required />
            </div>
            <div class="form-group">
              <label class="field-label">端口</label>
              <input v-model.number="form.port" class="input" type="number" min="1" max="65535" />
            </div>
            <div class="form-group">
              <label class="field-label">登录用户名 *</label>
              <input v-model="form.username" class="input" placeholder="recon_sftp" required />
            </div>
          </div>
          <div class="grid-3">
            <div class="form-group">
              <label class="field-label">远程账单目录 *</label>
              <input v-model="form.remote_dir" class="input mono" placeholder="/bills/daily" required />
            </div>
            <div class="form-group">
              <label class="field-label">文件匹配通配符</label>
              <input v-model="form.file_glob" class="input mono" placeholder="*.csv" />
            </div>
            <div class="form-group">
              <label class="field-label">默认账单回溯天数 (T-N)</label>
              <input v-model.number="form.date_offset_days" class="input" type="number" min="0" max="30" />
            </div>
          </div>
          <div class="grid-2">
            <div class="form-group">
              <label class="field-label">
                登录密码 {{ modalMode === 'edit' ? '（留空保留原加密密码）' : '（与私钥二选一）' }}
              </label>
              <input v-model="form.password" class="input" type="password" placeholder="••••••" />
            </div>
            <div class="form-group">
              <label class="field-label">固定主机公钥指纹（防 MITM，可选）</label>
              <input v-model="form.host_key_fingerprint_sha256" class="input mono" placeholder="SHA256:..." />
            </div>
          </div>
          <div class="form-group">
            <label class="field-label">SSH 私钥 PEM（Ed25519 / RSA，可选，留空保留原值）</label>
            <textarea v-model="form.private_key" class="textarea mono" rows="2" placeholder="-----BEGIN OPENSSH PRIVATE KEY-----" />
          </div>
        </template>

        <!-- HTTP API fields -->
        <template v-else-if="form.connector_type === 'HTTP_API'">
          <div class="sec-divider">HTTP API 分页拉取配置（内置 SSRF 防护）</div>
          <div class="grid-2">
            <div class="form-group">
              <label class="field-label">接口 URL（生产强制 HTTPS）*</label>
              <input v-model="form.endpoint_url" class="input mono" placeholder="https://api.partner.com/v1/bills" required />
            </div>
            <div class="form-group">
              <label class="field-label">认证方式</label>
              <select v-model="form.auth_type" class="select">
                <option value="BEARER">Bearer Token</option>
                <option value="API_KEY">自定义 Header API Key</option>
                <option value="NONE">无认证</option>
              </select>
            </div>
          </div>
          <div v-if="form.auth_type === 'BEARER'" class="form-group">
            <label class="field-label">Bearer Token {{ modalMode === 'edit' ? '（留空保留原值）' : '' }}</label>
            <input v-model="form.api_token" class="input" type="password" placeholder="输入 API Bearer Token" />
          </div>
          <div v-if="form.auth_type === 'API_KEY'" class="grid-2">
            <div class="form-group">
              <label class="field-label">Header 名称</label>
              <input v-model="form.api_key_header" class="input mono" placeholder="X-API-Key" />
            </div>
            <div class="form-group">
              <label class="field-label">API Key {{ modalMode === 'edit' ? '（留空保留原值）' : '' }}</label>
              <input v-model="form.api_key" class="input" type="password" />
            </div>
          </div>
          <div class="grid-3">
            <div class="form-group">
              <label class="field-label">数据数组路径</label>
              <input v-model="form.records_path" class="input mono" placeholder="items" />
            </div>
            <div class="form-group">
              <label class="field-label">下一页游标路径</label>
              <input v-model="form.next_cursor_path" class="input mono" placeholder="next_cursor" />
            </div>
            <div class="form-group">
              <label class="field-label">单次最大翻页数</label>
              <input v-model.number="form.max_pages" class="input" type="number" min="1" max="100" />
            </div>
          </div>
        </template>

        <!-- WEBHOOK fields -->
        <template v-else>
          <div class="alert-info">
            创建后系统将自动生成租户专属推送地址与高强度 HMAC-SHA256 密钥（仅展示一次），外部系统推送账单时须校验时间戳防重放与事件幂等键。
          </div>
          <div v-if="modalMode === 'edit'" class="form-group">
            <label class="check-inline">
              <input v-model="form.rotate_webhook_secret" type="checkbox" />
              <span style="color: #b45309; font-weight: 600">立即轮换生成新的 Webhook HMAC 密钥（旧密钥即刻失效）</span>
            </label>
          </div>
        </template>

        <!-- Cron Schedule (SFTP & HTTP_API) -->
        <template v-if="form.connector_type !== 'WEBHOOK'">
          <div class="sec-divider">定时调度策略（UTC Cron）</div>
          <div class="grid-2">
            <div class="form-group">
              <label class="field-label">5 段 Cron 表达式</label>
              <input v-model="form.schedule_cron" class="input mono" placeholder="0 2 * * *" />
              <div class="preset-row">
                <button type="button" class="btn btn-ghost btn-sm" @click="form.schedule_cron = '0 2 * * *'">每日 02:00</button>
                <button type="button" class="btn btn-ghost btn-sm" @click="form.schedule_cron = '0 */6 * * *'">每 6 小时</button>
                <button type="button" class="btn btn-ghost btn-sm" @click="form.schedule_cron = '0 * * * *'">每小时</button>
              </div>
            </div>
            <div class="form-group" style="display: flex; align-items: center; padding-top: 18px">
              <label class="check-inline">
                <input v-model="form.schedule_enabled" type="checkbox" />
                <span>启用 Celery Beat 自动定时拉取</span>
              </label>
            </div>
          </div>
        </template>

        <div v-if="modalMode === 'edit'" class="form-group">
          <label class="check-inline">
            <input v-model="form.is_active" type="checkbox" />
            <span>保持连接器启用状态</span>
          </label>
        </div>
      </form>

      <template #footer>
        <button class="btn btn-outline" type="button" @click="modalOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="connector-form" :disabled="saving">
          {{ saving ? '加密保存中...' : modalMode === 'create' ? '确认创建连接器' : '保存变更' }}
        </button>
      </template>
    </ModalDialog>

    <!-- Run Logs & Checkpoints SlideDrawer -->
    <SlideDrawer
      :open="runsDrawerOpen"
      :title="activeConnector ? `运行日志与断点 · ${activeConnector.name}` : '运行日志'"
      :subtitle="activeConnector ? `${getConnectorTypeMeta(activeConnector.connector_type).label} · ${endpointSummary(activeConnector)}` : ''"
      width="860px"
      @close="runsDrawerOpen = false"
    >
      <template v-if="activeConnector" #header-actions>
        <span v-if="hasInFlightRuns" class="badge badge-blue">后台拉取中 · 自动刷新</span>
        <button
          v-if="canExecute && activeConnector.connector_type !== 'WEBHOOK' && activeConnector.is_active"
          class="btn btn-primary btn-sm"
          :disabled="triggeringId === activeConnector.id"
          @click="triggerNow(activeConnector)"
        >
          立即拉取
        </button>
      </template>

      <div class="card card-flush">
        <div class="table-wrap">
          <table class="table">
            <thead>
              <tr>
                <th>触发方式与时间</th>
                <th>状态</th>
                <th class="col-num">发现 / 入库 / 跳过</th>
                <th>断点前后快照</th>
                <th>产出批次 / 错误</th>
                <th style="width: 110px">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in runs" :key="r.id">
                <td class="col-nowrap">
                  <StatusBadge :meta="getTriggerModeMeta(r.trigger_mode)" />
                  <div class="cell-sub muted">{{ formatDateTime(r.created_at) }}</div>
                </td>
                <td class="col-nowrap"><StatusBadge :meta="getConnectorRunStatusMeta(r.status)" dot /></td>
                <td class="col-num">
                  <span>{{ r.files_discovered }}</span>
                  <span class="muted"> / </span>
                  <strong style="color: #059669">{{ r.files_ingested }}</strong>
                  <span class="muted"> / </span>
                  <span class="muted">{{ r.files_skipped }}</span>
                </td>
                <td style="font-size: 11.5px">
                  <div v-if="r.checkpoint_before" class="mono muted">
                    前: {{ JSON.stringify(r.checkpoint_before) }}
                  </div>
                  <div v-if="r.checkpoint_after" class="mono">
                    后: {{ JSON.stringify(r.checkpoint_after) }}
                  </div>
                </td>
                <td>
                  <div v-if="r.batches_created.length > 0">
                    <RouterLink to="/import-batches" style="font-size: 12px; font-weight: 600">
                      已入库 {{ r.batches_created.length }} 个批次 →
                    </RouterLink>
                  </div>
                  <div v-if="r.error_message" style="color: #b91c1c; font-size: 12px; margin-top: 3px">
                    {{ r.error_message }}
                  </div>
                  <span v-if="r.batches_created.length === 0 && !r.error_message" class="muted">-</span>
                </td>
                <td class="col-nowrap">
                  <button
                    v-if="
                      canExecute &&
                      activeConnector &&
                      activeConnector.connector_type !== 'WEBHOOK' &&
                      (r.status === 'FAILED' || r.status === 'PARTIAL_FAILED')
                    "
                    class="btn btn-outline btn-sm"
                    @click="triggerNow(activeConnector, r.id)"
                  >
                    断点续拉
                  </button>
                </td>
              </tr>
              <tr v-if="!runsLoading && runs.length === 0">
                <td colspan="6" class="empty-state">该连接器尚无运行日志记录</td>
              </tr>
            </tbody>
          </table>
        </div>
        <PaginationBar
          :total="runsTotal"
          :page="runsPage"
          :page-size="runsPageSize"
          @update:page="(p) => { runsPage = p; loadRuns() }"
          @update:page-size="(s) => { runsPageSize = s; runsPage = 1; loadRuns() }"
        />
      </div>
    </SlideDrawer>
  </AppLayout>
</template>

<style scoped>
.secret-banner {
  background: #fffbeb;
  border: 1px solid #f59e0b;
  border-radius: 10px;
  padding: 14px 18px;
  margin-bottom: 16px;
}

.secret-banner-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 8px;
  color: #92400e;
}

.secret-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 6px;
  font-size: 12.5px;
}

.sec-divider {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-secondary);
  margin: 14px 0 10px;
  padding-top: 12px;
  border-top: 1px solid var(--border-color);
}

.preset-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 6px;
}

.check-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
}
</style>
