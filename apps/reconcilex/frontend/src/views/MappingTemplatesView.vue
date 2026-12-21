<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ModalDialog from '@/components/ModalDialog.vue'
import MoneyText from '@/components/MoneyText.vue'
import SlideDrawer from '@/components/SlideDrawer.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  createMappingTemplateApi,
  listDataSourcesApi,
  listMappingTemplatesApi,
  previewMappingApi,
  updateMappingTemplateApi,
} from '@/api/dataCenter'
import { useAuthStore } from '@/stores/auth'
import type { DataSource, MappingPreviewResponse, MappingTemplate } from '@/types/api'
import {
  extractApiError,
  formatDateTime,
  getStandardStatusMeta,
  getSystemTypeMeta,
} from '@/utils/formatters'

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('datasource:manage'))

const sources = ref<DataSource[]>([])
const templates = ref<MappingTemplate[]>([])
const includeInactive = ref(true)
const filterSourceId = ref('')
const keyword = ref('')
const errorMsg = ref('')
const successMsg = ref('')

// Create Modal
const createOpen = ref(false)
const saving = ref(false)
const showAdvanced = ref(false)
const statusJsonMode = ref(false)
const statusJsonText = ref('')
const statusRows = ref<Array<{ raw: string; std: string }>>([
  { raw: 'SUCCESS', std: 'PAID' },
  { raw: 'REFUNDED', std: 'REFUNDED' },
  { raw: 'CLOSED', std: 'CANCELLED' },
])

// Rename Modal
const renameOpen = ref(false)
const renaming = ref(false)
const renameTarget = ref<MappingTemplate | null>(null)
const renameValue = ref('')

const form = reactive({
  data_source_id: '',
  name: '',
  file_format: 'CSV' as 'CSV' | 'XLSX' | 'JSON',
  header_row_index: 0,
  business_key: 'order_no',
  parent_business_key: '',
  external_ref_key: 'pay_trade_no',
  line_key: '',
  trans_type: '',
  gross_amount: 'amount',
  fee_amount: 'fee',
  biz_time: 'paid_at',
  raw_status: 'status',
  match_granularity: 'HEADER' as 'HEADER' | 'LINE',
  direction_column: '',
  refund_values_csv: 'REFUND,退款,退货,冲正',
})

// Preview & Detail Drawer
const drawerOpen = ref(false)
const activeTemplate = ref<MappingTemplate | null>(null)
const previewFile = ref<File | null>(null)
const previewLoading = ref(false)
const previewResult = ref<MappingPreviewResponse | null>(null)
const previewError = ref('')

const sourceMap = computed(() => {
  const m: Record<string, DataSource> = {}
  for (const s of sources.value) m[s.id] = s
  return m
})

const filteredTemplates = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  return templates.value.filter((t) => {
    if (!includeInactive.value && !t.is_active) return false
    if (filterSourceId.value && t.data_source_id !== filterSourceId.value) return false
    if (q && !t.name.toLowerCase().includes(q)) return false
    return true
  })
})

const COLUMN_LABEL_MAP: Record<string, string> = {
  business_key: '主业务单号 (business_key)',
  parent_business_key: '上级关联单号 (1:N / 拆单)',
  external_ref_key: '第三方流水号 (external_ref_key)',
  line_key: 'ERP 明细行键 (line_key)',
  detail_key: 'ERP 明细行键 (detail_key)',
  trans_type: '交易类型列 (trans_type)',
  gross_amount: '交易原额 (gross_amount)',
  fee_amount: '渠道手续费 (fee_amount)',
  biz_time: '业务发生时间 (biz_time)',
  raw_status: '源状态列 (raw_status)',
}

const STATUS_PRESETS: Record<string, Array<{ raw: string; std: string }>> = {
  ecommerce: [
    { raw: 'PAID', std: 'PAID' },
    { raw: 'SUCCESS', std: 'PAID' },
    { raw: 'REFUNDED', std: 'REFUNDED' },
    { raw: 'CLOSED', std: 'CANCELLED' },
  ],
  payment: [
    { raw: 'TRADE_SUCCESS', std: 'PAID' },
    { raw: 'SUCCESS', std: 'PAID' },
    { raw: 'REFUND', std: 'REFUNDED' },
    { raw: 'TRADE_CLOSED', std: 'CANCELLED' },
  ],
  erp: [
    { raw: 'POSTED', std: 'PAID' },
    { raw: 'AUDITED', std: 'PAID' },
    { raw: 'REVERSED', std: 'REFUNDED' },
    { raw: 'VOID', std: 'CANCELLED' },
  ],
}

function applyPreset(key: keyof typeof STATUS_PRESETS) {
  statusRows.value = STATUS_PRESETS[key].map((r) => ({ ...r }))
  syncRowsToJson()
}

function addStatusRow() {
  statusRows.value.push({ raw: '', std: 'PAID' })
}

function removeStatusRow(idx: number) {
  statusRows.value.splice(idx, 1)
}

function syncRowsToJson() {
  const obj: Record<string, string> = {}
  for (const r of statusRows.value) {
    if (r.raw.trim()) obj[r.raw.trim()] = r.std
  }
  statusJsonText.value = JSON.stringify(obj, null, 2)
}

function toggleJsonMode() {
  if (!statusJsonMode.value) {
    syncRowsToJson()
    statusJsonMode.value = true
  } else {
    try {
      const parsed = JSON.parse(statusJsonText.value || '{}') as Record<string, string>
      statusRows.value = Object.entries(parsed).map(([raw, std]) => ({ raw, std: String(std) }))
      statusJsonMode.value = false
    } catch {
      errorMsg.value = 'JSON 格式无效，请修正后再切换回可视化编辑'
    }
  }
}

async function load() {
  errorMsg.value = ''
  try {
    const [ds, tpls] = await Promise.all([listDataSourcesApi(true), listMappingTemplatesApi(undefined, true)])
    sources.value = ds
    templates.value = tpls
    if (!form.data_source_id && ds.length > 0) {
      form.data_source_id = ds[0].id
    }
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载字段映射模板失败')
  }
}

async function toggleTemplateActive(tpl: MappingTemplate) {
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await updateMappingTemplateApi(tpl.id, { is_active: !tpl.is_active })
    successMsg.value = tpl.is_active ? `已停用映射模板「${tpl.name}」` : `已重新启用映射模板「${tpl.name}」`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '更新模板状态失败')
  }
}

function openCreateModal(cloneFrom?: MappingTemplate) {
  errorMsg.value = ''
  showAdvanced.value = false
  statusJsonMode.value = false
  if (cloneFrom) {
    form.data_source_id = cloneFrom.data_source_id
    form.name = `${cloneFrom.name}_v${cloneFrom.version + 1}`
    form.file_format = cloneFrom.file_format
    form.header_row_index = cloneFrom.header_row_index
    form.business_key = cloneFrom.column_mappings.business_key || 'order_no'
    form.parent_business_key = cloneFrom.column_mappings.parent_business_key || ''
    form.external_ref_key = cloneFrom.column_mappings.external_ref_key || ''
    form.line_key = cloneFrom.column_mappings.line_key || cloneFrom.column_mappings.detail_key || ''
    form.trans_type = cloneFrom.column_mappings.trans_type || ''
    form.gross_amount = cloneFrom.column_mappings.gross_amount || 'amount'
    form.fee_amount = cloneFrom.column_mappings.fee_amount || ''
    form.biz_time = cloneFrom.column_mappings.biz_time || 'paid_at'
    form.raw_status = cloneFrom.column_mappings.raw_status || 'status'
    const sr = cloneFrom.sign_rules || {}
    form.match_granularity = String(sr.match_granularity || 'HEADER').toUpperCase() === 'LINE' ? 'LINE' : 'HEADER'
    form.direction_column = String(sr.direction_column || '')
    form.refund_values_csv = Array.isArray(sr.refund_values)
      ? (sr.refund_values as string[]).join(',')
      : 'REFUND,退款,退货,冲正'
    if (form.match_granularity === 'LINE' || form.direction_column || form.trans_type) {
      showAdvanced.value = true
    }
    const entries = Object.entries(cloneFrom.status_mappings || {})
    statusRows.value =
      entries.length > 0
        ? entries.map(([raw, std]) => ({ raw, std: String(std) }))
        : STATUS_PRESETS.ecommerce.map((r) => ({ ...r }))
    syncRowsToJson()
  } else {
    if (!form.data_source_id && sources.value.length > 0) {
      form.data_source_id = sources.value[0].id
    }
    form.name = ''
    form.line_key = ''
    form.trans_type = ''
    form.match_granularity = 'HEADER'
    form.direction_column = ''
    form.refund_values_csv = 'REFUND,退款,退货,冲正'
    applyPreset('ecommerce')
  }
  createOpen.value = true
}

function openRenameModal(tpl: MappingTemplate) {
  errorMsg.value = ''
  renameTarget.value = tpl
  renameValue.value = tpl.name
  renameOpen.value = true
}

async function submitRename() {
  if (!renameTarget.value || !renameValue.value.trim()) return
  renaming.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await updateMappingTemplateApi(renameTarget.value.id, { name: renameValue.value.trim() })
    renameOpen.value = false
    successMsg.value = `映射模板名称已更新为「${renameValue.value.trim()}」`
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '修改模板名称失败')
  } finally {
    renaming.value = false
  }
}

async function submitCreate() {
  saving.value = true
  errorMsg.value = ''
  successMsg.value = ''
  try {
    const column_mappings: Record<string, string> = {
      business_key: form.business_key.trim(),
      gross_amount: form.gross_amount.trim(),
      biz_time: form.biz_time.trim(),
      raw_status: form.raw_status.trim(),
    }
    if (form.parent_business_key.trim()) column_mappings.parent_business_key = form.parent_business_key.trim()
    if (form.external_ref_key.trim()) column_mappings.external_ref_key = form.external_ref_key.trim()
    if (form.line_key.trim()) column_mappings.line_key = form.line_key.trim()
    if (form.trans_type.trim()) column_mappings.trans_type = form.trans_type.trim()
    if (form.fee_amount.trim()) column_mappings.fee_amount = form.fee_amount.trim()

    let status_mappings: Record<string, string> = {}
    if (statusJsonMode.value) {
      status_mappings = JSON.parse(statusJsonText.value || '{}')
    } else {
      for (const r of statusRows.value) {
        if (r.raw.trim()) status_mappings[r.raw.trim()] = r.std
      }
    }

    const sign_rules: Record<string, unknown> = {}
    if (form.match_granularity === 'LINE') {
      sign_rules.match_granularity = 'LINE'
    }
    if (form.direction_column.trim()) {
      sign_rules.direction_column = form.direction_column.trim()
    }
    const refundVals = form.refund_values_csv
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    if (refundVals.length > 0 && showAdvanced.value) {
      sign_rules.refund_values = refundVals
    }

    await createMappingTemplateApi({
      data_source_id: form.data_source_id,
      name: form.name.trim(),
      file_format: form.file_format,
      header_row_index: Number(form.header_row_index),
      column_mappings,
      status_mappings,
      sign_rules,
    })
    createOpen.value = false
    successMsg.value = '字段映射模板已创建，可在右侧抽屉中直接上传样例文件试跑预览'
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '创建字段映射模板失败')
  } finally {
    saving.value = false
  }
}

function openDetailDrawer(tpl: MappingTemplate) {
  activeTemplate.value = tpl
  previewFile.value = null
  previewResult.value = null
  previewError.value = ''
  drawerOpen.value = true
}

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  previewFile.value = input.files?.[0] ?? null
}

async function runPreview() {
  if (!activeTemplate.value || !previewFile.value) return
  previewLoading.value = true
  previewError.value = ''
  try {
    previewResult.value = await previewMappingApi(activeTemplate.value.id, previewFile.value)
  } catch (err) {
    previewError.value = extractApiError(err, '标准化试跑失败，请检查文件格式与表头列名')
  } finally {
    previewLoading.value = false
  }
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">字段映射与标准化试跑</h1>
        <p class="page-desc">将不同电商、支付与 ERP 原始账单字段标准化为统一财务模型，支持不入库前 50 行试跑校验。</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-outline" @click="load">刷新列表</button>
        <button v-if="canManage" class="btn btn-primary" @click="openCreateModal()">+ 新建映射模板</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <section class="card card-flush">
      <div class="toolbar">
        <div class="toolbar-group">
          <select v-model="filterSourceId" class="select select-sm" style="width: 220px">
            <option value="">全部数据源</option>
            <option v-for="s in sources" :key="s.id" :value="s.id">{{ s.name }} ({{ s.code }})</option>
          </select>
          <input
            v-model="keyword"
            class="input input-sm"
            style="width: 240px"
            placeholder="搜索映射模板名称..."
          />
          <label style="display: inline-flex; align-items: center; gap: 6px; font-size: 13px; cursor: pointer">
            <input v-model="includeInactive" type="checkbox" />
            <span>显示已停用模板</span>
          </label>
        </div>
        <span class="muted" style="font-size: 12.5px">共 {{ filteredTemplates.length }} 个模板</span>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>模板名称</th>
              <th>所属数据源</th>
              <th>格式与表头</th>
              <th>版本</th>
              <th>字段映射概览</th>
              <th>状态字典数</th>
              <th>状态</th>
              <th style="width: 175px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="t in filteredTemplates" :key="t.id">
              <td>
                <div class="cell-primary">{{ t.name }}</div>
                <div class="cell-sub muted">{{ formatDateTime(t.created_at).slice(0, 16) }}</div>
              </td>
              <td>
                <div v-if="sourceMap[t.data_source_id]" class="source-cell">
                  <span>{{ sourceMap[t.data_source_id].name }}</span>
                  <StatusBadge :meta="getSystemTypeMeta(sourceMap[t.data_source_id].system_type)" />
                </div>
                <span v-else class="muted">{{ t.data_source_id.slice(0, 8) }}</span>
              </td>
              <td class="col-nowrap">
                <span class="badge badge-gray">{{ t.file_format }}</span>
                <span class="muted" style="margin-left: 6px; font-size: 12px">第 {{ t.header_row_index + 1 }} 行</span>
              </td>
              <td><span class="badge badge-blue">v{{ t.version }}</span></td>
              <td>
                <div class="key-pills">
                  <code>单号: {{ t.column_mappings.business_key || '-' }}</code>
                  <code>金额: {{ t.column_mappings.gross_amount || '-' }}</code>
                  <span class="muted" style="font-size: 12px">共 {{ Object.keys(t.column_mappings).length }} 项</span>
                </div>
              </td>
              <td class="col-nowrap">{{ Object.keys(t.status_mappings || {}).length }} 组状态</td>
              <td class="col-nowrap">
                <StatusBadge
                  :label="t.is_active ? '生效中' : '已停用'"
                  :tone="t.is_active ? 'green' : 'gray'"
                  dot
                />
              </td>
              <td>
                <div class="tpl-actions">
                  <button class="btn btn-outline btn-sm" @click="openDetailDrawer(t)">试跑</button>
                  <button v-if="canManage" class="btn btn-ghost btn-sm" @click="openRenameModal(t)">改名</button>
                  <button v-if="canManage" class="btn btn-ghost btn-sm" @click="openCreateModal(t)">克隆</button>
                  <button
                    v-if="canManage"
                    class="btn btn-sm"
                    :class="t.is_active ? 'btn-danger-outline' : 'btn-outline'"
                    @click="toggleTemplateActive(t)"
                  >
                    {{ t.is_active ? '停用' : '启用' }}
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="filteredTemplates.length === 0">
              <td colspan="8" class="empty-state">
                <div class="empty-state-title">暂无字段映射模板</div>
                <div class="empty-state-desc">点击右上角「新建映射模板」配置原始账单列名与标准字段的对应关系。</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Create Template Modal -->
    <ModalDialog
      :open="createOpen"
      title="新建字段映射模板"
      subtitle="配置账单原始列名、金额与时间字段，并通过可视化状态字典归一化业务状态"
      width="740px"
      @close="createOpen = false"
    >
      <form id="create-tpl-form" @submit.prevent="submitCreate">
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">关联数据源 *</label>
            <select v-model="form.data_source_id" class="select" required>
              <option v-for="s in sources" :key="s.id" :value="s.id">
                {{ s.name }} ({{ s.code }})
              </option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">模板名称 *</label>
            <input v-model="form.name" class="input" placeholder="如：支付宝日对账单标准模板" required />
          </div>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">账单文件格式 *</label>
            <select v-model="form.file_format" class="select">
              <option value="CSV">CSV 逗号分隔文本</option>
              <option value="XLSX">Excel 工作簿 (.xlsx)</option>
              <option value="JSON">JSON 结构化数组</option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">表头行索引（0 表示第 1 行）</label>
            <input v-model.number="form.header_row_index" class="input" type="number" min="0" max="50" />
          </div>
        </div>

        <div class="section-divider">核心业务字段映射</div>
        <div class="grid-2">
          <div class="form-group">
            <label class="field-label">主业务单号列名（business_key）*</label>
            <input v-model="form.business_key" class="input" placeholder="如：order_no" required />
          </div>
          <div class="form-group">
            <label class="field-label">交易原额列名（gross_amount）*</label>
            <input v-model="form.gross_amount" class="input" placeholder="如：amount" required />
          </div>
          <div class="form-group">
            <label class="field-label">交易时间列名（biz_time）*</label>
            <input v-model="form.biz_time" class="input" placeholder="如：paid_at" required />
          </div>
          <div class="form-group">
            <label class="field-label">源状态列名（raw_status）*</label>
            <input v-model="form.raw_status" class="input" placeholder="如：status" required />
          </div>
          <div class="form-group">
            <label class="field-label">手续费列名（fee_amount，可选）</label>
            <input v-model="form.fee_amount" class="input" placeholder="如：fee" />
          </div>
          <div class="form-group">
            <label class="field-label">上级关联单号（1:N 拆单/退款，可选）</label>
            <input v-model="form.parent_business_key" class="input" placeholder="如：parent_order_no" />
          </div>
          <div class="form-group">
            <label class="field-label">第三方流水号（external_ref_key，可选）</label>
            <input v-model="form.external_ref_key" class="input" placeholder="如：pay_trade_no" />
          </div>
          <div class="form-group">
            <label class="field-label">ERP 明细行号键（line_key，一单多行）</label>
            <input v-model="form.line_key" class="input" placeholder="如：line_no / detail_id" />
          </div>
        </div>

        <div class="section-divider-row">
          <span class="section-divider" style="margin: 0; border: none; padding: 0">
            高级匹配粒度与符号规则（可选）
          </span>
          <button type="button" class="btn btn-ghost btn-sm" @click="showAdvanced = !showAdvanced">
            {{ showAdvanced ? '收起高级项' : '展开配置' }}
          </button>
        </div>
        <div v-if="showAdvanced" class="grid-2" style="margin-bottom: 12px">
          <div class="form-group">
            <label class="field-label">对账匹配粒度（match_granularity）</label>
            <select v-model="form.match_granularity" class="select">
              <option value="HEADER">HEADER · 订单头级匹配（默认）</option>
              <option value="LINE">LINE · 明细行级匹配（需配置 line_key）</option>
            </select>
          </div>
          <div class="form-group">
            <label class="field-label">交易类型列名（trans_type，可选）</label>
            <input v-model="form.trans_type" class="input" placeholder="如：biz_type / trans_type" />
          </div>
          <div class="form-group">
            <label class="field-label">收支方向列名（direction_column，可选）</label>
            <input v-model="form.direction_column" class="input" placeholder="如：dc_flag（OUT/支出自动转负）" />
          </div>
          <div class="form-group">
            <label class="field-label">退款识别词（逗号分隔）</label>
            <input v-model="form.refund_values_csv" class="input" placeholder="REFUND,退款,退货,冲正" />
          </div>
        </div>

        <div class="section-divider-row">
          <span class="section-divider" style="margin: 0; border: none; padding: 0">业务状态字典映射</span>
          <div class="preset-btns">
            <button type="button" class="btn btn-ghost btn-sm" @click="applyPreset('ecommerce')">电商通用</button>
            <button type="button" class="btn btn-ghost btn-sm" @click="applyPreset('payment')">支付渠道</button>
            <button type="button" class="btn btn-ghost btn-sm" @click="applyPreset('erp')">ERP 凭证</button>
            <button type="button" class="btn btn-outline btn-sm" @click="toggleJsonMode">
              {{ statusJsonMode ? '切换可视化编辑' : '高级 JSON 模式' }}
            </button>
          </div>
        </div>

        <div v-if="!statusJsonMode" class="status-editor">
          <div v-for="(row, idx) in statusRows" :key="idx" class="status-row">
            <input v-model="row.raw" class="input input-sm" placeholder="源系统状态值，如 TRADE_SUCCESS" />
            <span class="muted">→</span>
            <select v-model="row.std" class="select select-sm">
              <option value="PAID">PAID · 已支付/有效</option>
              <option value="REFUNDED">REFUNDED · 已退款/冲正</option>
              <option value="CANCELLED">CANCELLED · 已取消/关闭</option>
              <option value="PENDING">PENDING · 处理中</option>
            </select>
            <button type="button" class="btn btn-ghost btn-sm" @click="removeStatusRow(idx)">删除</button>
          </div>
          <button type="button" class="btn btn-outline btn-sm" @click="addStatusRow">+ 添加状态映射行</button>
        </div>
        <div v-else>
          <textarea v-model="statusJsonText" class="textarea mono" rows="5" />
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="createOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="create-tpl-form" :disabled="saving">
          {{ saving ? '保存中...' : '保存映射模板' }}
        </button>
      </template>
    </ModalDialog>

    <!-- Rename Template Modal -->
    <ModalDialog
      :open="renameOpen"
      title="修改映射模板名称"
      :subtitle="renameTarget ? `当前版本 v${renameTarget.version}（修改名称不影响字段映射规则与历史批次）` : ''"
      width="460px"
      @close="renameOpen = false"
    >
      <form id="rename-tpl-form" @submit.prevent="submitRename">
        <div class="form-group">
          <label class="field-label">模板名称 *</label>
          <input v-model="renameValue" class="input" required />
        </div>
      </form>
      <template #footer>
        <button class="btn btn-outline" type="button" @click="renameOpen = false">取消</button>
        <button class="btn btn-primary" type="submit" form="rename-tpl-form" :disabled="renaming">
          {{ renaming ? '保存中...' : '确认修改' }}
        </button>
      </template>
    </ModalDialog>

    <!-- Template Detail & Dry-Run Drawer -->
    <SlideDrawer
      :open="drawerOpen"
      :title="activeTemplate?.name || '模板详情'"
      :subtitle="
        activeTemplate
          ? `格式 ${activeTemplate.file_format} · 版本 v${activeTemplate.version} · 表头第 ${activeTemplate.header_row_index + 1} 行`
          : ''
      "
      width="780px"
      @close="drawerOpen = false"
    >
      <div v-if="activeTemplate" class="stack-lg">
        <section>
          <div class="drawer-sec-title">字段映射定义</div>
          <div class="mapping-grid">
            <div v-for="(col, stdKey) in activeTemplate.column_mappings" :key="stdKey" class="mapping-kv">
              <span class="muted">{{ COLUMN_LABEL_MAP[stdKey] || stdKey }}</span>
              <code>{{ col }}</code>
            </div>
          </div>
        </section>

        <section>
          <div class="drawer-sec-title">状态归一化字典</div>
          <div class="dict-pills">
            <div v-for="(stdVal, rawKey) in activeTemplate.status_mappings" :key="rawKey" class="dict-chip">
              <code>{{ rawKey }}</code>
              <span class="muted">→</span>
              <StatusBadge :meta="getStandardStatusMeta(stdVal)" />
            </div>
          </div>
        </section>

        <section class="preview-box">
          <div class="drawer-sec-title">前 50 行标准化试跑预览（纯内存试跑，不落库）</div>
          <div class="preview-controls">
            <input type="file" accept=".csv,.xlsx,.json" class="input input-sm" @change="onFileChange" />
            <button
              class="btn btn-primary btn-sm"
              :disabled="!previewFile || previewLoading"
              @click="runPreview"
            >
              {{ previewLoading ? '正在试跑解析...' : '执行试跑校验' }}
            </button>
          </div>
          <div v-if="previewError" class="alert-error" style="margin-top: 10px">{{ previewError }}</div>

          <div v-if="previewResult" style="margin-top: 14px">
            <div class="preview-stats">
              <span class="badge badge-gray">总行数 {{ previewResult.total_rows }}</span>
              <span class="badge badge-green">有效行 {{ previewResult.valid_rows }}</span>
              <span class="badge badge-amber">重复行 {{ previewResult.duplicate_rows }}</span>
              <span class="badge badge-red">错误行 {{ previewResult.error_rows }}</span>
              <span style="margin-left: auto; font-size: 12.5px">
                预览净额: <MoneyText :amount="previewResult.total_amount" />
              </span>
            </div>

            <div v-if="previewResult.sample_errors.length > 0" class="alert-warning" style="margin-top: 10px">
              <div>
                <strong>发现解析错误样例：</strong>
                <div v-for="er in previewResult.sample_errors.slice(0, 5)" :key="er.row_number">
                  第 {{ er.row_number }} 行：{{ er.error }}
                </div>
              </div>
            </div>

            <div class="table-wrap" style="margin-top: 10px; border: 1px solid var(--border-color); border-radius: 8px">
              <table class="table">
                <thead>
                  <tr>
                    <th>行号</th>
                    <th>业务单号</th>
                    <th class="col-num">交易原额</th>
                    <th class="col-num">手续费</th>
                    <th class="col-num">标准净额</th>
                    <th>标准状态</th>
                    <th>业务日</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="r in previewResult.sample_rows" :key="r.raw_row_number">
                    <td class="muted">#{{ r.raw_row_number }}</td>
                    <td class="mono">{{ r.business_key }}</td>
                    <td class="col-num"><MoneyText :amount="r.gross_amount" /></td>
                    <td class="col-num"><MoneyText :amount="r.fee_amount" /></td>
                    <td class="col-num"><MoneyText :amount="r.net_amount" /></td>
                    <td><StatusBadge :meta="getStandardStatusMeta(r.standard_status)" /></td>
                    <td class="col-nowrap">{{ r.biz_date }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </section>
      </div>
    </SlideDrawer>
  </AppLayout>
</template>

<style scoped>
.source-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.key-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.section-divider {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--text-secondary);
  margin: 16px 0 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border-color);
}

.section-divider-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin: 16px 0 10px;
  padding-top: 12px;
  border-top: 1px solid var(--border-color);
}

.preset-btns {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.status-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
  background: #f8fafc;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 12px;
}

.status-row {
  display: grid;
  grid-template-columns: 1fr auto 1fr auto;
  align-items: center;
  gap: 8px;
}

.drawer-sec-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-main);
  margin-bottom: 10px;
}

.mapping-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.mapping-kv {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 11px;
  border: 1px solid var(--border-color);
  border-radius: 7px;
  background: #fafbfd;
  font-size: 12.5px;
}

.dict-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.dict-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 7px;
  border: 1px solid var(--border-color);
  background: #ffffff;
}

.preview-box {
  padding: 14px;
  border-radius: 9px;
  border: 1px solid var(--border-color);
  background: #fafbfd;
}

.preview-controls {
  display: flex;
  align-items: center;
  gap: 10px;
}

.preview-stats {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.tpl-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
</style>
