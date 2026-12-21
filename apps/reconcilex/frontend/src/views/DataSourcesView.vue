<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  createDataSourceApi,
  listDataSourcesApi,
  updateDataSourceApi,
} from '@/api/dataCenter'
import { useAuthStore } from '@/stores/auth'
import type { DataSource } from '@/types/api'
import {
  extractApiError,
  formatDateTime,
  getIngestModeMeta,
  getSystemTypeMeta,
} from '@/utils/formatters'

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('datasource:manage'))

const items = ref<DataSource[]>([])
const loading = ref(false)
const includeInactive = ref(true)
const filterType = ref('')
const keyword = ref('')
const errorMsg = ref('')
const successMsg = ref('')

// Create modal
const createOpen = ref(false)
const creating = ref(false)
const createForm = reactive({
  code: '',
  name: '',
  system_type: 'ORDER' as 'ORDER' | 'PAYMENT' | 'ERP',
  ingest_mode: 'FILE' as 'FILE' | 'API' | 'SFTP',
  timezone: 'Asia/Shanghai',
  default_currency: 'CNY',
})

// Edit modal
const editOpen = ref(false)
const editing = ref(false)
const editingTarget = ref<DataSource | null>(null)
const editForm = reactive({
  name: '',
  ingest_mode: 'FILE' as 'FILE' | 'API' | 'SFTP',
  timezone: 'Asia/Shanghai',
  default_currency: 'CNY',
  is_active: true,
})

const filteredItems = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  return items.value.filter((ds) => {
    if (!includeInactive.value && !ds.is_active) return false
    if (filterType.value && ds.system_type !== filterType.value) return false
    if (q && !ds.code.toLowerCase().includes(q) && !ds.name.toLowerCase().includes(q)) return false
    return true
  })
})

const stats = computed(() => ({
  active: items.value.filter((i) => i.is_active).length,
  order: items.value.filter((i) => i.is_active && i.system_type === 'ORDER').length,
  payment: items.value.filter((i) => i.is_active && i.system_type === 'PAYMENT').length,
  erp: items.value.filter((i) => i.is_active && i.system_type === 'ERP').length,
  inactive: items.value.filter((i) => !i.is_active).length,
}))

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    items.value = await listDataSourcesApi(true)
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载数据源列表失败')
  } finally {
    loading.value = false
  }
}

function openCreateModal() {
  createForm.code = ''
  createForm.name = ''
  createForm.system_type = 'ORDER'
  createForm.ingest_mode = 'FILE'
  createForm.timezone = 'Asia/Shanghai'
  createForm.default_currency = 'CNY'
  createOpen.value = true
}

async function submitCreate() {
  creating.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await createDataSourceApi({
      code: createForm.code.trim().toUpperCase(),
      name: createForm.name.trim(),
      system_type: createForm.system_type,
      ingest_mode: createForm.ingest_mode,
      timezone: createForm.timezone.trim(),
      default_currency: createForm.default_currency.trim().toUpperCase(),
    })
    createOpen.value = false
    successMsg.value = '数据源已创建并启用'
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '创建数据源失败')
  } finally {
    creating.value = false
  }
}

function openEditModal(ds: DataSource) {
  editingTarget.value = ds
  editForm.name = ds.name
  editForm.ingest_mode = ds.ingest_mode
  editForm.timezone = ds.timezone
  editForm.default_currency = ds.default_currency
  editForm.is_active = ds.is_active
  editOpen.value = true
}

async function submitEdit() {
  if (!editingTarget.value) return
  editing.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await updateDataSourceApi(editingTarget.value.id, {
      name: editForm.name.trim(),
      ingest_mode: editForm.ingest_mode,
      timezone: editForm.timezone.trim(),
      default_currency: editForm.default_currency.trim().toUpperCase(),
      is_active: editForm.is_active,
    })
    editOpen.value = false
    successMsg.value = `数据源「${editForm.name.trim()}」配置已更新`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '更新数据源失败')
  } finally {
    editing.value = false
  }
}

async function toggleActive(ds: DataSource) {
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await updateDataSourceApi(ds.id, { is_active: !ds.is_active })
    successMsg.value = ds.is_active ? `已停用数据源 ${ds.name}` : `已重新启用数据源 ${ds.name}`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '更新数据源状态失败')
  }
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">数据源配置</h1>
        <p class="page-desc">统一接入电商订单系统、支付渠道与 ERP 业财账套，作为账单标准化与对账引擎的基准输入。</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-outline" :disabled="loading" @click="load">刷新列表</button>
        <button v-if="canManage" class="btn btn-primary" @click="openCreateModal">+ 新增数据源</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <div class="kpi-grid-4">
      <div class="kpi-card">
        <div class="kpi-label"><span>活跃数据源</span></div>
        <div class="kpi-value">{{ stats.active }}</div>
        <div class="kpi-foot"><span>已停用 {{ stats.inactive }} 个</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>电商订单系统</span><StatusBadge :meta="getSystemTypeMeta('ORDER')" /></div>
        <div class="kpi-value">{{ stats.order }}</div>
        <div class="kpi-foot"><span>OMS / 商城订单源</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>支付渠道系统</span><StatusBadge :meta="getSystemTypeMeta('PAYMENT')" /></div>
        <div class="kpi-value">{{ stats.payment }}</div>
        <div class="kpi-foot"><span>支付宝 / 微信 / 网关流水</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label"><span>ERP 业财系统</span><StatusBadge :meta="getSystemTypeMeta('ERP')" /></div>
        <div class="kpi-value">{{ stats.erp }}</div>
        <div class="kpi-foot"><span>金蝶 / 用友 / SAP 凭证</span></div>
      </div>
    </div>

    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select v-model="filterType" class="select select-sm" style="width: 170px">
            <option value="">全部系统类型</option>
            <option value="ORDER">电商订单系统</option>
            <option value="PAYMENT">支付渠道系统</option>
            <option value="ERP">ERP 业财系统</option>
          </select>
          <input
            v-model="keyword"
            class="input input-sm"
            style="width: 240px"
            placeholder="搜索数据源编码或名称..."
          />
          <label class="toggle-check">
            <input v-model="includeInactive" type="checkbox" />
            <span>显示已停用数据源</span>
          </label>
        </div>
        <span class="muted" style="font-size: 12.5px">共 {{ filteredItems.length }} 个数据源</span>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>数据源编码</th>
              <th>数据源名称</th>
              <th>系统类型</th>
              <th>接入方式</th>
              <th>源时区 / 币种</th>
              <th>运行状态</th>
              <th>创建时间</th>
              <th v-if="canManage" style="width: 160px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="ds in filteredItems" :key="ds.id">
              <td><code style="font-weight: 700">{{ ds.code }}</code></td>
              <td class="cell-primary">{{ ds.name }}</td>
              <td><StatusBadge :meta="getSystemTypeMeta(ds.system_type)" /></td>
              <td><StatusBadge :meta="getIngestModeMeta(ds.ingest_mode)" /></td>
              <td class="col-nowrap">{{ ds.timezone }} · <strong>{{ ds.default_currency }}</strong></td>
              <td>
                <StatusBadge
                  :label="ds.is_active ? '运行中' : '已停用'"
                  :tone="ds.is_active ? 'green' : 'gray'"
                  dot
                />
              </td>
              <td class="col-nowrap muted">{{ formatDateTime(ds.created_at) }}</td>
              <td v-if="canManage" class="col-nowrap">
                <div class="row-actions">
                  <button class="btn btn-outline btn-sm" @click="openEditModal(ds)">编辑</button>
                  <button
                    class="btn btn-sm"
                    :class="ds.is_active ? 'btn-danger-outline' : 'btn-outline'"
                    @click="toggleActive(ds)"
                  >
                    {{ ds.is_active ? '停用' : '启用' }}
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="filteredItems.length === 0">
              <td :colspan="canManage ? 8 : 7" class="empty-state">
                <div class="empty-state-title">暂无符合条件的数据源</div>
                <div class="empty-state-desc">点击右上角「新增数据源」快速接入电商订单、支付或 ERP 系统。</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Create Modal -->
    <ModalDialog
      :open="createOpen"
      title="新增系统数据源"
      subtitle="为当前租户注册业务数据源，用于后续字段映射、账单导入与规则配置"
      @close="createOpen = false"
    >
      <form id="create-ds-form" @submit.prevent="submitCreate">
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">数据源编码 *</label>
            <input v-model="createForm.code" class="input" placeholder="如：OMS_MAIN / PAY_ALIPAY" required />
            <div class="field-hint">同一租户内唯一，建议大写英文与下划线。</div>
          </div>
          <div class="form-group">
            <label class="field-label">数据源名称 *</label>
            <input v-model="createForm.name" class="input" placeholder="如：自营商城订单主库" required />
          </div>
        </div>
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">所属系统类型 *</label>
            <select v-model="createForm.system_type" class="select">
              <option value="ORDER">电商订单系统（ORDER）</option>
              <option value="PAYMENT">支付渠道系统（PAYMENT）</option>
              <option value="ERP">ERP 业财系统（ERP）</option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">默认接入方式 *</label>
            <select v-model="createForm.ingest_mode" class="select">
              <option value="FILE">文件账单导入（FILE）</option>
              <option value="SFTP">SFTP 定时拉取（SFTP）</option>
              <option value="API">API / Webhook 直连（API）</option>
            </select>
          </div>
        </div>
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">源系统时区</label>
            <input v-model="createForm.timezone" class="input" placeholder="Asia/Shanghai" required />
          </div>
          <div class="form-group">
            <label class="field-label">默认核算币种</label>
            <select v-model="createForm.default_currency" class="select">
              <option value="CNY">CNY · 人民币</option>
              <option value="USD">USD · 美元</option>
              <option value="HKD">HKD · 港币</option>
              <option value="EUR">EUR · 欧元</option>
            </select>
          </div>
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="createOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="create-ds-form" :disabled="creating">
          {{ creating ? '创建中...' : '确认创建' }}
        </button>
      </template>
    </ModalDialog>

    <!-- Edit Modal -->
    <ModalDialog
      :open="editOpen"
      title="编辑数据源配置"
      :subtitle="editingTarget ? `编码：${editingTarget.code}（编码创建后不可变更）` : ''"
      @close="editOpen = false"
    >
      <form id="edit-ds-form" @submit.prevent="submitEdit">
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">数据源名称 *</label>
            <input v-model="editForm.name" class="input" required />
          </div>
          <div class="form-group">
            <label class="field-label">接入方式 *</label>
            <select v-model="editForm.ingest_mode" class="select">
              <option value="FILE">文件账单导入（FILE）</option>
              <option value="SFTP">SFTP 定时拉取（SFTP）</option>
              <option value="API">API / Webhook 直连（API）</option>
            </select>
          </div>
        </div>
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">源系统时区</label>
            <input v-model="editForm.timezone" class="input" required />
          </div>
          <div class="form-group">
            <label class="field-label">默认币种</label>
            <select v-model="editForm.default_currency" class="select">
              <option value="CNY">CNY · 人民币</option>
              <option value="USD">USD · 美元</option>
              <option value="HKD">HKD · 港币</option>
              <option value="EUR">EUR · 欧元</option>
            </select>
          </div>
        </div>
        <div class="form-group">
          <label class="toggle-check">
            <input v-model="editForm.is_active" type="checkbox" />
            <span>启用该数据源（停用后历史账单与规则不受影响）</span>
          </label>
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="editOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="edit-ds-form" :disabled="editing">
          {{ editing ? '保存中...' : '保存变更' }}
        </button>
      </template>
    </ModalDialog>
  </AppLayout>
</template>

<style scoped>
.toggle-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
}
</style>
