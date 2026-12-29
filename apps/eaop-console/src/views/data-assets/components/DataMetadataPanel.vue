<template>
  <div class="data-panel">
    <div class="panel-toolbar">
      <div class="toolbar-left">
        <el-input
          v-model="filters.keyword"
          placeholder="搜索库/表名/描述..."
          clearable
          size="small"
          style="width: 190px"
          @keyup.enter="loadAssets"
        />
        <el-input
          v-model="filters.domain"
          placeholder="业务域 (如 finance)"
          clearable
          size="small"
          style="width: 140px"
          @keyup.enter="loadAssets"
        />
        <el-select
          v-model="filters.pii_level"
          placeholder="敏感分级"
          clearable
          size="small"
          style="width: 150px"
          @change="loadAssets"
        >
          <el-option label="全部敏感分级" value="" />
          <el-option v-for="lv in PII_LEVELS" :key="lv" :label="lv" :value="lv" />
        </el-select>
        <el-input
          v-model="filters.business_owner"
          placeholder="业务负责人"
          clearable
          size="small"
          style="width: 140px"
          @keyup.enter="loadAssets"
        />
        <el-button size="small" plain :loading="loading" @click="loadAssets">检索</el-button>
      </div>
      <div class="toolbar-right">
        <el-button
          type="primary"
          size="small"
          :disabled="isReadonly || !canManage"
          @click="openCreateDialog"
        >
          登记数据资产
        </el-button>
      </div>
    </div>

    <el-table :data="pagedAssets" v-loading="loading" size="small" border>
      <el-table-column prop="asset_qualified_name" label="资产全限定名 (DB.Schema.Table)" min-width="230" show-overflow-tooltip>
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.asset_qualified_name }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="asset_type" label="类型" width="90" />
      <el-table-column prop="domain" label="业务域" width="110" />
      <el-table-column prop="business_owner" label="业务负责人" width="120" show-overflow-tooltip />
      <el-table-column label="PII 敏感分级" width="140">
        <template #default="{ row }">
          <el-tag size="small" :type="piiLevelTag(row.pii_level)">{{ row.pii_level }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="字段数 / 版本" width="120">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.fields.length }} 字段 · v{{ row.current_version }}</span>
        </template>
      </el-table-column>
      <el-table-column label="更新时间" width="160">
        <template #default="{ row }">
          <span class="tabular-num">{{ formatDateTime(row.updated_at) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="180" fixed="right">
        <template #default="{ row }">
          <el-button size="small" link type="primary" @click="openVersionDrawer(row)">
            字段与版本
          </el-button>
          <el-button
            size="small"
            link
            type="warning"
            :disabled="isReadonly || !canManage"
            @click="openEditDialog(row)"
          >
            编辑变更
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="assets.length > pageSize" class="pagination-row">
      <el-pagination
        v-model:current-page="currentPage"
        :page-size="pageSize"
        :total="assets.length"
        layout="total, prev, pager, next"
        small
      />
    </div>

    <!-- Create Asset Dialog -->
    <el-dialog v-model="createDialogVisible" title="登记统一元数据资产" width="680px" destroy-on-close>
      <el-alert
        v-if="formError"
        :title="formError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="115px" size="small">
        <div class="form-grid-3">
          <el-form-item label="数据库名" required>
            <el-input v-model="createForm.database_name" placeholder="如 eaop_erp" />
          </el-form-item>
          <el-form-item label="Schema" required>
            <el-input v-model="createForm.schema_name" placeholder="public" />
          </el-form-item>
          <el-form-item label="表/数据集名" required>
            <el-input v-model="createForm.table_name" placeholder="如 orders_ledger" />
          </el-form-item>
        </div>
        <div class="form-grid-3">
          <el-form-item label="资产类型">
            <el-select v-model="createForm.asset_type" style="width: 100%">
              <el-option label="TABLE" value="TABLE" />
              <el-option label="VIEW" value="VIEW" />
              <el-option label="DATASET" value="DATASET" />
            </el-select>
          </el-form-item>
          <el-form-item label="业务域">
            <el-input v-model="createForm.domain" placeholder="finance / supplychain" />
          </el-form-item>
          <el-form-item label="PII 敏感分级">
            <el-select v-model="createForm.pii_level" style="width: 100%">
              <el-option v-for="lv in PII_LEVELS" :key="lv" :label="lv" :value="lv" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="业务负责人" required>
          <el-input v-model="createForm.business_owner" placeholder="如 财务数据管家" />
        </el-form-item>
        <el-form-item label="标签 (逗号分隔)">
          <el-input v-model="createForm.tagsText" placeholder="如 core, ledger, pci" />
        </el-form-item>
        <el-form-item label="资产说明">
          <el-input v-model="createForm.description" type="textarea" :rows="2" />
        </el-form-item>

        <div class="fields-header">
          <strong>字段定义与 PII 标签</strong>
          <el-button size="small" plain @click="addFieldRow">+ 添加字段</el-button>
        </div>
        <div v-for="(fld, idx) in createForm.fields" :key="idx" class="field-row">
          <el-input v-model="fld.field_name" placeholder="字段名" size="small" style="width: 130px" />
          <el-input v-model="fld.data_type" placeholder="类型 (如 varchar)" size="small" style="width: 110px" />
          <el-select v-model="fld.pii_tag" size="small" style="width: 120px">
            <el-option v-for="tag in PII_TAGS" :key="tag" :label="tag" :value="tag" />
          </el-select>
          <el-select v-model="fld.sensitivity_level" size="small" style="width: 135px">
            <el-option v-for="lv in PII_LEVELS" :key="lv" :label="lv" :value="lv" />
          </el-select>
          <el-checkbox v-model="fld.is_primary_key" size="small">PK</el-checkbox>
          <el-button size="small" link type="danger" @click="createForm.fields.splice(idx, 1)">删除</el-button>
        </div>
      </el-form>
      <template #footer>
        <el-button size="small" @click="createDialogVisible = false">取消</el-button>
        <el-button type="primary" size="small" :loading="submitting" @click="submitCreateAsset">提交登记</el-button>
      </template>
    </el-dialog>

    <!-- Edit Asset Dialog -->
    <el-dialog v-model="editDialogVisible" title="更新数据资产并生成版本快照" width="560px" destroy-on-close>
      <el-alert
        v-if="formError"
        :title="formError"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
      />
      <el-form label-width="110px" size="small">
        <el-form-item label="资产全名">
          <code class="eaop-code-pill">{{ editTarget?.asset_qualified_name }}</code>
        </el-form-item>
        <el-form-item label="业务负责人">
          <el-input v-model="editForm.business_owner" />
        </el-form-item>
        <el-form-item label="业务域">
          <el-input v-model="editForm.domain" />
        </el-form-item>
        <el-form-item label="PII 敏感分级">
          <el-select v-model="editForm.pii_level" style="width: 100%">
            <el-option v-for="lv in PII_LEVELS" :key="lv" :label="lv" :value="lv" />
          </el-select>
        </el-form-item>
        <el-form-item label="资产说明">
          <el-input v-model="editForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="变更说明" required>
          <el-input v-model="editForm.change_summary" placeholder="如 补充手机号字段 PII 分级标注" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="editDialogVisible = false">取消</el-button>
        <el-button type="primary" size="small" :loading="submitting" @click="submitEditAsset">保存新版本</el-button>
      </template>
    </el-dialog>

    <!-- Fields & Version History Drawer (Race-protected) -->
    <el-drawer v-model="drawerVisible" title="字段目录与版本变更抽屉" size="640px">
      <div v-loading="loadingDrawer">
        <template v-if="activeAsset">
          <el-descriptions :column="2" size="small" border>
            <el-descriptions-item label="资产全名" :span="2">
              <code class="eaop-code-pill">{{ activeAsset.asset_qualified_name }}</code>
            </el-descriptions-item>
            <el-descriptions-item label="业务负责人">{{ activeAsset.business_owner }}</el-descriptions-item>
            <el-descriptions-item label="当前版本">v{{ activeAsset.current_version }}</el-descriptions-item>
            <el-descriptions-item label="PII 分级">
              <el-tag size="small" :type="piiLevelTag(activeAsset.pii_level)">{{ activeAsset.pii_level }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="业务域">{{ activeAsset.domain }}</el-descriptions-item>
          </el-descriptions>

          <h4 class="section-heading" style="margin-top: 16px">字段清单与 PII 标签（{{ activeAsset.fields.length }}）</h4>
          <el-table :data="activeAsset.fields" size="small" border style="margin-top: 8px">
            <el-table-column prop="field_name" label="字段名" min-width="120" />
            <el-table-column prop="data_type" label="类型" width="100" />
            <el-table-column label="主键" width="60">
              <template #default="{ row }">{{ row.is_primary_key ? 'PK' : '—' }}</template>
            </el-table-column>
            <el-table-column label="PII 标签" width="110">
              <template #default="{ row }">
                <el-tag size="small" :type="row.pii_tag === 'NONE' ? 'info' : 'danger'">{{ row.pii_tag }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="敏感分级" width="125">
              <template #default="{ row }">
                <el-tag size="small" :type="piiLevelTag(row.sensitivity_level)">{{ row.sensitivity_level }}</el-tag>
              </template>
            </el-table-column>
          </el-table>

          <h4 class="section-heading" style="margin-top: 18px">版本变更历史（{{ activeVersions.length }}）</h4>
          <el-timeline style="margin-top: 10px; padding-left: 4px">
            <el-timeline-item
              v-for="ver in activeVersions"
              :key="ver.id"
              :timestamp="formatDateTime(ver.created_at)"
              placement="top"
            >
              <div class="version-card">
                <div class="version-head">
                  <strong>v{{ ver.version_number }}</strong>
                  <span>{{ ver.change_summary }}</span>
                </div>
                <pre class="snapshot-pre">{{ JSON.stringify(ver.schema_snapshot, null, 2) }}</pre>
              </div>
            </el-timeline-item>
          </el-timeline>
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
  createMetadataAssetApi,
  getMetadataAssetApi,
  listMetadataAssetVersionsApi,
  searchMetadataAssetsApi,
  updateMetadataAssetApi,
} from '@/api/dataPlatform'
import type {
  AssetFieldInput,
  AssetVersionRecord,
  MetadataAssetRecord,
  MetadataAssetType,
  PIILevel,
  PIITag,
} from '@/types/dataPlatform'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canManage: boolean
}>()

const emit = defineEmits<{
  (e: 'summary-updated', payload: { assetsTotal: number; restrictedPiiCount: number }): void
}>()

const PII_LEVELS: readonly PIILevel[] = ['PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'RESTRICTED_PII']
const PII_TAGS: readonly PIITag[] = ['NONE', 'PHONE', 'EMAIL', 'ID_CARD', 'BANK_CARD', 'NAME', 'ADDRESS', 'CREDENTIAL']
const pageSize = 10

const filters = reactive({
  keyword: '',
  domain: '',
  pii_level: '',
  business_owner: '',
})

const loading = ref(false)
const assets = ref<MetadataAssetRecord[]>([])
const currentPage = ref(1)

const pagedAssets = computed(() => {
  const start = (currentPage.value - 1) * pageSize
  return assets.value.slice(start, start + pageSize)
})

function piiLevelTag(level: string): 'info' | 'primary' | 'warning' | 'danger' {
  if (level === 'RESTRICTED_PII') return 'danger'
  if (level === 'CONFIDENTIAL') return 'warning'
  if (level === 'INTERNAL') return 'primary'
  return 'info'
}

async function loadAssets(): Promise<void> {
  loading.value = true
  try {
    assets.value = await searchMetadataAssetsApi(filters)
    currentPage.value = 1
    const restricted = assets.value.filter((a) => a.pii_level === 'RESTRICTED_PII').length
    emit('summary-updated', { assetsTotal: assets.value.length, restrictedPiiCount: restricted })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '检索元数据资产失败'))
  } finally {
    loading.value = false
  }
}

// Create Asset
const createDialogVisible = ref(false)
const submitting = ref(false)
const formError = ref('')
const createForm = reactive<{
  database_name: string
  schema_name: string
  table_name: string
  asset_type: MetadataAssetType
  domain: string
  business_owner: string
  pii_level: PIILevel
  description: string
  tagsText: string
  fields: AssetFieldInput[]
}>({
  database_name: '',
  schema_name: 'public',
  table_name: '',
  asset_type: 'TABLE',
  domain: 'general',
  business_owner: '',
  pii_level: 'INTERNAL',
  description: '',
  tagsText: '',
  fields: [],
})

function addFieldRow(): void {
  createForm.fields.push({
    field_name: '',
    data_type: 'varchar',
    nullable: true,
    is_primary_key: false,
    pii_tag: 'NONE',
    sensitivity_level: 'INTERNAL',
    description: '',
  })
}

function openCreateDialog(): void {
  if (props.isReadonly || !props.canManage) return
  formError.value = ''
  createForm.database_name = ''
  createForm.schema_name = 'public'
  createForm.table_name = ''
  createForm.asset_type = 'TABLE'
  createForm.domain = 'finance'
  createForm.business_owner = ''
  createForm.pii_level = 'INTERNAL'
  createForm.description = ''
  createForm.tagsText = ''
  createForm.fields = [
    {
      field_name: 'id',
      data_type: 'uuid',
      nullable: false,
      is_primary_key: true,
      pii_tag: 'NONE',
      sensitivity_level: 'INTERNAL',
      description: '主键',
    },
  ]
  createDialogVisible.value = true
}

async function submitCreateAsset(): Promise<void> {
  if (props.isReadonly || !props.canManage) return
  formError.value = ''
  if (!createForm.database_name.trim() || !createForm.table_name.trim() || !createForm.business_owner.trim()) {
    formError.value = '请填写数据库名、表名与业务负责人'
    return
  }
  const cleanFields = createForm.fields.filter((f) => f.field_name.trim() && f.data_type.trim())
  const tags = createForm.tagsText
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)

  submitting.value = true
  try {
    await createMetadataAssetApi({
      database_name: createForm.database_name.trim(),
      schema_name: createForm.schema_name.trim() || 'public',
      table_name: createForm.table_name.trim(),
      asset_type: createForm.asset_type,
      domain: createForm.domain.trim() || 'general',
      business_owner: createForm.business_owner.trim(),
      pii_level: createForm.pii_level,
      description: createForm.description.trim(),
      tags,
      fields: cleanFields,
    })
    ElMessage.success('元数据资产登记成功')
    createDialogVisible.value = false
    await loadAssets()
  } catch (err) {
    formError.value = extractErrorMessage(err, '登记元数据资产失败')
  } finally {
    submitting.value = false
  }
}

// Edit Asset
const editDialogVisible = ref(false)
const editTarget = ref<MetadataAssetRecord | null>(null)
const editForm = reactive<{
  business_owner: string
  domain: string
  pii_level: PIILevel
  description: string
  change_summary: string
}>({
  business_owner: '',
  domain: '',
  pii_level: 'INTERNAL',
  description: '',
  change_summary: '',
})

function openEditDialog(row: MetadataAssetRecord): void {
  if (props.isReadonly || !props.canManage) return
  formError.value = ''
  editTarget.value = row
  editForm.business_owner = row.business_owner
  editForm.domain = row.domain
  editForm.pii_level = (PII_LEVELS.includes(row.pii_level as PIILevel) ? row.pii_level : 'INTERNAL') as PIILevel
  editForm.description = row.description
  editForm.change_summary = ''
  editDialogVisible.value = true
}

async function submitEditAsset(): Promise<void> {
  if (!editTarget.value || props.isReadonly || !props.canManage) return
  formError.value = ''
  if (!editForm.change_summary.trim()) {
    formError.value = '请填写本次版本变更说明'
    return
  }
  submitting.value = true
  try {
    await updateMetadataAssetApi(editTarget.value.id, {
      business_owner: editForm.business_owner.trim(),
      domain: editForm.domain.trim(),
      pii_level: editForm.pii_level,
      description: editForm.description.trim(),
      change_summary: editForm.change_summary.trim(),
    })
    ElMessage.success('资产版本更新成功')
    editDialogVisible.value = false
    await loadAssets()
  } catch (err) {
    formError.value = extractErrorMessage(err, '更新资产版本失败')
  } finally {
    submitting.value = false
  }
}

// Race-protected Version Drawer
const drawerVisible = ref(false)
const loadingDrawer = ref(false)
const activeAsset = ref<MetadataAssetRecord | null>(null)
const activeVersions = ref<AssetVersionRecord[]>([])
let drawerRequestSeq = 0

async function openVersionDrawer(row: MetadataAssetRecord): Promise<void> {
  const reqSeq = ++drawerRequestSeq
  drawerVisible.value = true
  loadingDrawer.value = true
  activeAsset.value = null
  activeVersions.value = []
  try {
    const [detail, versions] = await Promise.all([
      getMetadataAssetApi(row.id),
      listMetadataAssetVersionsApi(row.id),
    ])
    if (reqSeq !== drawerRequestSeq) return
    activeAsset.value = detail
    activeVersions.value = versions
  } catch (err) {
    if (reqSeq !== drawerRequestSeq) return
    ElMessage.error(extractErrorMessage(err, '加载资产详情与版本历史失败'))
  } finally {
    if (reqSeq === drawerRequestSeq) {
      loadingDrawer.value = false
    }
  }
}

onMounted(() => {
  void loadAssets()
})

defineExpose({ loadAssets })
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

.form-grid-3 {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}

.fields-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin: 8px 0;
  font-size: 13px;
}

.field-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
  flex-wrap: wrap;
}

.pagination-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 6px;
}

.section-heading {
  margin: 4px 0 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.version-card {
  padding: 8px 10px;
  border-radius: 6px;
  background: rgba(15, 23, 42, 0.55);
  border: 1px solid var(--eaop-border-subtle);
}

.version-head {
  display: flex;
  gap: 10px;
  font-size: 12px;
  margin-bottom: 6px;
}

.snapshot-pre {
  margin: 0;
  font-size: 11px;
  max-height: 160px;
  overflow: auto;
  color: var(--eaop-text-secondary);
}
</style>
