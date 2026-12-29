<template>
  <div class="data-panel">
    <div class="panel-toolbar">
      <div class="toolbar-left">
        <el-select
          v-model="connectorTypeFilter"
          placeholder="协议类型"
          clearable
          size="small"
          style="width: 140px"
          @change="loadConnectors"
        >
          <el-option label="全部协议" value="" />
          <el-option label="SFTP" value="SFTP" />
          <el-option label="HTTP" value="HTTP" />
          <el-option label="DB" value="DB" />
        </el-select>
        <el-button size="small" plain :loading="loadingConnectors" @click="refreshAll">
          刷新列表
        </el-button>
      </div>
      <div class="toolbar-right">
        <el-button
          type="primary"
          size="small"
          :disabled="isReadonly || !canManage"
          @click="openCreateDialog"
        >
          登记连接器
        </el-button>
      </div>
    </div>

    <el-alert
      type="info"
      show-icon
      :closable="false"
      class="security-hint"
      title="安全护栏：HTTP/SFTP/DB 端点强校验 SSRF 白名单（禁止内网/回环地址）；SFTP 连接器必须绑定 SHA256:/MD5: Host Key 指纹防 MITM；凭据经 MultiFernet 加密托管且永不回显；同步任务强制携带确定性幂等键。"
    />

    <h4 class="section-heading">已登记数据连接器（{{ connectors.length }}）</h4>
    <el-table :data="pagedConnectors" v-loading="loadingConnectors" size="small" border>
      <el-table-column prop="connector_code" label="连接器编码" min-width="150">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.connector_code }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="名称" min-width="150" show-overflow-tooltip />
      <el-table-column prop="connector_type" label="协议" width="90">
        <template #default="{ row }">
          <el-tag size="small" :type="connectorTypeTag(row.connector_type)">{{ row.connector_type }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="endpoint_url" label="端点地址" min-width="210" show-overflow-tooltip />
      <el-table-column label="指纹 / 驱动" min-width="170" show-overflow-tooltip>
        <template #default="{ row }">
          <span v-if="row.sftp_host_key_fingerprint" class="font-mono-code">
            {{ row.sftp_host_key_fingerprint }}
          </span>
          <span v-else-if="row.db_driver" class="font-mono-code">{{ row.db_driver }}</span>
          <span v-else class="muted-text">—</span>
        </template>
      </el-table-column>
      <el-table-column label="凭据" width="90">
        <template #default="{ row }">
          <el-tag size="small" :type="row.has_credentials ? 'success' : 'info'">
            {{ row.has_credentials ? '已加密' : '无' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="190" fixed="right">
        <template #default="{ row }">
          <el-button size="small" link type="primary" @click="openConnectorDrawer(row)">
            详情抽屉
          </el-button>
          <el-button
            size="small"
            link
            type="success"
            :disabled="isReadonly || !canExecute"
            @click="openSyncDialog(row)"
          >
            触发同步
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="connectors.length > pageSize" class="pagination-row">
      <el-pagination
        v-model:current-page="connectorPage"
        :page-size="pageSize"
        :total="connectors.length"
        layout="total, prev, pager, next"
        small
      />
    </div>

    <h4 class="section-heading" style="margin-top: 18px">同步任务执行记录（{{ syncRuns.length }}）</h4>
    <el-table :data="pagedSyncRuns" v-loading="loadingRuns" size="small" border>
      <el-table-column prop="idempotency_key" label="幂等键" min-width="190" show-overflow-tooltip>
        <template #default="{ row }">
          <span class="font-mono-code">{{ row.idempotency_key }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="status" label="状态" width="120">
        <template #default="{ row }">
          <el-tag size="small" :type="runStatusTag(row.status)">{{ row.status }}</el-tag>
          <el-tag v-if="row.idempotent_replay" size="small" type="info" style="margin-left: 4px">幂等重放</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="抓取 / 入库行数" width="140">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.records_fetched }} / {{ row.records_loaded }}</span>
        </template>
      </el-table-column>
      <el-table-column label="SHA-256 校验和" min-width="150" show-overflow-tooltip>
        <template #default="{ row }">
          <span class="font-mono-code">{{ row.checksum_sha256 ? row.checksum_sha256.slice(0, 16) : '—' }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="error_message" label="异常信息" min-width="180" show-overflow-tooltip>
        <template #default="{ row }">
          <span v-if="row.error_message" class="error-text">{{ row.error_message }}</span>
          <span v-else class="muted-text">—</span>
        </template>
      </el-table-column>
      <el-table-column label="开始时间" width="165">
        <template #default="{ row }">
          <span class="tabular-num">{{ formatDateTime(row.started_at) }}</span>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="syncRuns.length > pageSize" class="pagination-row">
      <el-pagination
        v-model:current-page="runsPage"
        :page-size="pageSize"
        :total="syncRuns.length"
        layout="total, prev, pager, next"
        small
      />
    </div>

    <!-- Create Connector Dialog -->
    <el-dialog v-model="createDialogVisible" title="登记数据连接器" width="580px" destroy-on-close>
      <el-alert
        v-if="createError"
        :title="createError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="130px" size="small">
        <el-form-item label="连接器编码" required>
          <el-input v-model="createForm.connector_code" placeholder="如 erp_sftp_orders" />
        </el-form-item>
        <el-form-item label="连接器名称" required>
          <el-input v-model="createForm.name" placeholder="如 集团 ERP SFTP 订单同步" />
        </el-form-item>
        <el-form-item label="协议类型" required>
          <el-radio-group v-model="createForm.connector_type">
            <el-radio-button value="HTTP">HTTP</el-radio-button>
            <el-radio-button value="SFTP">SFTP</el-radio-button>
            <el-radio-button value="DB">DB</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="端点地址" required>
          <el-input
            v-model="createForm.endpoint_url"
            :placeholder="
              createForm.connector_type === 'SFTP'
                ? 'sftp://sftp.partner.example.com:22/exports'
                : createForm.connector_type === 'DB'
                  ? 'postgresql://db.partner.example.com:5432/erp'
                  : 'https://api.partner.example.com/v1/orders'
            "
          />
          <div class="field-tip">严禁填写 127.0.0.1 / 10.x / 169.254.x 等内网或元数据地址（后端 SSRF 强阻断）。</div>
        </el-form-item>
        <el-form-item v-if="createForm.connector_type === 'SFTP'" label="SFTP Host 指纹" required>
          <el-input
            v-model="createForm.sftp_host_key_fingerprint"
            placeholder="SHA256:xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
          />
          <div class="field-tip">必填：格式为 SHA256:&lt;base64&gt; 或 MD5:&lt;16-byte-hex&gt;，防中间人攻击。</div>
        </el-form-item>
        <el-form-item v-if="createForm.connector_type === 'DB'" label="数据库驱动" required>
          <el-select v-model="createForm.db_driver" style="width: 100%">
            <el-option v-for="drv in DB_DRIVERS" :key="drv" :label="drv" :value="drv" />
          </el-select>
        </el-form-item>
        <el-form-item label="加密凭据 (JSON)">
          <el-input
            v-model="createForm.credentialsJson"
            type="textarea"
            :rows="2"
            placeholder='可选，例如 {"username":"sync_bot","token":"***"}（后端 MultiFernet 加密）'
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="createDialogVisible = false">取消</el-button>
        <el-button type="primary" size="small" :loading="submittingCreate" @click="submitCreateConnector">
          提交登记
        </el-button>
      </template>
    </el-dialog>

    <!-- Trigger Sync Dialog -->
    <el-dialog v-model="syncDialogVisible" title="触发确定性幂等同步任务" width="560px" destroy-on-close>
      <el-alert
        v-if="syncError"
        :title="syncError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="135px" size="small">
        <el-form-item label="目标连接器">
          <code class="eaop-code-pill">{{ syncTarget?.connector_code }}</code>
          <span style="margin-left: 8px">{{ syncTarget?.name }}</span>
        </el-form-item>
        <el-form-item label="幂等键" required>
          <div style="display: flex; gap: 8px; width: 100%">
            <el-input v-model="syncForm.idempotency_key" />
            <el-button size="small" plain @click="regenerateIdempotencyKey">重新生成</el-button>
          </div>
          <div class="field-tip">相同幂等键重复提交将安全返回历史同步结果（idempotent_replay=true）。</div>
        </el-form-item>
        <el-form-item v-if="syncTarget?.connector_type === 'SFTP'" label="对端 SFTP 指纹" required>
          <el-input
            v-model="syncForm.presented_sftp_fingerprint"
            placeholder="需与连接器绑定的 SFTP Host Key 指纹完全一致"
          />
        </el-form-item>
        <el-form-item v-if="syncTarget?.connector_type === 'HTTP'" label="HTTP 方法">
          <el-radio-group v-model="syncForm.http_method">
            <el-radio-button value="GET">GET</el-radio-button>
            <el-radio-button value="POST">POST</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="样例数据 (可选 JSON)">
          <el-input
            v-model="syncForm.sampleRecordsJson"
            type="textarea"
            :rows="3"
            placeholder='可选，例如 [{"order_id":"ORD-1","amount":"100.00"}]'
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="syncDialogVisible = false">取消</el-button>
        <el-button type="success" size="small" :loading="submittingSync" @click="submitTriggerSync">
          立即触发同步
        </el-button>
      </template>
    </el-dialog>

    <!-- Connector Detail Drawer (Race-protected) -->
    <el-drawer v-model="drawerVisible" title="连接器详情与关联同步流水" size="540px">
      <div v-loading="loadingDetail">
        <template v-if="activeConnector">
          <el-descriptions :column="1" size="small" border>
            <el-descriptions-item label="连接器 ID">
              <span class="font-mono-code">{{ activeConnector.id }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="编码 / 名称">
              {{ activeConnector.connector_code }} · {{ activeConnector.name }}
            </el-descriptions-item>
            <el-descriptions-item label="协议类型">{{ activeConnector.connector_type }}</el-descriptions-item>
            <el-descriptions-item label="端点地址">{{ activeConnector.endpoint_url }}</el-descriptions-item>
            <el-descriptions-item v-if="activeConnector.sftp_host_key_fingerprint" label="SFTP Host 指纹">
              <span class="font-mono-code">{{ activeConnector.sftp_host_key_fingerprint }}</span>
            </el-descriptions-item>
            <el-descriptions-item v-if="activeConnector.db_driver" label="DB 驱动">
              {{ activeConnector.db_driver }}
            </el-descriptions-item>
            <el-descriptions-item label="凭据状态">
              {{ activeConnector.has_credentials ? 'MultiFernet 已加密托管' : '未配置凭据' }}
            </el-descriptions-item>
            <el-descriptions-item label="创建时间">
              {{ formatDateTime(activeConnector.created_at) }}
            </el-descriptions-item>
          </el-descriptions>

          <h4 class="section-heading" style="margin-top: 16px">
            关联同步记录（{{ activeConnectorRuns.length }}）
          </h4>
          <el-table :data="activeConnectorRuns" size="small" border>
            <el-table-column prop="idempotency_key" label="幂等键" min-width="140" show-overflow-tooltip />
            <el-table-column prop="status" label="状态" width="100" />
            <el-table-column label="行数" width="80">
              <template #default="{ row }">{{ row.records_loaded }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { extractErrorMessage } from '@/api/client'
import {
  createConnectorApi,
  generateDataIdempotencyKey,
  getConnectorApi,
  listConnectorsApi,
  listSyncRunsApi,
  triggerConnectorSyncApi,
} from '@/api/dataPlatform'
import type { ConnectorRecord, ConnectorType, SyncJobRunRecord } from '@/types/dataPlatform'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canManage: boolean
  canExecute: boolean
}>()

const emit = defineEmits<{
  (e: 'summary-updated', payload: { connectorsTotal: number; syncRunsTotal: number }): void
}>()

const DB_DRIVERS = ['postgresql', 'mysql', 'oracle', 'mssql', 'clickhouse', 'duckdb'] as const
const pageSize = 10

const connectorTypeFilter = ref('')
const loadingConnectors = ref(false)
const loadingRuns = ref(false)
const connectors = ref<ConnectorRecord[]>([])
const syncRuns = ref<SyncJobRunRecord[]>([])
const connectorPage = ref(1)
const runsPage = ref(1)

const pagedConnectors = computed(() => {
  const start = (connectorPage.value - 1) * pageSize
  return connectors.value.slice(start, start + pageSize)
})

const pagedSyncRuns = computed(() => {
  const start = (runsPage.value - 1) * pageSize
  return syncRuns.value.slice(start, start + pageSize)
})

function connectorTypeTag(t: string): 'primary' | 'success' | 'warning' | 'info' {
  if (t === 'SFTP') return 'warning'
  if (t === 'DB') return 'success'
  return 'primary'
}

function runStatusTag(status: string): 'success' | 'danger' | 'warning' | 'info' {
  if (status === 'SUCCEEDED' || status === 'COMPLETED') return 'success'
  if (status === 'FAILED') return 'danger'
  if (status === 'RUNNING') return 'warning'
  return 'info'
}

async function loadConnectors(): Promise<void> {
  loadingConnectors.value = true
  try {
    connectors.value = await listConnectorsApi(connectorTypeFilter.value || undefined)
    connectorPage.value = 1
    emit('summary-updated', {
      connectorsTotal: connectors.value.length,
      syncRunsTotal: syncRuns.value.length,
    })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载连接器列表失败'))
  } finally {
    loadingConnectors.value = false
  }
}

async function loadSyncRuns(): Promise<void> {
  loadingRuns.value = true
  try {
    syncRuns.value = await listSyncRunsApi()
    runsPage.value = 1
    emit('summary-updated', {
      connectorsTotal: connectors.value.length,
      syncRunsTotal: syncRuns.value.length,
    })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载同步记录失败'))
  } finally {
    loadingRuns.value = false
  }
}

async function refreshAll(): Promise<void> {
  await Promise.all([loadConnectors(), loadSyncRuns()])
}

// Create Connector Dialog
const createDialogVisible = ref(false)
const submittingCreate = ref(false)
const createError = ref('')
const createForm = reactive<{
  connector_code: string
  name: string
  connector_type: ConnectorType
  endpoint_url: string
  sftp_host_key_fingerprint: string
  db_driver: string
  credentialsJson: string
}>({
  connector_code: '',
  name: '',
  connector_type: 'HTTP',
  endpoint_url: '',
  sftp_host_key_fingerprint: '',
  db_driver: 'postgresql',
  credentialsJson: '',
})

function openCreateDialog(): void {
  if (props.isReadonly || !props.canManage) return
  createError.value = ''
  createForm.connector_code = ''
  createForm.name = ''
  createForm.connector_type = 'HTTP'
  createForm.endpoint_url = ''
  createForm.sftp_host_key_fingerprint = ''
  createForm.db_driver = 'postgresql'
  createForm.credentialsJson = ''
  createDialogVisible.value = true
}

async function submitCreateConnector(): Promise<void> {
  if (props.isReadonly || !props.canManage) return
  createError.value = ''
  if (!createForm.connector_code.trim() || !createForm.name.trim() || !createForm.endpoint_url.trim()) {
    createError.value = '请完整填写连接器编码、名称与端点地址'
    return
  }
  if (createForm.connector_type === 'SFTP' && !createForm.sftp_host_key_fingerprint.trim()) {
    createError.value = 'SFTP 连接器必须提供 SHA256:... 或 MD5:... Host Key 指纹'
    return
  }

  let credentials: Record<string, unknown> | null = null
  if (createForm.credentialsJson.trim()) {
    try {
      const parsed = JSON.parse(createForm.credentialsJson)
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        createError.value = '凭据 JSON 必须为对象格式'
        return
      }
      credentials = parsed as Record<string, unknown>
    } catch {
      createError.value = '凭据 JSON 格式不合法'
      return
    }
  }

  submittingCreate.value = true
  try {
    await createConnectorApi({
      connector_code: createForm.connector_code.trim(),
      name: createForm.name.trim(),
      connector_type: createForm.connector_type,
      endpoint_url: createForm.endpoint_url.trim(),
      sftp_host_key_fingerprint:
        createForm.connector_type === 'SFTP' ? createForm.sftp_host_key_fingerprint.trim() : null,
      db_driver: createForm.connector_type === 'DB' ? createForm.db_driver : null,
      credentials,
    })
    ElMessage.success('连接器登记成功')
    createDialogVisible.value = false
    await loadConnectors()
  } catch (err) {
    createError.value = extractErrorMessage(err, '登记连接器失败')
  } finally {
    submittingCreate.value = false
  }
}

// Trigger Sync Dialog
const syncDialogVisible = ref(false)
const submittingSync = ref(false)
const syncError = ref('')
const syncTarget = ref<ConnectorRecord | null>(null)
const syncForm = reactive<{
  idempotency_key: string
  presented_sftp_fingerprint: string
  http_method: 'GET' | 'POST'
  sampleRecordsJson: string
}>({
  idempotency_key: '',
  presented_sftp_fingerprint: '',
  http_method: 'GET',
  sampleRecordsJson: '',
})

function regenerateIdempotencyKey(): void {
  const code = syncTarget.value?.connector_code || 'sync'
  syncForm.idempotency_key = generateDataIdempotencyKey(`sync-${code}`)
}

function openSyncDialog(row: ConnectorRecord): void {
  if (props.isReadonly || !props.canExecute) return
  syncTarget.value = row
  syncError.value = ''
  syncForm.idempotency_key = generateDataIdempotencyKey(`sync-${row.connector_code}`)
  syncForm.presented_sftp_fingerprint = row.sftp_host_key_fingerprint || ''
  syncForm.http_method = 'GET'
  syncForm.sampleRecordsJson = ''
  syncDialogVisible.value = true
}

async function submitTriggerSync(): Promise<void> {
  if (!syncTarget.value || props.isReadonly || !props.canExecute) return
  syncError.value = ''
  let sampleRecords: Record<string, unknown>[] | null = null
  if (syncForm.sampleRecordsJson.trim()) {
    try {
      const parsed = JSON.parse(syncForm.sampleRecordsJson)
      if (!Array.isArray(parsed)) {
        syncError.value = '样例数据必须为 JSON 数组'
        return
      }
      sampleRecords = parsed as Record<string, unknown>[]
    } catch {
      syncError.value = '样例数据 JSON 解析失败'
      return
    }
  }

  submittingSync.value = true
  try {
    const run = await triggerConnectorSyncApi(syncTarget.value.id, {
      idempotency_key: syncForm.idempotency_key.trim(),
      presented_sftp_fingerprint:
        syncTarget.value.connector_type === 'SFTP' ? syncForm.presented_sftp_fingerprint.trim() || null : null,
      http_method: syncForm.http_method,
      sample_records: sampleRecords,
    })
    ElMessage.success(
      run.idempotent_replay ? `幂等重放成功（状态：${run.status}）` : `同步任务完成（入库 ${run.records_loaded} 行）`
    )
    syncDialogVisible.value = false
    await loadSyncRuns()
  } catch (err) {
    syncError.value = extractErrorMessage(err, '触发同步失败')
  } finally {
    submittingSync.value = false
  }
}

// Race-protected Detail Drawer
const drawerVisible = ref(false)
const loadingDetail = ref(false)
const activeConnector = ref<ConnectorRecord | null>(null)
const activeConnectorRuns = ref<SyncJobRunRecord[]>([])
let detailRequestSeq = 0

async function openConnectorDrawer(row: ConnectorRecord): Promise<void> {
  const reqSeq = ++detailRequestSeq
  drawerVisible.value = true
  loadingDetail.value = true
  activeConnector.value = null
  activeConnectorRuns.value = []
  try {
    const [detail, runs] = await Promise.all([getConnectorApi(row.id), listSyncRunsApi(row.id)])
    if (reqSeq !== detailRequestSeq) return
    activeConnector.value = detail
    activeConnectorRuns.value = runs
  } catch (err) {
    if (reqSeq !== detailRequestSeq) return
    ElMessage.error(extractErrorMessage(err, '加载连接器详情失败'))
  } finally {
    if (reqSeq === detailRequestSeq) {
      loadingDetail.value = false
    }
  }
}

onMounted(() => {
  void refreshAll()
})

defineExpose({ refreshAll })
</script>

<style scoped>
.data-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.section-heading {
  margin: 4px 0 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.field-tip {
  font-size: 11px;
  color: var(--eaop-text-muted);
  margin-top: 4px;
  line-height: 1.4;
}

.pagination-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 6px;
}

.muted-text {
  color: var(--eaop-text-muted);
}

.error-text {
  color: #f87171;
  font-size: 12px;
}
</style>
