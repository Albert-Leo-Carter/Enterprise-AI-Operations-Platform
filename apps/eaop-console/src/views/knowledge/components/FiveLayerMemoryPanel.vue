<template>
  <div class="memory-panel">
    <el-alert
      v-if="!canReadMemory"
      title="当前账号缺少 ai:memory:read 权限，无法查看五层受控记忆（后端强制隔离）。"
      type="warning"
      show-icon
      :closable="false"
    />

    <template v-else>
      <!-- Layer Filter & Operations Bar -->
      <div class="memory-toolbar">
        <div class="filter-group">
          <el-select v-model="filters.memory_type" clearable placeholder="全部五层记忆" style="width: 210px" @change="loadMemories">
            <el-option v-for="layer in MEMORY_LAYERS" :key="layer.value" :label="layer.label" :value="layer.value" />
          </el-select>
          <el-input
            v-model="filters.session_id"
            placeholder="session_id (Layer 1)"
            clearable
            style="width: 170px"
            @keyup.enter="loadMemories"
          />
          <el-input
            v-model="filters.app_code"
            placeholder="app_code"
            clearable
            style="width: 130px"
            @keyup.enter="loadMemories"
          />
          <el-button size="small" plain :loading="loading" @click="loadMemories">查询</el-button>
        </div>

        <div class="action-group">
          <el-button
            size="small"
            type="primary"
            :disabled="!canWriteMemory || isReadonly"
            @click="openWriteDialog"
          >
            写入记忆
          </el-button>
          <el-button size="small" plain @click="retrieveDrawerVisible = true">语义检索测试</el-button>
          <el-button
            size="small"
            type="warning"
            plain
            :disabled="!canManageMemory || isReadonly"
            :loading="cleaning"
            @click="handleCleanupExpired"
          >
            清理过期 TTL
          </el-button>
          <el-button
            size="small"
            type="danger"
            plain
            :disabled="!canWriteMemory || isReadonly"
            @click="openEraseDialog"
          >
            隐私一键擦除
          </el-button>
          <el-button v-if="canReadAudits" size="small" plain @click="openAuditsDrawer">合规审计</el-button>
        </div>
      </div>

      <!-- 5-Layer Architecture Strip -->
      <div class="layer-strip">
        <div
          v-for="layer in MEMORY_LAYERS"
          :key="layer.value"
          class="layer-pill"
          :class="{ 'is-active': filters.memory_type === layer.value }"
          @click="toggleLayerFilter(layer.value)"
        >
          <div class="layer-pill-head">
            <span class="font-mono-code layer-code">{{ layer.short }}</span>
            <span class="layer-ttl">{{ layer.ttlHint }}</span>
          </div>
          <div class="layer-pill-name">{{ layer.title }}</div>
        </div>
      </div>

      <!-- Memory Records Table -->
      <el-table
        :data="memories"
        v-loading="loading"
        border
        empty-text="当前筛选条件下暂无已落库的受控记忆记录（Layer 1 短期会话请填写 session_id 查询）"
      >
        <el-table-column label="记忆层级" width="190">
          <template #default="{ row }">
            <el-tag size="small" :type="layerTagType(row.memory_type)" effect="plain">
              {{ row.memory_type }}
            </el-tag>
            <div class="meta-sub font-mono-code">{{ row.category }} · {{ row.source_type }}</div>
          </template>
        </el-table-column>
        <el-table-column label="脱敏内容 (PII / 凭据写入前自动脱敏)" min-width="260">
          <template #default="{ row }">
            <div class="mem-content">{{ row.content_redacted }}</div>
            <div class="meta-sub font-mono-code">
              <span v-if="row.app_code">app={{ row.app_code }} </span>
              <span v-if="row.business_key">biz={{ row.business_key }} </span>
              <span v-if="row.entity_key">entity={{ row.entity_key }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="置信 / 权重" width="120">
          <template #default="{ row }">
            <span class="font-mono-code tabular-num">
              {{ row.confidence.toFixed(2) }} / {{ row.importance_score.toFixed(2) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="TTL / 过期时间" width="175">
          <template #default="{ row }">
            <template v-if="row.expires_at">
              <el-tag size="small" :type="isExpired(row.expires_at) ? 'danger' : 'info'" effect="plain">
                {{ formatTtlStatus(row.expires_at) }}
              </el-tag>
              <div class="meta-sub font-mono-code tabular-num">{{ formatDateTime(row.expires_at) }}</div>
            </template>
            <el-tag v-else size="small" type="success" effect="plain">长期保留 (无 TTL)</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="165">
          <template #default="{ row }">
            <span class="font-mono-code tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90">
          <template #default="{ row }">
            <el-button
              size="small"
              text
              type="danger"
              :disabled="!canWriteMemory || isReadonly || row.memory_type === 'SHORT_TERM_SESSION'"
              @click="handleDeleteSingle(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <!-- Write Memory Dialog -->
    <el-dialog v-model="writeDialogVisible" title="写入受控记忆（写入前强制 PII/凭据脱敏）" width="580px" destroy-on-close>
      <el-form :model="writeForm" label-position="top">
        <div class="form-grid-2">
          <el-form-item label="记忆层级" required>
            <el-select v-model="writeForm.memory_type" style="width: 100%">
              <el-option v-for="layer in MEMORY_LAYERS" :key="layer.value" :label="layer.label" :value="layer.value" />
            </el-select>
          </el-form-item>
          <el-form-item label="分类 (category)">
            <el-select v-model="writeForm.category" style="width: 100%">
              <el-option label="SEMANTIC（语义事实）" value="SEMANTIC" />
              <el-option label="EPISODIC（情节经历）" value="EPISODIC" />
              <el-option label="PREFERENCE（用户偏好）" value="PREFERENCE" />
              <el-option label="POLICY（企业策略）" value="POLICY" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="记忆内容" required>
          <el-input
            v-model="writeForm.content"
            type="textarea"
            :rows="4"
            placeholder="输入记忆内容；手机号、邮箱、密钥等敏感字段将在持久化前自动脱敏"
          />
        </el-form-item>
        <div class="form-grid-3">
          <el-form-item v-if="writeForm.memory_type === 'SHORT_TERM_SESSION'" label="session_id" required>
            <el-input v-model="writeForm.session_id" placeholder="sess-001" />
          </el-form-item>
          <el-form-item label="app_code (可选)">
            <el-input v-model="writeForm.app_code" placeholder="reconcilex" />
          </el-form-item>
          <el-form-item label="TTL 秒数 (可选)">
            <el-input-number v-model="writeForm.ttl_seconds" :min="60" :max="31536000" style="width: 100%" />
          </el-form-item>
        </div>
        <div class="form-grid-2">
          <el-form-item label="business_key (可选)">
            <el-input v-model="writeForm.business_key" placeholder="如 order_recon_202612" />
          </el-form-item>
          <el-form-item label="重要度 (0.0 - 1.0)">
            <el-input-number
              v-model="writeForm.importance_score"
              :min="0"
              :max="1"
              :step="0.1"
              :precision="2"
              style="width: 100%"
            />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="writeDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="writing" @click="submitWriteForm">写入记忆</el-button>
      </template>
    </el-dialog>

    <!-- Privacy One-Click Erase Dialog -->
    <el-dialog v-model="eraseDialogVisible" title="隐私一键擦除（Right to be Forgotten）" width="520px" destroy-on-close>
      <el-alert
        title="该操作将同步物理擦除 PG16 持久化记忆与 Redis 短期会话记忆，并不可篡改记录至 ai_memory_audits 合规审计表。"
        type="error"
        show-icon
        :closable="false"
        style="margin-bottom: 14px"
      />
      <el-form :model="eraseForm" label-position="top">
        <el-form-item label="擦除层级（留空则擦除全部有权限的记忆层级）">
          <el-select v-model="eraseForm.memory_types" multiple clearable placeholder="全部授权层级" style="width: 100%">
            <el-option v-for="layer in MEMORY_LAYERS" :key="layer.value" :label="layer.label" :value="layer.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标用户 UUID（留空则擦除当前登录用户本人；非管理员禁止指定他人）">
          <el-input v-model="eraseForm.target_user_id" placeholder="留空表示本人" />
        </el-form-item>
        <el-form-item label="擦除原因（写入审计日志）" required>
          <el-input v-model="eraseForm.reason" placeholder="privacy_erasure" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="eraseDialogVisible = false">取消</el-button>
        <el-button type="danger" :loading="erasing" @click="submitEraseForm">确认一键擦除</el-button>
      </template>
    </el-dialog>

    <!-- Semantic Memory Retrieve Drawer -->
    <el-drawer v-model="retrieveDrawerVisible" title="跨授权层级记忆检索测试" size="560px">
      <el-form :model="retrieveForm" label-position="top">
        <el-form-item label="检索关键词 / 语义语句" required>
          <el-input v-model="retrieveForm.query" placeholder="输入检索问题或实体关键词" />
        </el-form-item>
        <div class="form-grid-2">
          <el-form-item label="限定层级（可选）">
            <el-select v-model="retrieveForm.memory_types" multiple collapse-tags clearable style="width: 100%">
              <el-option v-for="layer in MEMORY_LAYERS" :key="layer.value" :label="layer.short" :value="layer.value" />
            </el-select>
          </el-form-item>
          <el-form-item label="返回条数 (1-20)">
            <el-input-number v-model="retrieveForm.limit" :min="1" :max="20" style="width: 100%" />
          </el-form-item>
        </div>
        <el-button type="primary" :loading="retrieving" :disabled="!retrieveForm.query.trim()" @click="handleRetrieve">
          执行记忆检索
        </el-button>
      </el-form>
      <div class="retrieve-results">
        <el-empty v-if="retrievedRows.length === 0" description="暂无匹配记忆" :image-size="60" />
        <div v-for="item in retrievedRows" :key="item.id" class="retrieve-card">
          <div class="retrieve-head">
            <el-tag size="small" :type="layerTagType(item.memory_type)">{{ item.memory_type }}</el-tag>
            <span class="font-mono-code meta-sub">{{ formatDateTime(item.created_at) }}</span>
          </div>
          <div class="mem-content">{{ item.content_redacted }}</div>
        </div>
      </div>
    </el-drawer>

    <!-- Memory Audits Drawer -->
    <el-drawer v-model="auditsDrawerVisible" title="五层记忆合规审计（Append-Only）" size="720px">
      <el-table :data="audits" v-loading="loadingAudits" border empty-text="暂无记忆审计记录">
        <el-table-column prop="action" label="动作" width="130">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.action }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="memory_type" label="层级" width="180" />
        <el-table-column prop="affected_count" label="影响条数" width="90" />
        <el-table-column prop="trace_id" label="Trace ID" min-width="150" show-overflow-tooltip />
        <el-table-column label="时间" width="165">
          <template #default="{ row }">
            <span class="font-mono-code tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { extractErrorMessage } from '@/api/client'
import {
  cleanupMemoriesApi,
  deleteMemoryApi,
  eraseMemoriesApi,
  listMemoriesApi,
  listMemoryAuditsApi,
  retrieveMemoriesApi,
  writeMemoryApi,
} from '@/api/ragMemory'
import type { MemoryAuditRecord, MemoryLayerType, MemoryRecord } from '@/types/ragMemory'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  canReadMemory: boolean
  canWriteMemory: boolean
  canManageMemory: boolean
  canReadAudits: boolean
  isReadonly: boolean
}>()

const MEMORY_LAYERS: ReadonlyArray<{
  value: MemoryLayerType
  short: string
  title: string
  label: string
  ttlHint: string
}> = [
  {
    value: 'SHORT_TERM_SESSION',
    short: 'L1 SHORT_TERM',
    title: '短期会话记忆',
    label: 'L1 SHORT_TERM_SESSION (Redis)',
    ttlHint: 'Redis TTL',
  },
  {
    value: 'LONG_TERM_USER',
    short: 'L2 USER',
    title: '长期用户隔离记忆',
    label: 'L2 LONG_TERM_USER (本人隔离)',
    ttlHint: 'PG16 RLS',
  },
  {
    value: 'AGENT_RUN',
    short: 'L3 AGENT_RUN',
    title: 'Agent 运行记忆',
    label: 'L3 AGENT_RUN (执行上下文)',
    ttlHint: 'TTL 治理',
  },
  {
    value: 'BUSINESS_TASK',
    short: 'L4 BUSINESS',
    title: '业务任务记忆',
    label: 'L4 BUSINESS_TASK (业务主键)',
    ttlHint: 'TTL 治理',
  },
  {
    value: 'ENTERPRISE_KNOWLEDGE',
    short: 'L5 ENTERPRISE',
    title: '企业审批知识记忆',
    label: 'L5 ENTERPRISE_KNOWLEDGE (管理员)',
    ttlHint: '长期治理',
  },
]

const filters = reactive({
  memory_type: '' as string,
  session_id: '',
  app_code: '',
})

const memories = ref<MemoryRecord[]>([])
const loading = ref(false)
const cleaning = ref(false)

const writeDialogVisible = ref(false)
const writing = ref(false)
const writeForm = reactive({
  memory_type: 'LONG_TERM_USER' as MemoryLayerType,
  category: 'SEMANTIC',
  content: '',
  session_id: '',
  app_code: '',
  business_key: '',
  ttl_seconds: 86400 as number | undefined,
  importance_score: 0.6,
})

const eraseDialogVisible = ref(false)
const erasing = ref(false)
const eraseForm = reactive({
  memory_types: [] as MemoryLayerType[],
  target_user_id: '',
  reason: 'privacy_erasure',
})

const retrieveDrawerVisible = ref(false)
const retrieving = ref(false)
const retrievedRows = ref<MemoryRecord[]>([])
const retrieveForm = reactive({
  query: '',
  memory_types: [] as MemoryLayerType[],
  limit: 5,
})

const auditsDrawerVisible = ref(false)
const audits = ref<MemoryAuditRecord[]>([])
const loadingAudits = ref(false)

function layerTagType(layer: string): 'primary' | 'success' | 'warning' | 'info' | 'danger' {
  switch (layer) {
    case 'SHORT_TERM_SESSION':
      return 'warning'
    case 'LONG_TERM_USER':
      return 'primary'
    case 'ENTERPRISE_KNOWLEDGE':
      return 'success'
    default:
      return 'info'
  }
}

function isExpired(iso: string): boolean {
  return new Date(iso).getTime() <= Date.now()
}

function formatTtlStatus(iso: string): string {
  const diffSec = Math.floor((new Date(iso).getTime() - Date.now()) / 1000)
  if (diffSec <= 0) return '已过期 (待清理)'
  if (diffSec < 3600) return `剩余 ${Math.ceil(diffSec / 60)} 分钟`
  if (diffSec < 86400) return `剩余 ${Math.ceil(diffSec / 3600)} 小时`
  return `剩余 ${Math.ceil(diffSec / 86400)} 天`
}

function toggleLayerFilter(layer: MemoryLayerType): void {
  filters.memory_type = filters.memory_type === layer ? '' : layer
  void loadMemories()
}

async function loadMemories(): Promise<void> {
  if (!props.canReadMemory) return
  loading.value = true
  try {
    memories.value = await listMemoriesApi({
      memory_type: filters.memory_type || undefined,
      session_id: filters.session_id.trim() || undefined,
      app_code: filters.app_code.trim() || undefined,
      limit: 50,
    })
  } catch (err) {
    memories.value = []
    ElMessage.error(extractErrorMessage(err, '加载五层记忆列表失败'))
  } finally {
    loading.value = false
  }
}

function openWriteDialog(): void {
  Object.assign(writeForm, {
    memory_type: (filters.memory_type as MemoryLayerType) || 'LONG_TERM_USER',
    category: 'SEMANTIC',
    content: '',
    session_id: filters.session_id || '',
    app_code: filters.app_code || '',
    business_key: '',
    ttl_seconds: 86400,
    importance_score: 0.6,
  })
  writeDialogVisible.value = true
}

async function submitWriteForm(): Promise<void> {
  if (!writeForm.content.trim()) {
    ElMessage.warning('请填写记忆内容')
    return
  }
  if (writeForm.memory_type === 'SHORT_TERM_SESSION' && !writeForm.session_id.trim()) {
    ElMessage.warning('写入 Layer 1 短期会话记忆必须填写 session_id')
    return
  }
  writing.value = true
  try {
    await writeMemoryApi({
      memory_type: writeForm.memory_type,
      category: writeForm.category,
      content: writeForm.content.trim(),
      session_id: writeForm.session_id.trim() || null,
      app_code: writeForm.app_code.trim() || null,
      business_key: writeForm.business_key.trim() || null,
      ttl_seconds: writeForm.ttl_seconds || null,
      importance_score: writeForm.importance_score,
    })
    ElMessage.success('记忆已安全脱敏并写入')
    writeDialogVisible.value = false
    if (writeForm.memory_type === 'SHORT_TERM_SESSION' && writeForm.session_id.trim()) {
      filters.session_id = writeForm.session_id.trim()
      filters.memory_type = 'SHORT_TERM_SESSION'
    }
    await loadMemories()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '写入记忆失败'))
  } finally {
    writing.value = false
  }
}

async function handleDeleteSingle(row: MemoryRecord): Promise<void> {
  try {
    await ElMessageBox.confirm('确认物理删除该条记忆记录？', '删除记忆', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteMemoryApi(row.id)
    ElMessage.success('记忆已删除')
    await loadMemories()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '删除记忆失败'))
  }
}

async function handleCleanupExpired(): Promise<void> {
  cleaning.value = true
  try {
    const res = await cleanupMemoriesApi(filters.memory_type || undefined)
    ElMessage.success(`TTL 过期清理完成：物理清理 ${res.purged_count} 条过期记忆`)
    await loadMemories()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行 TTL 过期清理失败'))
  } finally {
    cleaning.value = false
  }
}

function openEraseDialog(): void {
  Object.assign(eraseForm, {
    memory_types: [],
    target_user_id: '',
    reason: 'privacy_erasure',
  })
  eraseDialogVisible.value = true
}

async function submitEraseForm(): Promise<void> {
  erasing.value = true
  try {
    const res = await eraseMemoriesApi({
      target_user_id: eraseForm.target_user_id.trim() || null,
      memory_types: eraseForm.memory_types.length > 0 ? eraseForm.memory_types : null,
      reason: eraseForm.reason.trim() || 'privacy_erasure',
    })
    ElMessage.success(
      `隐私一键擦除完成：已清除 PG16 ${res.erased_pg_count} 条记录、Redis ${res.erased_redis_keys} 个短期键`
    )
    eraseDialogVisible.value = false
    await loadMemories()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行隐私一键擦除失败'))
  } finally {
    erasing.value = false
  }
}

async function handleRetrieve(): Promise<void> {
  if (!retrieveForm.query.trim()) return
  retrieving.value = true
  try {
    retrievedRows.value = await retrieveMemoriesApi({
      query: retrieveForm.query.trim(),
      memory_types: retrieveForm.memory_types.length > 0 ? retrieveForm.memory_types : null,
      session_id: filters.session_id.trim() || null,
      app_code: filters.app_code.trim() || null,
      limit: retrieveForm.limit,
    })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行记忆检索失败'))
  } finally {
    retrieving.value = false
  }
}

async function openAuditsDrawer(): Promise<void> {
  auditsDrawerVisible.value = true
  loadingAudits.value = true
  try {
    audits.value = await listMemoryAuditsApi(50)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载记忆审计日志失败'))
  } finally {
    loadingAudits.value = false
  }
}

onMounted(() => {
  void loadMemories()
})
</script>

<style scoped>
.memory-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.memory-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.filter-group,
.action-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.layer-strip {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
  gap: 10px;
}

.layer-pill {
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(3, 7, 18, 0.45);
  cursor: pointer;
  transition: border-color 180ms ease, background 180ms ease;
}

.layer-pill:hover,
.layer-pill.is-active {
  border-color: var(--eaop-border-glow);
  background: rgba(19, 36, 68, 0.6);
}

.layer-pill-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11px;
  margin-bottom: 4px;
}

.layer-code {
  color: var(--eaop-cyan);
  font-weight: 700;
}

.layer-ttl {
  color: var(--eaop-text-muted);
}

.layer-pill-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.mem-content {
  font-size: 13px;
  color: var(--eaop-text-primary);
  line-height: 1.5;
  word-break: break-word;
}

.meta-sub {
  font-size: 11px;
  color: var(--eaop-text-muted);
  margin-top: 2px;
}

.form-grid-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.form-grid-3 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 12px;
}

.retrieve-results {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.retrieve-card {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(3, 7, 18, 0.5);
}

.retrieve-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}
</style>
