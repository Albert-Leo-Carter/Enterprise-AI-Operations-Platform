<template>
  <div class="kb-panel">
    <div class="panel-toolbar">
      <div class="toolbar-info">
        <span class="toolbar-count font-mono-code">知识库: {{ knowledgeBases.length }}</span>
        <span v-if="selectedKb" class="toolbar-selected">
          当前选中: <strong>{{ selectedKb.name }}</strong> (<code>{{ selectedKb.code }}</code>)
        </span>
      </div>
      <div class="toolbar-actions">
        <el-button size="small" plain :loading="loadingKbs" @click="emit('refresh-kbs')">刷新知识库</el-button>
        <el-button
          size="small"
          type="primary"
          :disabled="!canManageKb || isReadonly"
          @click="openCreateKbDialog"
        >
          新建知识库
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="!canReadKb"
      title="当前账号缺少 ai:kb:read 权限，无法读取租户知识库与文档（后端强校验）。"
      type="warning"
      show-icon
      :closable="false"
    />

    <template v-else>
      <el-table
        :data="knowledgeBases"
        v-loading="loadingKbs"
        border
        highlight-current-row
        row-key="id"
        empty-text="当前租户暂无已创建的知识库（点击右上角「新建知识库」创建真实知识库）"
        @current-change="handleSelectKb"
      >
        <el-table-column prop="name" label="知识库名称" min-width="180">
          <template #default="{ row }">
            <div class="kb-name-cell">
              <strong>{{ row.name }}</strong>
              <code class="eaop-code-pill">{{ row.code }}</code>
            </div>
            <div v-if="row.description" class="kb-desc-line">{{ row.description }}</div>
          </template>
        </el-table-column>
        <el-table-column label="访问权限范围 (ACL)" width="150">
          <template #default="{ row }">
            <el-tag size="small" :type="scopeTagType(row.visibility_scope)" effect="plain">
              {{ row.visibility_scope }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="向量后端 / Embedding" min-width="190">
          <template #default="{ row }">
            <div class="font-mono-code meta-line">{{ row.vector_backend }}</div>
            <div class="meta-sub font-mono-code">{{ row.embedding_model_code }}</div>
          </template>
        </el-table-column>
        <el-table-column label="切片策略" width="140">
          <template #default="{ row }">
            <span class="font-mono-code tabular-num">{{ row.chunk_size }} / {{ row.chunk_overlap }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'info'">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="190">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button size="small" text type="primary" @click.stop="selectKbAndLoadDocs(row)">文档</el-button>
              <el-button
                size="small"
                text
                :disabled="!canManageKb || isReadonly"
                @click.stop="openEditKbDialog(row)"
              >
                编辑
              </el-button>
              <el-button
                size="small"
                text
                type="danger"
                :disabled="!canManageKb || isReadonly"
                @click.stop="handleDeleteKb(row)"
              >
                删除
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <!-- Documents Section for Selected KB -->
      <div class="docs-section">
        <div class="docs-header">
          <div>
            <h3 class="docs-title">
              文档入库与切片管理
              <code v-if="selectedKb" class="eaop-code-pill">{{ selectedKb.code }}</code>
            </h3>
            <p class="docs-sub">
              支持 MD / TXT / JSON / CSV / HTML / PDF / DOCX / XLSX；同库 SHA-256 幂等防重，短事务提交后调用 M3 Embedding 向量化。
            </p>
          </div>
          <div class="toolbar-actions">
            <el-button
              size="small"
              plain
              :disabled="!selectedKb"
              :loading="loadingDocs"
              @click="selectedKb && loadDocuments(selectedKb.id)"
            >
              刷新文档
            </el-button>
            <el-button
              size="small"
              type="primary"
              :disabled="!selectedKb || !canManageKb || isReadonly"
              @click="openIngestDialog"
            >
              上传 / 入库文档
            </el-button>
          </div>
        </div>

        <el-table
          :data="documents"
          v-loading="loadingDocs"
          border
          :empty-text="
            selectedKb
              ? '该知识库尚未入库任何文档（严禁展示虚构文档或切片）'
              : '请先在上方列表中选择一个知识库以查看其文档与切片'
          "
        >
          <el-table-column prop="filename" label="文档名称" min-width="200">
            <template #default="{ row }">
              <strong>{{ row.filename }}</strong>
              <div class="meta-sub font-mono-code">SHA256: {{ row.sha256_hash.slice(0, 12) }}…</div>
            </template>
          </el-table-column>
          <el-table-column prop="file_type" label="格式" width="90">
            <template #default="{ row }">
              <el-tag size="small" effect="plain">{{ row.file_type.toUpperCase() }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="大小" width="100">
            <template #default="{ row }">
              <span class="font-mono-code tabular-num">{{ formatBytes(row.file_size_bytes) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="chunk_count" label="Chunk 数" width="100">
            <template #default="{ row }">
              <span class="font-mono-code tabular-num">{{ row.chunk_count }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="status" label="索引状态" width="120">
            <template #default="{ row }">
              <el-tag size="small" :type="docStatusType(row.status)">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="入库时间" width="170">
            <template #default="{ row }">
              <span class="font-mono-code tabular-num">{{ formatDateTime(row.created_at) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <div class="row-actions">
                <el-button size="small" text type="primary" @click="openChunkDrawer(row)">查看切片</el-button>
                <el-button
                  size="small"
                  text
                  type="danger"
                  :disabled="!canManageKb || isReadonly"
                  @click="handleDeleteDocument(row)"
                >
                  删除
                </el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </template>

    <!-- Create / Edit Knowledge Base Dialog -->
    <el-dialog
      v-model="kbDialogVisible"
      :title="editingKb ? `编辑知识库 · ${editingKb.code}` : '新建租户知识库'"
      width="560px"
      destroy-on-close
    >
      <el-form :model="kbForm" label-position="top">
        <div class="form-grid-2">
          <el-form-item label="知识库编码 (code)" required>
            <el-input
              v-model="kbForm.code"
              :disabled="Boolean(editingKb)"
              placeholder="如 finance_sop_kb"
            />
          </el-form-item>
          <el-form-item label="知识库名称" required>
            <el-input v-model="kbForm.name" placeholder="如 集团财务对账制度库" />
          </el-form-item>
        </div>
        <el-form-item label="描述说明">
          <el-input v-model="kbForm.description" type="textarea" :rows="2" placeholder="说明知识库覆盖的业务制度或 SOP 范围" />
        </el-form-item>
        <div class="form-grid-2">
          <el-form-item label="访问权限范围 (ACL)">
            <el-select v-model="kbForm.visibility_scope" style="width: 100%">
              <el-option label="TENANT_ALL（本租户全员可读）" value="TENANT_ALL" />
              <el-option label="ORG_SCOPED（指定组织范围）" value="ORG_SCOPED" />
              <el-option label="ROLE_SCOPED（指定角色范围）" value="ROLE_SCOPED" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="!editingKb" label="向量后端">
            <el-select v-model="kbForm.vector_backend" style="width: 100%">
              <el-option label="pg_hybrid (PG16 默认混合检索)" value="pg_hybrid" />
              <el-option label="milvus (MilvusAdapter)" value="milvus" />
            </el-select>
          </el-form-item>
          <el-form-item v-else label="状态">
            <el-select v-model="kbForm.status" style="width: 100%">
              <el-option label="ACTIVE" value="ACTIVE" />
              <el-option label="ARCHIVED" value="ARCHIVED" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item v-if="kbForm.visibility_scope === 'ORG_SCOPED'" label="授权组织 ID 列表（逗号分隔）">
          <el-input v-model="kbForm.allowed_org_ids_text" placeholder="org-uuid-1, org-uuid-2" />
        </el-form-item>
        <el-form-item v-if="kbForm.visibility_scope === 'ROLE_SCOPED'" label="授权角色编码列表（逗号分隔）">
          <el-input v-model="kbForm.allowed_role_codes_text" placeholder="TENANT_ADMIN, FINANCE_AUDITOR" />
        </el-form-item>
        <div v-if="!editingKb" class="form-grid-3">
          <el-form-item label="Embedding 模型">
            <el-input v-model="kbForm.embedding_model_code" placeholder="text-embedding-3-small" />
          </el-form-item>
          <el-form-item label="Chunk 大小">
            <el-input-number v-model="kbForm.chunk_size" :min="100" :max="4000" :step="100" style="width: 100%" />
          </el-form-item>
          <el-form-item label="重叠窗口 (Overlap)">
            <el-input-number v-model="kbForm.chunk_overlap" :min="0" :max="1000" :step="20" style="width: 100%" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="kbDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingKb" @click="submitKbForm">
          {{ editingKb ? '保存修改' : '创建知识库' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Ingest Document Dialog -->
    <el-dialog v-model="ingestDialogVisible" title="文档上传与切片入库" width="600px" destroy-on-close>
      <el-form :model="ingestForm" label-position="top">
        <el-form-item label="从本地选择文档（可选，支持 MD/TXT/JSON/CSV/HTML/PDF/DOCX/XLSX）">
          <input
            type="file"
            accept=".md,.txt,.json,.csv,.html,.pdf,.docx,.xlsx"
            class="native-file-input"
            @change="handleFilePicked"
          />
        </el-form-item>
        <div class="form-grid-2">
          <el-form-item label="文档名称 (filename)" required>
            <el-input v-model="ingestForm.filename" placeholder="如 reconciliation_sop.md" />
          </el-form-item>
          <el-form-item label="文件类型 (可选自动识别)">
            <el-select v-model="ingestForm.file_type" clearable placeholder="自动识别" style="width: 100%">
              <el-option label="md" value="md" />
              <el-option label="txt" value="txt" />
              <el-option label="json" value="json" />
              <el-option label="csv" value="csv" />
              <el-option label="html" value="html" />
              <el-option label="pdf" value="pdf" />
              <el-option label="docx" value="docx" />
              <el-option label="xlsx" value="xlsx" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item v-if="!ingestForm.content_base64" label="文档正文内容（可直接粘贴 Markdown / 文本）" required>
          <el-input
            v-model="ingestForm.content"
            type="textarea"
            :rows="7"
            placeholder="# 审批制度&#10;超过 5 万元的跨期挂账差异必须经过财务总监双人复核（SoD）。"
          />
        </el-form-item>
        <el-alert
          v-else
          :title="`已读取二进制文件 Base64 载荷（${ingestForm.content_base64.length} chars），将交由后端安全解析与切片。`"
          type="info"
          show-icon
          :closable="false"
        />
        <el-form-item label="文档级 ACL 覆写 JSON（可选，如 {&quot;allowed_roles&quot;: [&quot;FINANCE_AUDIT&quot;]}）">
          <el-input v-model="ingestForm.visibility_override_text" placeholder="留空则继承知识库默认 ACL" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="ingestDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="ingesting" @click="submitIngestForm">提交解析与入库</el-button>
      </template>
    </el-dialog>

    <!-- Chunk Inspector Drawer -->
    <el-drawer
      v-model="chunkDrawerVisible"
      :title="activeDoc ? `切片预览 · ${activeDoc.filename} (${chunks.length} Chunks)` : '切片预览'"
      size="560px"
    >
      <div v-loading="loadingChunks" class="chunk-list">
        <el-empty v-if="!loadingChunks && chunks.length === 0" description="该文档暂无切片记录" />
        <div v-for="chunk in chunks" :key="chunk.id" class="chunk-card">
          <div class="chunk-meta">
            <span class="chunk-idx font-mono-code">#{{ chunk.chunk_index }}</span>
            <strong class="chunk-section">{{ chunk.section_title || '正文段落' }}</strong>
            <span class="chunk-anchor font-mono-code">{{ chunk.page_anchor || '—' }}</span>
            <span class="chunk-tokens font-mono-code tabular-num">{{ chunk.token_count }} tokens</span>
          </div>
          <pre class="chunk-content">{{ chunk.content }}</pre>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { extractErrorMessage } from '@/api/client'
import {
  createKnowledgeBaseApi,
  deleteDocumentApi,
  deleteKnowledgeBaseApi,
  ingestDocumentApi,
  listDocumentChunksApi,
  listDocumentsApi,
  updateKnowledgeBaseApi,
} from '@/api/ragMemory'
import type {
  DocumentChunkRecord,
  KbVisibilityScope,
  KnowledgeBaseRecord,
  KnowledgeDocumentRecord,
} from '@/types/ragMemory'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  knowledgeBases: KnowledgeBaseRecord[]
  loadingKbs: boolean
  canReadKb: boolean
  canManageKb: boolean
  isReadonly: boolean
}>()

const emit = defineEmits<{
  (e: 'refresh-kbs'): void
}>()

const selectedKb = ref<KnowledgeBaseRecord | null>(null)
const documents = ref<KnowledgeDocumentRecord[]>([])
const loadingDocs = ref(false)

const kbDialogVisible = ref(false)
const editingKb = ref<KnowledgeBaseRecord | null>(null)
const savingKb = ref(false)
const kbForm = reactive({
  code: '',
  name: '',
  description: '',
  visibility_scope: 'TENANT_ALL' as KbVisibilityScope,
  allowed_org_ids_text: '',
  allowed_role_codes_text: '',
  embedding_model_code: 'text-embedding-3-small',
  vector_backend: 'pg_hybrid',
  chunk_size: 600,
  chunk_overlap: 80,
  status: 'ACTIVE',
})

const ingestDialogVisible = ref(false)
const ingesting = ref(false)
const ingestForm = reactive({
  filename: '',
  file_type: '',
  content: '',
  content_base64: '',
  visibility_override_text: '',
})

const chunkDrawerVisible = ref(false)
const activeDoc = ref<KnowledgeDocumentRecord | null>(null)
const chunks = ref<DocumentChunkRecord[]>([])
const loadingChunks = ref(false)

watch(
  () => props.knowledgeBases,
  (list) => {
    if (list.length === 0) {
      selectedKb.value = null
      documents.value = []
      return
    }
    const stillExists = selectedKb.value && list.find((k) => k.id === selectedKb.value?.id)
    if (stillExists) {
      selectedKb.value = stillExists
    } else if (!selectedKb.value) {
      selectedKb.value = list[0]
      void loadDocuments(list[0].id)
    }
  },
  { immediate: true }
)

function scopeTagType(scope: string): 'success' | 'warning' | 'info' {
  if (scope === 'TENANT_ALL') return 'success'
  if (scope === 'ROLE_SCOPED') return 'warning'
  return 'info'
}

function docStatusType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'INDEXED' || status === 'READY') return 'success'
  if (status === 'FAILED' || status === 'ERROR') return 'danger'
  if (status === 'PROCESSING' || status === 'INDEXING') return 'warning'
  return 'info'
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function splitCsv(raw: string): string[] {
  return raw
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

async function loadDocuments(kbId: string): Promise<void> {
  if (!props.canReadKb) return
  loadingDocs.value = true
  try {
    documents.value = await listDocumentsApi(kbId)
  } catch (err) {
    documents.value = []
    ElMessage.error(extractErrorMessage(err, '加载知识库文档列表失败'))
  } finally {
    loadingDocs.value = false
  }
}

function handleSelectKb(row: KnowledgeBaseRecord | null): void {
  if (!row || row.id === selectedKb.value?.id) return
  selectedKb.value = row
  void loadDocuments(row.id)
}

function selectKbAndLoadDocs(row: KnowledgeBaseRecord): void {
  selectedKb.value = row
  void loadDocuments(row.id)
}

function openCreateKbDialog(): void {
  editingKb.value = null
  Object.assign(kbForm, {
    code: '',
    name: '',
    description: '',
    visibility_scope: 'TENANT_ALL' as KbVisibilityScope,
    allowed_org_ids_text: '',
    allowed_role_codes_text: '',
    embedding_model_code: 'text-embedding-3-small',
    vector_backend: 'pg_hybrid',
    chunk_size: 600,
    chunk_overlap: 80,
    status: 'ACTIVE',
  })
  kbDialogVisible.value = true
}

function openEditKbDialog(kb: KnowledgeBaseRecord): void {
  editingKb.value = kb
  Object.assign(kbForm, {
    code: kb.code,
    name: kb.name,
    description: kb.description,
    visibility_scope: (kb.visibility_scope as KbVisibilityScope) || 'TENANT_ALL',
    allowed_org_ids_text: (kb.allowed_org_ids || []).join(', '),
    allowed_role_codes_text: (kb.allowed_role_codes || []).join(', '),
    embedding_model_code: kb.embedding_model_code,
    vector_backend: kb.vector_backend,
    chunk_size: kb.chunk_size,
    chunk_overlap: kb.chunk_overlap,
    status: kb.status,
  })
  kbDialogVisible.value = true
}

async function submitKbForm(): Promise<void> {
  if (!kbForm.code.trim() || !kbForm.name.trim()) {
    ElMessage.warning('请填写知识库编码与名称')
    return
  }
  savingKb.value = true
  try {
    if (editingKb.value) {
      await updateKnowledgeBaseApi(editingKb.value.id, {
        name: kbForm.name.trim(),
        description: kbForm.description.trim(),
        visibility_scope: kbForm.visibility_scope,
        allowed_org_ids: splitCsv(kbForm.allowed_org_ids_text),
        allowed_role_codes: splitCsv(kbForm.allowed_role_codes_text),
        status: kbForm.status,
      })
      ElMessage.success('知识库配置已更新')
    } else {
      const created = await createKnowledgeBaseApi({
        code: kbForm.code.trim(),
        name: kbForm.name.trim(),
        description: kbForm.description.trim(),
        visibility_scope: kbForm.visibility_scope,
        allowed_org_ids: splitCsv(kbForm.allowed_org_ids_text),
        allowed_role_codes: splitCsv(kbForm.allowed_role_codes_text),
        embedding_model_code: kbForm.embedding_model_code.trim() || 'text-embedding-3-small',
        vector_backend: kbForm.vector_backend,
        chunk_size: kbForm.chunk_size,
        chunk_overlap: kbForm.chunk_overlap,
      })
      selectedKb.value = created
      ElMessage.success(`知识库「${created.name}」创建成功`)
    }
    kbDialogVisible.value = false
    emit('refresh-kbs')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '保存知识库失败'))
  } finally {
    savingKb.value = false
  }
}

async function handleDeleteKb(kb: KnowledgeBaseRecord): Promise<void> {
  try {
    await ElMessageBox.confirm(`确认删除知识库「${kb.name}」及其全部文档切片？此操作不可撤销。`, '删除知识库', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deleteKnowledgeBaseApi(kb.id)
    ElMessage.success('知识库已删除')
    if (selectedKb.value?.id === kb.id) {
      selectedKb.value = null
      documents.value = []
    }
    emit('refresh-kbs')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '删除知识库失败'))
  }
}

function openIngestDialog(): void {
  Object.assign(ingestForm, {
    filename: '',
    file_type: '',
    content: '',
    content_base64: '',
    visibility_override_text: '',
  })
  ingestDialogVisible.value = true
}

function handleFilePicked(ev: Event): void {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  ingestForm.filename = file.name
  const ext = file.name.split('.').pop()?.toLowerCase() || ''
  ingestForm.file_type = ext
  const isBinary = ['pdf', 'docx', 'xlsx'].includes(ext)
  const reader = new FileReader()
  if (isBinary) {
    reader.onload = () => {
      const result = String(reader.result || '')
      const commaIdx = result.indexOf(',')
      ingestForm.content_base64 = commaIdx >= 0 ? result.slice(commaIdx + 1) : result
      ingestForm.content = ''
    }
    reader.readAsDataURL(file)
  } else {
    reader.onload = () => {
      ingestForm.content = String(reader.result || '')
      ingestForm.content_base64 = ''
    }
    reader.readAsText(file, 'utf-8')
  }
}

async function submitIngestForm(): Promise<void> {
  if (!selectedKb.value) return
  if (!ingestForm.filename.trim()) {
    ElMessage.warning('请填写文档名称')
    return
  }
  if (!ingestForm.content.trim() && !ingestForm.content_base64) {
    ElMessage.warning('请上传文件或填写文档正文内容')
    return
  }
  let visibilityOverride: Record<string, unknown> | null = null
  if (ingestForm.visibility_override_text.trim()) {
    try {
      visibilityOverride = JSON.parse(ingestForm.visibility_override_text) as Record<string, unknown>
    } catch {
      ElMessage.warning('文档级 ACL 覆写必须是合法 JSON')
      return
    }
  }
  ingesting.value = true
  try {
    const doc = await ingestDocumentApi(selectedKb.value.id, {
      filename: ingestForm.filename.trim(),
      file_type: ingestForm.file_type || null,
      content: ingestForm.content_base64 ? null : ingestForm.content,
      content_base64: ingestForm.content_base64 || null,
      visibility_override: visibilityOverride,
    })
    ElMessage.success(`文档「${doc.filename}」入库完成（生成 ${doc.chunk_count} 个切片）`)
    ingestDialogVisible.value = false
    await loadDocuments(selectedKb.value.id)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '文档解析或入库失败'))
  } finally {
    ingesting.value = false
  }
}

async function openChunkDrawer(doc: KnowledgeDocumentRecord): Promise<void> {
  if (!selectedKb.value) return
  activeDoc.value = doc
  chunks.value = []
  chunkDrawerVisible.value = true
  loadingChunks.value = true
  try {
    chunks.value = await listDocumentChunksApi(selectedKb.value.id, doc.id)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载文档切片失败'))
  } finally {
    loadingChunks.value = false
  }
}

async function handleDeleteDocument(doc: KnowledgeDocumentRecord): Promise<void> {
  if (!selectedKb.value) return
  try {
    await ElMessageBox.confirm(`确认删除文档「${doc.filename}」及其所有向量切片？`, '删除文档', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deleteDocumentApi(selectedKb.value.id, doc.id)
    ElMessage.success('文档已删除')
    await loadDocuments(selectedKb.value.id)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '删除文档失败'))
  }
}
</script>

<style scoped>
.kb-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.toolbar-info {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 13px;
  color: var(--eaop-text-secondary);
}

.toolbar-count {
  color: var(--eaop-cyan);
  font-weight: 600;
}

.toolbar-actions,
.row-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: nowrap;
}

.kb-name-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.kb-desc-line,
.meta-sub {
  font-size: 12px;
  color: var(--eaop-text-muted);
  margin-top: 2px;
}

.meta-line {
  font-size: 12px;
  color: var(--eaop-text-primary);
}

.docs-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 8px;
  border-top: 1px solid var(--eaop-border-subtle);
}

.docs-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  flex-wrap: wrap;
}

.docs-title {
  margin: 0;
  font-size: 15px;
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--eaop-text-primary);
}

.docs-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.form-grid-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.form-grid-3 {
  display: grid;
  grid-template-columns: 1.4fr 1fr 1fr;
  gap: 12px;
}

.native-file-input {
  width: 100%;
  padding: 8px 10px;
  border-radius: 6px;
  border: 1px dashed var(--eaop-border-glow);
  background: rgba(3, 7, 18, 0.45);
  color: var(--eaop-text-secondary);
  font-size: 12px;
}

.chunk-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.chunk-card {
  padding: 12px;
  border-radius: 8px;
  border: 1px solid var(--eaop-border-subtle);
  background: rgba(3, 7, 18, 0.5);
}

.chunk-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  font-size: 12px;
}

.chunk-idx {
  color: var(--eaop-cyan);
  font-weight: 700;
}

.chunk-section {
  color: var(--eaop-text-primary);
}

.chunk-anchor,
.chunk-tokens {
  color: var(--eaop-text-muted);
  margin-left: auto;
}

.chunk-content {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 12px;
  line-height: 1.6;
  color: var(--eaop-text-secondary);
  font-family: inherit;
}
</style>
