<template>
  <div class="orch-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          多 Agent 编排工作台（M5）
          <StatusPulse v-if="m5Online" tone="live" label="M5 编排引擎在线" />
          <ContractBadge
            v-else
            :kind="showSchemaPreview ? 'PREVIEW_SCHEMA' : 'NOT_CONNECTED'"
            :text="showSchemaPreview ? '契约拓扑结构预览（非实时执行）' : 'M5 编排服务暂未连接'"
          />
        </h1>
        <p class="eaop-page-subtitle">
          集团统一 LangGraph 多 Agent 编排引擎 · 支持 DAG 并行流水线 / Supervisor 路由 / Planner-Executor 规划执行、强类型脱敏 A2A 通信、两级 HITL SoD 审批、M4 子 Agent 关联跳转与检查点回放。
        </p>
      </div>

      <div class="orch-controls">
        <el-button v-if="m5Online" size="small" type="primary" :disabled="isReadonly" @click="createWfDialogVisible = true">
          新建编排模板
        </el-button>
        <el-button v-if="m5Online" size="small" plain :disabled="isReadonly" :loading="recovering" @click="handleRecoverStale">
          恢复过期租约
        </el-button>
        <el-button v-if="m5Online" size="small" plain :loading="loading" @click="loadWorkbenchData">
          刷新
        </el-button>
        <el-switch
          v-if="!m5Online"
          v-model="showSchemaPreview"
          active-text="查看拓扑契约预览"
          inactive-text="仅显示真实执行流"
        />
      </div>
    </div>

    <el-alert
      v-if="isReadonly"
      title="当前处于集团总部只读监管视角：可实时查看多 Agent 拓扑、A2A 脱敏消息与检查点回放，禁止发起编排、审批计划或取消任务。"
      type="warning"
      show-icon
      :closable="false"
    />

    <!-- Legend Strip -->
    <GlassCard class="legend-strip">
      <div class="legend-items">
        <span class="legend-chip"><i class="dot" style="background: var(--eaop-accent-purple, #8b5cf6)" />子 Agent 节点 (M4)</span>
        <span class="legend-chip"><i class="dot" style="background: var(--eaop-accent-blue, #2563eb)" />Planner / Supervisor (M3)</span>
        <span class="legend-chip"><i class="dot" style="background: var(--eaop-danger, #dc2626)" />计划级 HITL 审批门控</span>
        <span class="legend-sep" />
        <StatusPulse tone="live" :pulse="false" label="COMPLETED" />
        <StatusPulse tone="info" :pulse="false" label="RUNNING" />
        <StatusPulse tone="warning" :pulse="false" label="WAITING_APPROVAL" />
        <StatusPulse tone="danger" :pulse="false" label="FAILED" />
      </div>
    </GlassCard>

    <!-- Live M5 Multi-Agent Orchestration Workbench -->
    <template v-if="m5Online">
      <!-- Launch Bar -->
      <GlassCard variant="ai" class="launch-card">
        <div class="launch-grid">
          <div class="launch-field">
            <label class="field-label">编排模板（Workflow）</label>
            <el-select
              v-model="launchForm.workflow_id"
              placeholder="选择已发布的编排模板..."
              style="width: 100%"
              :disabled="isReadonly"
            >
              <el-option
                v-for="wf in workflows"
                :key="wf.id"
                :label="`${wf.workflow_name} [${wf.pattern}] v${wf.version}`"
                :value="wf.id"
              />
            </el-select>
          </div>
          <div class="launch-field launch-goal">
            <label class="field-label">编排目标（Goal）</label>
            <el-input
              v-model="launchForm.goal"
              placeholder="输入跨 Agent 协作任务目标（例如：执行 2026-12 月末关账异常并行研判）"
              :disabled="isReadonly"
            />
          </div>
          <div class="launch-field launch-budget">
            <label class="field-label">预算上限 (USD)</label>
            <el-input
              v-model="launchForm.budget_limit_decimal"
              placeholder="如 1.000000"
              :disabled="isReadonly"
            />
          </div>
          <div class="launch-actions">
            <el-checkbox v-model="launchForm.require_plan_approval" :disabled="isReadonly">计划级 HITL</el-checkbox>
            <el-button
              type="primary"
              :loading="launching"
              :disabled="isReadonly || !launchForm.workflow_id || !launchForm.goal.trim()"
              @click="handleLaunchRun"
            >
              发起多 Agent 编排
            </el-button>
          </div>
        </div>
      </GlassCard>

      <!-- Run Selector & Lifecycle Actions -->
      <GlassCard class="run-bar">
        <div class="run-bar-inner">
          <div class="run-picker">
            <span class="field-label">多 Agent 运行记录：</span>
            <el-select
              v-model="selectedRunId"
              placeholder="选择多 Agent 运行实例..."
              style="width: 360px"
              @change="handleSelectOrchRun"
            >
              <el-option
                v-for="r in runs"
                :key="r.id"
                :label="`${r.workflow_code} · ${r.pattern} · ${r.status} · ${r.id.slice(0, 8)}`"
                :value="r.id"
              />
            </el-select>
          </div>

          <div v-if="activeRun" class="run-meta-actions">
            <el-tag :type="statusTagType(activeRun.status)" size="small">{{ activeRun.status }}</el-tag>
            <span class="meta-pill">Tokens: {{ activeRun.total_tokens }}</span>
            <span class="meta-pill">成本: {{ formatCostByCurrency(activeRun.cost_by_currency) }}</span>
            <span class="meta-pill">Fence: #{{ activeRun.fencing_token }}</span>

            <template v-if="activeRun.status === 'WAITING' && activeRun.waiting_reason === 'PLAN_APPROVAL'">
              <el-button
                size="small"
                type="success"
                :disabled="isReadonly"
                :loading="actionBusy"
                @click="handlePlanApproval('APPROVED')"
              >
                批准计划并续跑
              </el-button>
              <el-button
                size="small"
                type="danger"
                plain
                :disabled="isReadonly"
                :loading="actionBusy"
                @click="handlePlanApproval('REJECTED')"
              >
                驳回计划
              </el-button>
            </template>

            <el-button
              v-if="activeRun.status === 'WAITING' && activeRun.waiting_reason !== 'PLAN_APPROVAL'"
              size="small"
              type="primary"
              :disabled="isReadonly"
              :loading="actionBusy"
              @click="handleResumeRun"
            >
              恢复运行
            </el-button>

            <el-button
              v-if="!['SUCCEEDED', 'FAILED', 'CANCELLED', 'TIMEOUT'].includes(activeRun.status)"
              size="small"
              type="danger"
              plain
              :disabled="isReadonly"
              :loading="actionBusy"
              @click="handleCancelRun"
            >
              级联取消
            </el-button>
          </div>
        </div>
      </GlassCard>

      <!-- Real-Time Topology + Inspector -->
      <div v-if="activeGraph" class="monitor-split">
        <GlassCard variant="ai">
          <div class="canvas-head">
            <div>
              <strong>{{ activeGraph.workflow_code }} · {{ activeGraph.orchestration_mode }} · Run {{ activeGraph.run_id.slice(0, 12) }}</strong>
              <span class="canvas-sub">来源：GET /orch-api/api/v1/ai/orchestrations/runs/{{ activeGraph.run_id }}/graph</span>
            </div>
            <StatusPulse tone="live" label="M5 真实编排拓扑" />
          </div>
          <LangGraphCanvas
            :graph="activeGraph"
            :selected-node-id="selectedNode?.id ?? null"
            @select-node="handleSelectNode"
          />
        </GlassCard>

        <GlassCard class="node-inspector">
          <template v-if="selectedNode">
            <div class="node-detail-head">
              <div>
                <code class="eaop-code-pill">{{ selectedNode.node_type }}</code>
                <h3 class="node-detail-title">{{ selectedNode.label }}</h3>
              </div>
              <el-tag size="small" :type="selectedNode.status === 'FAILED' ? 'danger' : selectedNode.status === 'WAITING_APPROVAL' ? 'warning' : 'success'">
                {{ selectedNode.status }}
              </el-tag>
            </div>
            <el-descriptions :column="2" border size="small" style="margin-bottom: 12px">
              <el-descriptions-item label="执行顺序">Step #{{ selectedNode.order }}</el-descriptions-item>
              <el-descriptions-item label="检查点 ID"><code>{{ selectedNode.checkpoint_id || '—' }}</code></el-descriptions-item>
              <el-descriptions-item label="耗时">{{ selectedNode.latency_ms ?? '—' }} ms</el-descriptions-item>
              <el-descriptions-item label="Tokens">{{ selectedNode.tokens ?? '—' }}</el-descriptions-item>
              <el-descriptions-item v-if="selectedM4RunId" label="关联 M4 子运行" :span="2">
                <el-link type="primary" @click="jumpToM4Run(selectedM4RunId)">
                  {{ selectedM4RunId }}（跳转至单 Agent 详情）
                </el-link>
              </el-descriptions-item>
            </el-descriptions>
            <div class="inspect-block">
              <div class="inspect-label">输入快照（已脱敏）</div>
              <pre class="eaop-code-block">{{ JSON.stringify(selectedNode.input_preview, null, 2) }}</pre>
            </div>
            <div class="inspect-block">
              <div class="inspect-label">输出快照（已脱敏）</div>
              <pre class="eaop-code-block">{{ JSON.stringify(selectedNode.output_preview, null, 2) }}</pre>
            </div>
          </template>
          <el-empty v-else description="点击左侧多 Agent 拓扑节点查看详情与 M4 关联" :image-size="60" />
        </GlassCard>
      </div>

      <GlassCard v-else variant="ai">
        <el-empty description="暂无多 Agent 编排运行记录，请在上方选择模板并发起一次编排。" :image-size="72" />
      </GlassCard>

      <!-- Subtasks, A2A Envelopes, Checkpoints & Events Tabs -->
      <GlassCard v-if="activeRun">
        <el-tabs v-model="activeDetailTab">
          <el-tab-pane :label="`子 Agent 映射 (${subtasks.length})`" name="subtasks">
            <el-table :data="subtasks" size="small" stripe>
              <el-table-column prop="node_id" label="节点 ID" width="130" />
              <el-table-column prop="target_agent_code" label="目标 Agent" width="160" />
              <el-table-column label="M4 子运行 ID" min-width="180">
                <template #default="{ row }">
                  <el-link v-if="row.m4_run_id" type="primary" @click="jumpToM4Run(row.m4_run_id)">
                    {{ row.m4_run_id }}
                  </el-link>
                  <span v-else>—</span>
                </template>
              </el-table-column>
              <el-table-column prop="status" label="状态" width="110" />
              <el-table-column prop="attempt" label="尝试" width="70" />
              <el-table-column label="成本" width="130">
                <template #default="{ row }">{{ row.cost_decimal }} {{ row.currency }}</template>
              </el-table-column>
              <el-table-column prop="tokens" label="Tokens" width="90" />
              <el-table-column prop="idempotency_key" label="幂等键" min-width="220" show-overflow-tooltip />
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`A2A 脱敏消息 (${a2aMessages.length})`" name="messages">
            <el-table :data="a2aMessages" size="small" stripe>
              <el-table-column prop="message_type" label="消息类型" width="160" />
              <el-table-column label="路由" width="220">
                <template #default="{ row }">{{ row.from_node_id }} → {{ row.to_node_id }}</template>
              </el-table-column>
              <el-table-column prop="to_agent_run_id" label="目标 M4 Run" width="160" />
              <el-table-column label="脱敏载荷（Payload）" min-width="320">
                <template #default="{ row }">
                  <code class="payload-inline">{{ JSON.stringify(row.payload) }}</code>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`检查点回放 (${checkpoints.length})`" name="checkpoints">
            <el-table :data="checkpoints" size="small" stripe>
              <el-table-column prop="checkpoint_id" label="Checkpoint ID" min-width="220" />
              <el-table-column prop="node_name" label="节点" width="160" />
              <el-table-column prop="step_number" label="Step" width="80" />
              <el-table-column label="状态摘要（脱敏）" min-width="300">
                <template #default="{ row }">
                  <code class="payload-inline">{{ JSON.stringify(row.state_summary) }}</code>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="`编排事件流 (${events.length})`" name="events">
            <el-table :data="events" size="small" stripe>
              <el-table-column prop="event_type" label="事件类型" width="180" />
              <el-table-column prop="node_id" label="节点" width="150" />
              <el-table-column prop="status" label="状态" width="110" />
              <el-table-column prop="tokens" label="Tokens" width="90" />
              <el-table-column label="详情" min-width="260">
                <template #default="{ row }">
                  <code class="payload-inline">{{ JSON.stringify(row.payload) }}</code>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </GlassCard>
    </template>

    <!-- Honest Offline Fallback When M5 Service Is Unreachable -->
    <GlassCard v-else-if="!showSchemaPreview" variant="ai">
      <el-empty
        description="M5 多 Agent 编排引擎（/orch-api/health/ready）暂不可达。本页面严格遵守不将静态流程图冒充真实执行引擎原则。"
        :image-size="84"
      >
        <el-button type="primary" plain @click="showSchemaPreview = true">
          查看可视化监控组件契约结构预览（明确标注非实时数据）
        </el-button>
      </el-empty>
    </GlassCard>

    <!-- Optional Explicit Schema Preview When Offline -->
    <template v-else>
      <el-alert
        title="当前处于「LangGraph 拓扑结构预览模式」：以下节点与连线仅用于展示监控画布交互、检查点与输入输出契约结构，不含任何虚构业务指标或真实执行数据。"
        type="warning"
        show-icon
        :closable="false"
      />
      <div class="monitor-split">
        <GlassCard variant="ai">
          <div class="canvas-head">
            <div>
              <strong>编排模式：{{ previewGraph.orchestration_mode }}</strong>
              <span class="canvas-sub">点击任意节点查看该节点的输入输出契约、日志与检查点 ID</span>
            </div>
            <ContractBadge kind="PREVIEW_SCHEMA" />
          </div>
          <LangGraphCanvas
            :graph="previewGraph"
            :selected-node-id="selectedNode?.id ?? null"
            @select-node="handleSelectNode"
          />
        </GlassCard>
        <GlassCard class="node-inspector">
          <template v-if="selectedNode">
            <div class="node-detail-head">
              <div>
                <code class="eaop-code-pill">{{ selectedNode.node_type }}</code>
                <h3 class="node-detail-title">{{ selectedNode.label }}</h3>
              </div>
              <el-tag size="small" type="info">{{ selectedNode.status }}</el-tag>
            </div>
            <div class="inspect-block">
              <div class="inspect-label">节点输入契约（Input Snapshot）</div>
              <pre class="eaop-code-block">{{ JSON.stringify(selectedNode.input_preview, null, 2) }}</pre>
            </div>
          </template>
        </GlassCard>
      </div>
    </template>

    <!-- Create Workflow Dialog -->
    <el-dialog v-model="createWfDialogVisible" title="新建多 Agent 编排模板" width="560px">
      <el-form label-position="top" size="small">
        <el-form-item label="模板编码（workflow_code）">
          <el-input v-model="wfForm.workflow_code" placeholder="例如：fin_close_dag" />
        </el-form-item>
        <el-form-item label="模板名称（workflow_name）">
          <el-input v-model="wfForm.workflow_name" placeholder="例如：财务关账多 Agent 协同" />
        </el-form-item>
        <el-form-item label="编排模式（Pattern）">
          <el-select v-model="wfForm.pattern" style="width: 100%">
            <el-option label="DAG 确定性流水线 (DAG_PIPELINE)" value="DAG_PIPELINE" />
            <el-option label="Supervisor 路由协作 (SUPERVISOR)" value="SUPERVISOR" />
            <el-option label="Planner-Executor 规划执行 (PLANNER_EXECUTOR)" value="PLANNER_EXECUTOR" />
          </el-select>
        </el-form-item>
        <el-form-item label="专家 Agent 编码列表（逗号分隔）">
          <el-input v-model="wfForm.agent_codes" placeholder="reconcile_analyst,erp_audit_agent,summary_writer" />
        </el-form-item>
        <el-form-item label="策略配置">
          <el-checkbox v-model="wfForm.require_plan_approval">执行前强制计划级人工审批（HITL + SoD）</el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createWfDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creatingWf" @click="handleCreateWorkflow">创建模板</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import LangGraphCanvas from './LangGraphCanvas.vue'
import { useAuthStore } from '@/stores/auth'
import { extractErrorMessage } from '@/api/client'
import {
  cancelOrchRunApi,
  checkOrchestrationHealthApi,
  createOrchRunApi,
  createOrchWorkflowApi,
  getOrchRunCheckpointsApi,
  getOrchRunEventsApi,
  getOrchRunGraphApi,
  getOrchRunMessagesApi,
  getOrchRunSubtasksApi,
  listOrchRunsApi,
  listOrchWorkflowsApi,
  recoverStaleOrchRunsApi,
  resumeOrchRunApi,
  reviewOrchPlanApprovalApi,
} from '@/api/orchestration'
import { LANGGRAPH_ARCHITECTURE_SCHEMA_PREVIEW } from '@/api/contracts'
import type { OrchestrationNodeSpec } from '@/types/console'
import type {
  MultiAgentGraphNodeSpec,
  MultiAgentGraphSnapshot,
  OrchA2AMessageRecord,
  OrchCheckpointRecord,
  OrchPattern,
  OrchRunEventRecord,
  OrchRunRecord,
  OrchSubtaskRecord,
  OrchWorkflowRecord,
} from '@/types/orchestration'

const router = useRouter()
const authStore = useAuthStore()
const isReadonly = computed(() => Boolean(authStore.isSupervisory))

const previewGraph = LANGGRAPH_ARCHITECTURE_SCHEMA_PREVIEW
const m5Online = ref(false)
const loading = ref(false)
const launching = ref(false)
const actionBusy = ref(false)
const recovering = ref(false)
const creatingWf = ref(false)
const createWfDialogVisible = ref(false)
const showSchemaPreview = ref(false)
const activeDetailTab = ref('subtasks')

const workflows = ref<OrchWorkflowRecord[]>([])
const runs = ref<OrchRunRecord[]>([])
const selectedRunId = ref<string>('')
const activeGraph = ref<MultiAgentGraphSnapshot | null>(null)
const selectedNode = ref<OrchestrationNodeSpec | null>(null)
const subtasks = ref<OrchSubtaskRecord[]>([])
const a2aMessages = ref<OrchA2AMessageRecord[]>([])
const checkpoints = ref<OrchCheckpointRecord[]>([])
const events = ref<OrchRunEventRecord[]>([])

const activeRun = computed(() => runs.value.find((r) => r.id === selectedRunId.value) ?? null)
const selectedM4RunId = computed(() => {
  const n = selectedNode.value as MultiAgentGraphNodeSpec | null
  return n?.m4_run_id ?? null
})

const launchForm = reactive({
  workflow_id: '',
  goal: '',
  budget_limit_decimal: '',
  require_plan_approval: false,
})

const wfForm = reactive({
  workflow_code: '',
  workflow_name: '',
  pattern: 'DAG_PIPELINE' as OrchPattern,
  agent_codes: 'reconcile_analyst,erp_audit_agent,summary_writer',
  require_plan_approval: false,
})

function statusTagType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'SUCCEEDED') return 'success'
  if (status === 'WAITING' || status === 'RUNNING') return 'warning'
  if (status === 'FAILED' || status === 'CANCELLED' || status === 'TIMEOUT') return 'danger'
  return 'info'
}

function formatCostByCurrency(map: Record<string, string> | undefined): string {
  if (!map || Object.keys(map).length === 0) return '0.000000 USD'
  return Object.entries(map)
    .map(([cur, amt]) => `${amt} ${cur}`)
    .join(' | ')
}

function handleSelectNode(node: OrchestrationNodeSpec): void {
  selectedNode.value = node
}

function jumpToM4Run(m4RunId: string): void {
  void router.push({ path: '/agents', query: { run_id: m4RunId } })
}

async function loadRunDetails(runId: string): Promise<void> {
  if (!runId) {
    activeGraph.value = null
    subtasks.value = []
    a2aMessages.value = []
    checkpoints.value = []
    events.value = []
    return
  }
  try {
    const [g, subs, msgs, chks, evs] = await Promise.all([
      getOrchRunGraphApi(runId),
      getOrchRunSubtasksApi(runId),
      getOrchRunMessagesApi(runId),
      getOrchRunCheckpointsApi(runId),
      getOrchRunEventsApi(runId),
    ])
    activeGraph.value = g
    selectedNode.value = g.nodes[0] ?? null
    subtasks.value = subs
    a2aMessages.value = msgs
    checkpoints.value = chks
    events.value = evs
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载多 Agent 运行详情失败'))
  }
}

async function handleSelectOrchRun(runId: string): Promise<void> {
  await loadRunDetails(runId)
}

async function loadWorkbenchData(): Promise<void> {
  loading.value = true
  try {
    const health = await checkOrchestrationHealthApi()
    m5Online.value = health.status === 'ready' || health.status === 'degraded'
    if (!m5Online.value) return
    const [wfs, runsPage] = await Promise.all([
      listOrchWorkflowsApi(),
      listOrchRunsApi({ page: 1, page_size: 20 }),
    ])
    workflows.value = wfs
    runs.value = runsPage.items
    if (!launchForm.workflow_id && wfs.length > 0) {
      launchForm.workflow_id = wfs[0].id
    }
    if (!selectedRunId.value && runsPage.items.length > 0) {
      selectedRunId.value = runsPage.items[0].id
    }
    if (selectedRunId.value) {
      await loadRunDetails(selectedRunId.value)
    }
  } catch {
    m5Online.value = false
  } finally {
    loading.value = false
  }
}

async function handleCreateWorkflow(): Promise<void> {
  if (!wfForm.workflow_code.trim() || !wfForm.workflow_name.trim()) {
    ElMessage.warning('请填写模板编码与名称')
    return
  }
  creatingWf.value = true
  try {
    const codes = wfForm.agent_codes
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    const nodes = codes.map((code, idx) => ({
      node_id: `node_${idx + 1}`,
      label: `专家节点: ${code}`,
      agent_code: code,
      depends_on: idx > 0 ? [`node_${idx}`] : [],
    }))
    const created = await createOrchWorkflowApi({
      workflow_code: wfForm.workflow_code.trim(),
      workflow_name: wfForm.workflow_name.trim(),
      pattern: wfForm.pattern,
      graph_spec: { nodes },
      require_plan_approval: wfForm.require_plan_approval,
      status: 'ACTIVE',
    })
    workflows.value = [created, ...workflows.value]
    launchForm.workflow_id = created.id
    createWfDialogVisible.value = false
    ElMessage.success(`编排模板 ${created.workflow_code} 创建成功`)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建编排模板失败'))
  } finally {
    creatingWf.value = false
  }
}

async function handleLaunchRun(): Promise<void> {
  launching.value = true
  try {
    const created = await createOrchRunApi({
      workflow_id: launchForm.workflow_id,
      goal: launchForm.goal.trim(),
      budget_limit_decimal: launchForm.budget_limit_decimal.trim() || null,
      require_plan_approval: launchForm.require_plan_approval || undefined,
      auto_start: true,
    })
    runs.value = [created, ...runs.value.filter((r) => r.id !== created.id)]
    selectedRunId.value = created.id
    await loadRunDetails(created.id)
    ElMessage.success(`多 Agent 编排运行已触发（状态：${created.status}）`)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '发起多 Agent 编排失败'))
  } finally {
    launching.value = false
  }
}

async function handlePlanApproval(decision: 'APPROVED' | 'REJECTED'): Promise<void> {
  if (!activeRun.value) return
  actionBusy.value = true
  try {
    const updated = await reviewOrchPlanApprovalApi(activeRun.value.id, {
      decision,
      comment: decision === 'APPROVED' ? 'Approved via EAOP Console' : 'Rejected via EAOP Console',
      auto_resume: true,
    })
    runs.value = runs.value.map((r) => (r.id === updated.id ? updated : r))
    await loadRunDetails(updated.id)
    ElMessage.success(decision === 'APPROVED' ? '计划已批准并继续执行' : '计划已驳回')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '计划审批操作失败'))
  } finally {
    actionBusy.value = false
  }
}

async function handleResumeRun(): Promise<void> {
  if (!activeRun.value) return
  actionBusy.value = true
  try {
    const updated = await resumeOrchRunApi(activeRun.value.id)
    runs.value = runs.value.map((r) => (r.id === updated.id ? updated : r))
    await loadRunDetails(updated.id)
    ElMessage.success(`编排已恢复（状态：${updated.status}）`)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '恢复运行失败'))
  } finally {
    actionBusy.value = false
  }
}

async function handleCancelRun(): Promise<void> {
  if (!activeRun.value) return
  actionBusy.value = true
  try {
    const updated = await cancelOrchRunApi(activeRun.value.id)
    runs.value = runs.value.map((r) => (r.id === updated.id ? updated : r))
    await loadRunDetails(updated.id)
    ElMessage.success('已级联取消编排及关联子 Agent 任务')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '级联取消失败'))
  } finally {
    actionBusy.value = false
  }
}

async function handleRecoverStale(): Promise<void> {
  recovering.value = true
  try {
    const res = await recoverStaleOrchRunsApi()
    ElMessage.success(`已扫描并恢复 ${res.recovered_count} 个过期租约任务`)
    await loadWorkbenchData()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '恢复过期租约失败'))
  } finally {
    recovering.value = false
  }
}

onMounted(() => {
  void loadWorkbenchData()
})
</script>

<style scoped>
.orch-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.orch-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.legend-strip {
  padding: 12px 16px;
}

.legend-items {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.legend-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.dot {
  width: 9px;
  height: 9px;
  border-radius: 3px;
  display: inline-block;
}

.legend-sep {
  width: 1px;
  height: 16px;
  background: var(--eaop-border-subtle);
}

.launch-card {
  padding: 14px 16px;
}

.launch-grid {
  display: grid;
  grid-template-columns: 260px 1fr 150px auto;
  gap: 12px;
  align-items: end;
}

.launch-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--eaop-text-secondary);
}

.launch-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.run-bar {
  padding: 12px 16px;
}

.run-bar-inner {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.run-picker {
  display: flex;
  align-items: center;
  gap: 10px;
}

.run-meta-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.meta-pill {
  font-size: 12px;
  font-family: var(--eaop-font-mono);
  color: var(--eaop-text-secondary);
  background: rgba(15, 23, 42, 0.55);
  border: 1px solid var(--eaop-border-subtle);
  border-radius: 6px;
  padding: 3px 8px;
}

.monitor-split {
  display: grid;
  grid-template-columns: 1.45fr 1fr;
  gap: 16px;
}

.canvas-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.canvas-sub {
  display: block;
  font-size: 12px;
  color: var(--eaop-text-muted);
  margin-top: 2px;
}

.node-detail-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 12px;
}

.node-detail-title {
  margin: 6px 0 0;
  font-size: 15px;
  color: var(--eaop-text-primary);
}

.inspect-block {
  margin-top: 10px;
}

.inspect-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--eaop-text-secondary);
  margin-bottom: 5px;
}

.payload-inline {
  font-size: 11px;
  font-family: var(--eaop-font-mono);
  word-break: break-all;
}

@media (max-width: 1200px) {
  .launch-grid,
  .monitor-split {
    grid-template-columns: 1fr;
  }
}
</style>
