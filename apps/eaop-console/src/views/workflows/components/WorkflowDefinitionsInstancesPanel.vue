<template>
  <div class="wf-panel">
    <!-- Section 1: Versioned Workflow Definitions (FSM / DAG) -->
    <div class="section-block">
      <div class="panel-toolbar">
        <div class="toolbar-left">
          <h3 class="section-title">版本化流程定义（FSM / DAG）</h3>
          <el-input
            v-model="defCodeFilter"
            size="small"
            clearable
            placeholder="按 workflow_code 筛选"
            style="width: 210px"
            @keyup.enter="loadDefinitions"
            @clear="loadDefinitions"
          />
          <el-button size="small" plain :loading="loadingDefs" @click="loadDefinitions">查询</el-button>
        </div>
        <div class="toolbar-right">
          <el-button
            size="small"
            type="primary"
            :disabled="isReadonly || !canManageDefinitions"
            @click="openCreateDefDialog"
          >
            新建流程定义
          </el-button>
        </div>
      </div>

      <el-table :data="pagedDefinitions" v-loading="loadingDefs" size="small" border class="wf-table">
        <el-table-column prop="workflow_code" label="流程编码" min-width="160">
          <template #default="{ row }">
            <code class="mono-code">{{ row.workflow_code }}</code>
          </template>
        </el-table-column>
        <el-table-column label="版本" width="76">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">v{{ row.version }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="名称" min-width="160" show-overflow-tooltip />
        <el-table-column label="模式" width="82">
          <template #default="{ row }">
            <el-tag size="small" :type="row.engine_mode === 'DAG' ? 'primary' : 'warning'">
              {{ row.engine_mode }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="source_app" label="来源应用" width="115" />
        <el-table-column label="状态" width="96">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'PUBLISHED' ? 'success' : 'info'">
              {{ row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="拓扑规模" width="110">
          <template #default="{ row }">
            <span class="tabular-num">{{ row.nodes?.length ?? 0 }} 节点 / {{ row.edges?.length ?? 0 }} 边</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="160">
          <template #default="{ row }">
            <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="175" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button size="small" link type="primary" @click="openDefinitionDrawer(row)">查看定义</el-button>
              <el-button
                size="small"
                type="primary"
                plain
                :disabled="isReadonly || !canExecuteInstances || row.status !== 'PUBLISHED'"
                @click="openStartDialog(row)"
              >
                发起实例
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="definitions.length > 0" class="pagination-bar">
        <el-pagination
          v-model:current-page="defPage"
          v-model:page-size="defPageSize"
          :total="definitions.length"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </div>

    <!-- Section 2: 8-State Workflow Instances Lifecycle Monitor -->
    <div class="section-block">
      <div class="panel-toolbar">
        <div class="toolbar-left">
          <h3 class="section-title">流程实例 8 态生命周期监控</h3>
          <el-select
            v-model="instStatusFilter"
            size="small"
            clearable
            placeholder="全部 8 态状态"
            style="width: 170px"
            @change="onInstanceFilterChange"
          >
            <el-option label="全部状态" value="" />
            <el-option v-for="st in WF_LIFECYCLE_STATUSES" :key="st" :label="statusLabel(st)" :value="st" />
          </el-select>
          <el-input
            v-model="instCodeFilter"
            size="small"
            clearable
            placeholder="按 workflow_code 筛选"
            style="width: 190px"
            @keyup.enter="onInstanceFilterChange"
            @clear="onInstanceFilterChange"
          />
          <el-button size="small" plain :loading="loadingInstances" @click="loadInstances">刷新实例</el-button>
        </div>
        <div class="toolbar-right">
          <span class="meta-hint">共 {{ instances.length }} 条实例</span>
        </div>
      </div>

      <el-table :data="pagedInstances" v-loading="loadingInstances" size="small" border class="wf-table">
        <el-table-column label="流程 / 版本" min-width="165">
          <template #default="{ row }">
            <code class="mono-code">{{ row.workflow_code }}</code>
            <span class="ver-pill">v{{ row.workflow_version }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="business_key" label="业务单号" min-width="150" show-overflow-tooltip />
        <el-table-column label="8 态生命周期" width="148">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTagType(row.status)">
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="当前节点 / 已完成" min-width="155">
          <template #default="{ row }">
            <code class="mono-code">{{ row.current_node_id || '-' }}</code>
            <span class="sub-dim">（{{ row.completed_nodes?.length ?? 0 }} 步）</span>
          </template>
        </el-table-column>
        <el-table-column label="Fencing" width="84">
          <template #default="{ row }">
            <span class="tabular-num">#{{ row.fencing_token }}</span>
          </template>
        </el-table-column>
        <el-table-column label="幂等键" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <code class="mono-code">{{ row.idempotency_key }}</code>
          </template>
        </el-table-column>
        <el-table-column label="发起时间" width="160">
          <template #default="{ row }">
            <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button size="small" link type="primary" @click="openCheckpointDrawer(row)">检查点抽屉</el-button>
              <el-button
                size="small"
                link
                type="warning"
                :disabled="isReadonly || !canRecoverInstances || isTerminal(row.status) || row.status === 'WAITING_APPROVAL'"
                @click="handleRecover(row)"
              >
                断点恢复
              </el-button>
              <el-button
                size="small"
                link
                type="danger"
                :disabled="isReadonly || !canExecuteInstances || isTerminal(row.status)"
                @click="handleCancel(row)"
              >
                取消
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="instances.length > 0" class="pagination-bar">
        <el-pagination
          v-model:current-page="instPage"
          v-model:page-size="instPageSize"
          :total="instances.length"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </div>

    <!-- Create Workflow Definition Dialog -->
    <el-dialog v-model="createDefVisible" title="新建版本化流程定义（FSM / DAG）" width="680px" destroy-on-close>
      <el-form label-width="110px" size="small">
        <el-form-item label="流程编码" required>
          <el-input v-model="defForm.workflow_code" placeholder="如 finance_payment_dag" />
        </el-form-item>
        <el-form-item label="流程名称" required>
          <el-input v-model="defForm.name" placeholder="如 集团资金大额审批流" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="defForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <div class="form-row-2">
          <el-form-item label="引擎模式">
            <el-radio-group v-model="defForm.engine_mode">
              <el-radio-button value="DAG">DAG（静态环路检测）</el-radio-button>
              <el-radio-button value="FSM">FSM</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="发布状态">
            <el-select v-model="defForm.status" style="width: 140px">
              <el-option label="PUBLISHED" value="PUBLISHED" />
              <el-option label="DRAFT" value="DRAFT" />
            </el-select>
          </el-form-item>
        </div>
        <div class="form-row-2">
          <el-form-item label="来源应用">
            <el-select v-model="defForm.source_app" style="width: 170px">
              <el-option label="general" value="general" />
              <el-option label="reconcilex" value="reconcilex" />
              <el-option label="iam" value="iam" />
              <el-option label="agent_engine" value="agent_engine" />
              <el-option label="orchestration" value="orchestration" />
            </el-select>
          </el-form-item>
          <el-form-item label="默认超时(秒)">
            <el-input-number v-model="defForm.default_timeout_seconds" :min="5" :max="604800" />
          </el-form-item>
        </div>
        <el-form-item label="节点定义 JSON" required>
          <el-input v-model="defForm.nodesJson" type="textarea" :rows="6" class="mono-textarea" />
        </el-form-item>
        <el-form-item label="边路由 JSON">
          <el-input v-model="defForm.edgesJson" type="textarea" :rows="4" class="mono-textarea" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="createDefVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="submittingDef" :disabled="isReadonly" @click="submitCreateDef">
          提交新建（自动递增版本）
        </el-button>
      </template>
    </el-dialog>

    <!-- Start Workflow Instance Dialog -->
    <el-dialog v-model="startVisible" title="发起流程实例（自动携带幂等键）" width="580px" destroy-on-close>
      <el-form label-width="115px" size="small">
        <el-form-item label="目标流程">
          <code class="mono-code">{{ startForm.workflow_code }} (v{{ startForm.workflow_version }})</code>
        </el-form-item>
        <el-form-item label="业务单号" required>
          <el-input v-model="startForm.business_key" placeholder="如 PAY-2026-0001" />
        </el-form-item>
        <el-form-item label="Idempotency-Key" required>
          <div class="idemp-row">
            <el-input v-model="startForm.idempotency_key" />
            <el-button size="small" plain @click="regenerateIdempotencyKey">重新生成</el-button>
          </div>
        </el-form-item>
        <el-form-item label="自动推进执行">
          <el-switch v-model="startForm.auto_execute" />
        </el-form-item>
        <el-form-item label="上下文 JSON">
          <el-input v-model="startForm.contextJson" type="textarea" :rows="5" class="mono-textarea" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="startVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="submittingStart" :disabled="isReadonly" @click="submitStartInstance">
          确认发起实例
        </el-button>
      </template>
    </el-dialog>

    <!-- Definition Detail Drawer -->
    <el-drawer v-model="defDrawerVisible" title="流程定义拓扑与版本详情" size="560px">
      <template v-if="activeDefinition">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="流程编码">{{ activeDefinition.workflow_code }}</el-descriptions-item>
          <el-descriptions-item label="版本号">v{{ activeDefinition.version }}</el-descriptions-item>
          <el-descriptions-item label="名称" :span="2">{{ activeDefinition.name }}</el-descriptions-item>
          <el-descriptions-item label="引擎模式">{{ activeDefinition.engine_mode }}</el-descriptions-item>
          <el-descriptions-item label="状态">{{ activeDefinition.status }}</el-descriptions-item>
          <el-descriptions-item label="默认超时">{{ activeDefinition.default_timeout_seconds }}s</el-descriptions-item>
          <el-descriptions-item label="最大并发">{{ activeDefinition.max_concurrency }}</el-descriptions-item>
        </el-descriptions>

        <h4 class="drawer-subtitle">节点列表（{{ activeDefinition.nodes.length }}）</h4>
        <el-table :data="activeDefinition.nodes" size="small" border>
          <el-table-column prop="node_id" label="节点 ID" width="120" />
          <el-table-column prop="node_type" label="类型" width="105" />
          <el-table-column prop="name" label="名称" min-width="130" />
          <el-table-column prop="approval_template_code" label="审批模板" width="130">
            <template #default="{ row }">{{ row.approval_template_code || '-' }}</template>
          </el-table-column>
        </el-table>

        <h4 class="drawer-subtitle">边路由规则（{{ activeDefinition.edges.length }}）</h4>
        <el-table :data="activeDefinition.edges" size="small" border>
          <el-table-column prop="from_node" label="源节点" width="120" />
          <el-table-column prop="to_node" label="目标节点" width="120" />
          <el-table-column label="条件表达式" min-width="170">
            <template #default="{ row }">
              <span v-if="row.condition_key">
                <code>{{ row.condition_key }} {{ row.condition_op }} {{ JSON.stringify(row.condition_value) }}</code>
              </span>
              <span v-else class="sub-dim">无条件直达</span>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </el-drawer>

    <!-- Checkpoint & Append-Only State Events Drawer -->
    <el-drawer v-model="chkDrawerVisible" title="Workflow Checkpoint 检查点与状态流转流水" size="640px">
      <div v-loading="loadingDetail">
        <template v-if="activeInstanceDetail">
          <el-descriptions :column="2" size="small" border>
            <el-descriptions-item label="实例 ID" :span="2">
              <code class="mono-code">{{ activeInstanceDetail.id }}</code>
            </el-descriptions-item>
            <el-descriptions-item label="流程版本">
              {{ activeInstanceDetail.workflow_code }} v{{ activeInstanceDetail.workflow_version }}
            </el-descriptions-item>
            <el-descriptions-item label="当前状态">
              <el-tag size="small" :type="statusTagType(activeInstanceDetail.status)">
                {{ statusLabel(activeInstanceDetail.status) }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="当前节点">{{ activeInstanceDetail.current_node_id || '-' }}</el-descriptions-item>
            <el-descriptions-item label="Fencing Token">#{{ activeInstanceDetail.fencing_token }}</el-descriptions-item>
            <el-descriptions-item label="幂等键" :span="2">
              <code class="mono-code">{{ activeInstanceDetail.idempotency_key }}</code>
            </el-descriptions-item>
            <el-descriptions-item v-if="activeInstanceDetail.waiting_approval_id" label="关联审批单 ID" :span="2">
              <code class="mono-code">{{ activeInstanceDetail.waiting_approval_id }}</code>
            </el-descriptions-item>
            <el-descriptions-item v-if="activeInstanceDetail.error_message" label="错误/终止说明" :span="2">
              <span class="err-text">{{ activeInstanceDetail.error_message }}</span>
            </el-descriptions-item>
          </el-descriptions>

          <h4 class="drawer-subtitle">PG16 Checkpoint 检查点快照（{{ activeInstanceDetail.checkpoints.length }}）</h4>
          <el-empty v-if="activeInstanceDetail.checkpoints.length === 0" description="暂无检查点记录" :image-size="48" />
          <div v-else class="checkpoint-list">
            <div v-for="chk in activeInstanceDetail.checkpoints" :key="chk.id" class="checkpoint-card">
              <div class="checkpoint-head">
                <span class="checkpoint-step">Step #{{ chk.step_index }} · <code>{{ chk.node_id }}</code></span>
                <div class="checkpoint-tags">
                  <el-tag size="small" :type="statusTagType(chk.status_at_checkpoint)">
                    {{ chk.status_at_checkpoint }}
                  </el-tag>
                  <el-tag size="small" effect="plain">fencing #{{ chk.fencing_token }}</el-tag>
                  <span class="sub-dim tabular-num">{{ formatDateTime(chk.created_at) }}</span>
                </div>
              </div>
              <pre class="json-preview">{{ JSON.stringify(chk.state_snapshot, null, 2) }}</pre>
            </div>
          </div>

          <h4 class="drawer-subtitle">不可变状态迁移审计流水（{{ activeInstanceDetail.events.length }}）</h4>
          <el-table :data="activeInstanceDetail.events" size="small" border>
            <el-table-column prop="event_type" label="事件" width="140" />
            <el-table-column label="状态跃迁" min-width="180">
              <template #default="{ row }">
                <code>{{ row.from_status || 'INIT' }} → {{ row.to_status }}</code>
              </template>
            </el-table-column>
            <el-table-column prop="node_id" label="节点" width="110">
              <template #default="{ row }">{{ row.node_id || '-' }}</template>
            </el-table-column>
            <el-table-column label="时间" width="155">
              <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  cancelWorkflowInstanceApi,
  createWorkflowDefinitionApi,
  generateIdempotencyKey,
  getWorkflowInstanceDetailApi,
  listWorkflowDefinitionsApi,
  listWorkflowInstancesApi,
  recoverWorkflowInstanceApi,
  startWorkflowInstanceApi,
} from '@/api/workflow'
import { extractErrorMessage } from '@/api/client'
import {
  WF_LIFECYCLE_STATUSES,
  WF_TERMINAL_STATUSES,
  type WFDefinitionRecord,
  type WFEdgeSchema,
  type WFEngineMode,
  type WFInstanceDetailRecord,
  type WFInstanceRecord,
  type WFNodeSchema,
} from '@/types/workflow'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canManageDefinitions: boolean
  canExecuteInstances: boolean
  canRecoverInstances: boolean
}>()

const emit = defineEmits<{
  (e: 'summary-updated', payload: { definitionsTotal: number; instancesTotal: number; activeInstances: number; waitingApprovals: number }): void
  (e: 'instance-mutated'): void
}>()

const STATUS_LABELS: Record<string, string> = {
  DRAFT: 'DRAFT · 草稿',
  PENDING: 'PENDING · 排队中',
  RUNNING: 'RUNNING · 执行中',
  WAITING_APPROVAL: 'WAITING_APPROVAL · 待审批',
  SUCCEEDED: 'SUCCEEDED · 已完成',
  REJECTED: 'REJECTED · 已驳回',
  CANCELLED: 'CANCELLED · 已取消',
  TIMEOUT: 'TIMEOUT · 已超时',
}

function statusLabel(st: string): string {
  return STATUS_LABELS[st] || st
}

function statusTagType(st: string): 'success' | 'warning' | 'danger' | 'info' | 'primary' {
  switch (st) {
    case 'SUCCEEDED':
      return 'success'
    case 'WAITING_APPROVAL':
    case 'PENDING':
      return 'warning'
    case 'REJECTED':
    case 'TIMEOUT':
      return 'danger'
    case 'RUNNING':
      return 'primary'
    default:
      return 'info'
  }
}

function isTerminal(st: string): boolean {
  return WF_TERMINAL_STATUSES.has(st)
}

const definitions = ref<WFDefinitionRecord[]>([])
const loadingDefs = ref(false)
const defCodeFilter = ref('')
const defPage = ref(1)
const defPageSize = ref(10)
let defReqSeq = 0

const instances = ref<WFInstanceRecord[]>([])
const loadingInstances = ref(false)
const instStatusFilter = ref('')
const instCodeFilter = ref('')
const instPage = ref(1)
const instPageSize = ref(10)
let instReqSeq = 0

const pagedDefinitions = computed(() => {
  const start = (defPage.value - 1) * defPageSize.value
  return definitions.value.slice(start, start + defPageSize.value)
})

const pagedInstances = computed(() => {
  const start = (instPage.value - 1) * instPageSize.value
  return instances.value.slice(start, start + instPageSize.value)
})

function emitSummary(): void {
  const activeInstances = instances.value.filter((i) => !isTerminal(i.status)).length
  const waitingApprovals = instances.value.filter((i) => i.status === 'WAITING_APPROVAL').length
  emit('summary-updated', {
    definitionsTotal: definitions.value.length,
    instancesTotal: instances.value.length,
    activeInstances,
    waitingApprovals,
  })
}

async function loadDefinitions(): Promise<void> {
  const seq = ++defReqSeq
  loadingDefs.value = true
  try {
    const rows = await listWorkflowDefinitionsApi(defCodeFilter.value.trim() || undefined)
    if (seq !== defReqSeq) return
    definitions.value = rows
    defPage.value = 1
    emitSummary()
  } catch (err) {
    if (seq !== defReqSeq) return
    ElMessage.error(extractErrorMessage(err, '加载流程定义失败'))
  } finally {
    if (seq === defReqSeq) loadingDefs.value = false
  }
}

async function loadInstances(): Promise<void> {
  const seq = ++instReqSeq
  loadingInstances.value = true
  try {
    const rows = await listWorkflowInstancesApi({
      status: instStatusFilter.value || undefined,
      workflow_code: instCodeFilter.value.trim() || undefined,
      limit: 100,
    })
    if (seq !== instReqSeq) return
    instances.value = rows
    instPage.value = 1
    emitSummary()
  } catch (err) {
    if (seq !== instReqSeq) return
    ElMessage.error(extractErrorMessage(err, '加载流程实例失败'))
  } finally {
    if (seq === instReqSeq) loadingInstances.value = false
  }
}

function onInstanceFilterChange(): void {
  instPage.value = 1
  void loadInstances()
}

// Create Definition Dialog
const createDefVisible = ref(false)
const submittingDef = ref(false)
const DEFAULT_NODES_JSON = JSON.stringify(
  [
    { node_id: 'start', node_type: 'START', name: '流程起点' },
    { node_id: 'review', node_type: 'TASK', name: '业务校验节点' },
    { node_id: 'end', node_type: 'END', name: '流程结束' },
  ],
  null,
  2
)
const DEFAULT_EDGES_JSON = JSON.stringify(
  [
    { from_node: 'start', to_node: 'review' },
    { from_node: 'review', to_node: 'end' },
  ],
  null,
  2
)

const defForm = reactive({
  workflow_code: '',
  name: '',
  description: '',
  engine_mode: 'DAG' as WFEngineMode,
  source_app: 'general',
  status: 'PUBLISHED' as 'PUBLISHED' | 'DRAFT',
  default_timeout_seconds: 3600,
  max_concurrency: 20,
  nodesJson: DEFAULT_NODES_JSON,
  edgesJson: DEFAULT_EDGES_JSON,
})

function openCreateDefDialog(): void {
  if (props.isReadonly || !props.canManageDefinitions) return
  defForm.workflow_code = ''
  defForm.name = ''
  defForm.description = ''
  defForm.engine_mode = 'DAG'
  defForm.source_app = 'general'
  defForm.status = 'PUBLISHED'
  defForm.default_timeout_seconds = 3600
  defForm.max_concurrency = 20
  defForm.nodesJson = DEFAULT_NODES_JSON
  defForm.edgesJson = DEFAULT_EDGES_JSON
  createDefVisible.value = true
}

async function submitCreateDef(): Promise<void> {
  if (props.isReadonly || !props.canManageDefinitions) return
  if (!defForm.workflow_code.trim() || !defForm.name.trim()) {
    ElMessage.warning('请填写流程编码与流程名称')
    return
  }
  let nodes: WFNodeSchema[]
  let edges: WFEdgeSchema[]
  try {
    nodes = JSON.parse(defForm.nodesJson) as WFNodeSchema[]
    edges = JSON.parse(defForm.edgesJson || '[]') as WFEdgeSchema[]
    if (!Array.isArray(nodes) || !Array.isArray(edges)) {
      throw new Error('nodes 与 edges 必须为 JSON 数组')
    }
  } catch (err) {
    ElMessage.warning(`JSON 格式错误：${err instanceof Error ? err.message : '请检查节点与边配置'}`)
    return
  }

  submittingDef.value = true
  try {
    const created = await createWorkflowDefinitionApi({
      workflow_code: defForm.workflow_code.trim(),
      name: defForm.name.trim(),
      description: defForm.description.trim(),
      engine_mode: defForm.engine_mode,
      source_app: defForm.source_app,
      status: defForm.status,
      default_timeout_seconds: defForm.default_timeout_seconds,
      max_concurrency: defForm.max_concurrency,
      nodes,
      edges,
    })
    ElMessage.success(`流程定义 ${created.workflow_code} v${created.version} 创建成功`)
    createDefVisible.value = false
    await loadDefinitions()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建流程定义失败'))
  } finally {
    submittingDef.value = false
  }
}

// Start Workflow Instance Dialog
const startVisible = ref(false)
const submittingStart = ref(false)
const startForm = reactive({
  workflow_code: '',
  workflow_version: 1,
  business_key: '',
  source_app: 'general',
  idempotency_key: '',
  auto_execute: true,
  contextJson: '{}',
})

function openStartDialog(def: WFDefinitionRecord): void {
  if (props.isReadonly || !props.canExecuteInstances) return
  startForm.workflow_code = def.workflow_code
  startForm.workflow_version = def.version
  startForm.source_app = def.source_app || 'general'
  startForm.business_key = `BIZ-${Date.now().toString(36).toUpperCase()}`
  startForm.idempotency_key = generateIdempotencyKey(`wf-${def.workflow_code}`)
  startForm.auto_execute = true
  startForm.contextJson = JSON.stringify({ amount: '1000.00', currency: 'CNY' }, null, 2)
  startVisible.value = true
}

function regenerateIdempotencyKey(): void {
  startForm.idempotency_key = generateIdempotencyKey(`wf-${startForm.workflow_code || 'run'}`)
}

async function submitStartInstance(): Promise<void> {
  if (props.isReadonly || !props.canExecuteInstances) return
  if (!startForm.business_key.trim()) {
    ElMessage.warning('请填写业务单号（business_key）')
    return
  }
  let ctx: Record<string, unknown>
  try {
    ctx = JSON.parse(startForm.contextJson || '{}') as Record<string, unknown>
    if (typeof ctx !== 'object' || ctx === null || Array.isArray(ctx)) {
      throw new Error('context 必须为 JSON 对象')
    }
  } catch (err) {
    ElMessage.warning(`上下文 JSON 错误：${err instanceof Error ? err.message : '格式非法'}`)
    return
  }

  submittingStart.value = true
  try {
    const inst = await startWorkflowInstanceApi(
      {
        workflow_code: startForm.workflow_code,
        workflow_version: startForm.workflow_version,
        business_key: startForm.business_key.trim(),
        source_app: startForm.source_app,
        context: ctx,
        auto_execute: startForm.auto_execute,
      },
      startForm.idempotency_key.trim() || undefined
    )
    if (inst.idempotent_replay) {
      ElMessage.info(`命中幂等键回放：实例 ${inst.id.slice(0, 8)} 当前状态 ${inst.status}`)
    } else {
      ElMessage.success(`流程实例已发起：状态 ${inst.status}`)
    }
    startVisible.value = false
    await loadInstances()
    emit('instance-mutated')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '发起流程实例失败'))
  } finally {
    submittingStart.value = false
  }
}

// Definition Detail Drawer
const defDrawerVisible = ref(false)
const activeDefinition = ref<WFDefinitionRecord | null>(null)
function openDefinitionDrawer(def: WFDefinitionRecord): void {
  activeDefinition.value = def
  defDrawerVisible.value = true
}

// Checkpoint & Events Drawer (with race-condition guard)
const chkDrawerVisible = ref(false)
const loadingDetail = ref(false)
const activeInstanceDetail = ref<WFInstanceDetailRecord | null>(null)
let detailReqSeq = 0

async function openCheckpointDrawer(inst: WFInstanceRecord): Promise<void> {
  const seq = ++detailReqSeq
  chkDrawerVisible.value = true
  loadingDetail.value = true
  activeInstanceDetail.value = null
  try {
    const detail = await getWorkflowInstanceDetailApi(inst.id)
    if (seq !== detailReqSeq) return
    activeInstanceDetail.value = detail
  } catch (err) {
    if (seq !== detailReqSeq) return
    ElMessage.error(extractErrorMessage(err, '加载检查点详情失败'))
  } finally {
    if (seq === detailReqSeq) loadingDetail.value = false
  }
}

async function handleRecover(inst: WFInstanceRecord): Promise<void> {
  if (props.isReadonly || !props.canRecoverInstances || isTerminal(inst.status)) return
  try {
    await ElMessageBox.confirm(
      `确认从最新 PG16 Checkpoint 断点恢复流程实例 ${inst.workflow_code}（业务单号：${inst.business_key}）？`,
      '断点恢复确认',
      { type: 'warning', confirmButtonText: '确认恢复', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    const updated = await recoverWorkflowInstanceApi(inst.id, { worker_id: 'eaop-console-operator' })
    ElMessage.success(`断点恢复已执行，当前状态：${updated.status}`)
    await loadInstances()
    emit('instance-mutated')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '断点恢复失败'))
  }
}

async function handleCancel(inst: WFInstanceRecord): Promise<void> {
  if (props.isReadonly || !props.canExecuteInstances || isTerminal(inst.status)) return
  let reason = ''
  try {
    const res = await ElMessageBox.prompt(
      `即将取消流程实例 ${inst.workflow_code}（业务单号：${inst.business_key}，当前状态：${inst.status}）。请输入取消原因：`,
      '取消流程实例确认',
      {
        type: 'warning',
        confirmButtonText: '确认取消',
        cancelButtonText: '返回',
        inputPlaceholder: '如：业务单据已撤销',
        inputValue: 'Operator cancelled from EAOP Console',
      }
    )
    reason = (res.value || '').trim() || 'Cancelled by operator'
  } catch {
    return
  }
  try {
    await cancelWorkflowInstanceApi(inst.id, { reason })
    ElMessage.success('流程实例已取消')
    await loadInstances()
    emit('instance-mutated')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '取消流程实例失败'))
  }
}

async function refreshAll(): Promise<void> {
  await Promise.all([loadDefinitions(), loadInstances()])
}

defineExpose({ refreshAll, loadDefinitions, loadInstances })

onMounted(() => {
  void refreshAll()
})
</script>

<style scoped>
.wf-panel {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.section-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.panel-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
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

.section-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.meta-hint {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.mono-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}

.ver-pill {
  margin-left: 6px;
  font-size: 11px;
  color: var(--eaop-text-secondary);
}

.sub-dim {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.row-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: nowrap;
}

.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 4px;
}

.form-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.idemp-row {
  display: flex;
  width: 100%;
  gap: 6px;
}

.mono-textarea :deep(textarea) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}

.drawer-subtitle {
  margin: 16px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.checkpoint-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.checkpoint-card {
  border: 1px solid var(--eaop-border-subtle);
  border-radius: 8px;
  padding: 10px 12px;
  background: rgba(15, 28, 56, 0.45);
}

.checkpoint-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.checkpoint-step {
  font-weight: 600;
  font-size: 13px;
}

.checkpoint-tags {
  display: flex;
  align-items: center;
  gap: 6px;
}

.json-preview {
  margin: 0;
  padding: 8px;
  border-radius: 6px;
  background: rgba(6, 12, 26, 0.7);
  font-size: 11px;
  overflow-x: auto;
  max-height: 200px;
}

.err-text {
  color: var(--el-color-danger);
}
</style>
