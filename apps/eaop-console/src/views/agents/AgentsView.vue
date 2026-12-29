<template>
  <div class="agents-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          Agent 工作空间 · 统一执行引擎
          <StatusPulse v-if="engineOnline" tone="live" label="Agent Engine 在线" />
          <ContractBadge v-else kind="NOT_CONNECTED" text="M4 Agent Engine 未连接 · 请启动 /agent-api" />
        </h1>
        <p class="eaop-page-subtitle">
          第二层 <code>ai/agent-engine/</code> · LangGraph 状态机、PG16 持久化检查点、M3 模型网关复用、IAM 权限交集工具调用与 HITL SoD 人工审批。
        </p>
      </div>
      <div class="header-actions">
        <el-button size="small" plain @click="router.push('/orchestration')">可视化监控画布</el-button>
        <el-button size="small" plain :loading="loading" @click="loadAll">刷新引擎</el-button>
        <el-button v-if="canManage && engineOnline" size="small" plain @click="toolDialogVisible = true">
          + 注册工具
        </el-button>
        <el-button v-if="canManage && engineOnline" size="small" type="primary" @click="agentDialogVisible = true">
          + 注册 Agent
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="!engineOnline && !loading"
      title="统一 Agent Engine (/agent-api) 当前暂不可达"
      type="warning"
      show-icon
      :closable="false"
      description="当前环境未检测到运行中的 EAOP Agent Engine 实例；严格遵守零虚构数据原则，所有 Agent 列表、运行记录与统计均保持诚实空态。"
    />

    <el-alert v-else-if="loadError" :title="loadError" type="error" show-icon :closable="false" />

    <!-- Live Agent KPI Strip -->
    <div class="kpi-strip">
      <KpiMetricCard
        label="注册 Agent 数"
        :value="engineOnline && summary ? summary.total_agents : null"
        :unit="engineOnline && summary ? `(${summary.active_agents} 活跃)` : ''"
        subtitle="租户级 PG16 FORCE RLS 隔离"
        icon="MagicStick"
        accent="ai"
        :source-kind="engineOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="engineOnline ? 'Agent Engine' : '未连接'"
      />
      <KpiMetricCard
        label="累计运行任务"
        :value="engineOnline && summary ? summary.total_runs : null"
        unit="次"
        :subtitle="engineOnline && summary ? `成功 ${summary.succeeded_runs} · 失败 ${summary.failed_runs} · 等待 ${summary.waiting_runs}` : 'LangGraph 状态机执行计数'"
        icon="Connection"
        accent="primary"
        :source-kind="engineOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="engineOnline ? '实测统计' : '未连接'"
      />
      <KpiMetricCard
        label="Agent 成功率"
        :value="engineOnline && summary ? `${summary.success_rate_pct}%` : null"
        subtitle="基于真实 SUCCEEDED / 总运行计算"
        icon="TrendCharts"
        accent="success"
        :source-kind="engineOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="engineOnline ? '实测统计' : '未连接'"
      />
      <KpiMetricCard
        label="待人工审批 (HITL)"
        :value="engineOnline && summary ? summary.pending_approvals : null"
        unit="单"
        subtitle="高风险工具自动挂起 · SoD 禁自批"
        icon="Stamp"
        accent="warning"
        :source-kind="engineOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="engineOnline ? 'HITL 队列' : '未连接'"
      />
      <KpiMetricCard
        label="Agent 消耗 Token"
        :value="engineOnline && summary ? summary.total_tokens : null"
        :subtitle="engineOnline ? costSummaryText : '经由 M3 Model Gateway 归集'"
        icon="Coin"
        accent="cyan"
        :source-kind="engineOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="engineOnline ? '多币种归集' : '未连接'"
      />
    </div>

    <!-- Master-Detail Studio Layout -->
    <div class="studio-layout">
      <!-- Left: Registered Agent Registry List -->
      <GlassCard variant="ai" class="studio-left">
        <div class="studio-filter-bar">
          <el-input v-model="keyword" size="small" placeholder="按名称 / 编码筛选 Agent..." clearable />
        </div>

        <div v-if="filteredAgents.length > 0" class="agent-list">
          <div
            v-for="ag in filteredAgents"
            :key="ag.id"
            class="agent-item"
            :class="{ selected: selectedAgent?.id === ag.id }"
            @click="selectAgent(ag)"
          >
            <div class="agent-item-top">
              <strong>{{ ag.agent_name }}</strong>
              <el-tag size="small" :type="ag.status === 'ACTIVE' ? 'success' : 'info'">{{ ag.status }}</el-tag>
            </div>
            <div class="agent-item-meta">
              <code>{{ ag.agent_code }}</code> · v{{ ag.version }} · {{ ag.agent_type }}
            </div>
            <div class="agent-item-desc">{{ ag.description || '无描述' }}</div>
          </div>
        </div>
        <el-empty v-else description="当前租户暂无已注册 Agent" :image-size="64" />
      </GlassCard>

      <!-- Right: Agent Detail, Run Workbench & Run Inspector -->
      <GlassCard class="studio-right">
        <el-tabs v-model="mainTab">
          <el-tab-pane label="运行工作台 & HITL 审批" name="workbench">
            <AgentRunWorkbench
              :selected-agent="selectedAgent"
              :approvals="approvals"
              :can-run="canRun"
              :can-approve="canApprove"
              @run-completed="handleRunCompleted"
              @refresh="loadAll"
            />
          </el-tab-pane>

          <el-tab-pane label="执行历史 / 拓扑 / 检查点 / 日志" name="history">
            <AgentRunInspectorPanel
              :runs-page="runsPage"
              :summary="summary"
              :initial-run-id="focusedRunId"
              :can-run="canRun"
              :can-manage="canManage"
              @refresh="loadAll"
              @query-change="handleRunsQueryChange"
            />
          </el-tab-pane>

          <el-tab-pane label="Agent 详情、版本与工具权限" name="detail">
            <template v-if="selectedAgent">
              <div class="detail-actions">
                <el-descriptions :column="2" border size="small">
                  <el-descriptions-item label="Agent ID"><code>{{ selectedAgent.agent_id }}</code></el-descriptions-item>
                  <el-descriptions-item label="编码 / 版本">
                    <code>{{ selectedAgent.agent_code }}</code> · v{{ selectedAgent.version }}
                  </el-descriptions-item>
                  <el-descriptions-item label="模型路由策略">
                    {{ selectedAgent.model_policy.routing_strategy }} · {{ selectedAgent.model_policy.model_name || '自动路由' }}
                  </el-descriptions-item>
                  <el-descriptions-item label="运行护栏">
                    Max Steps {{ selectedAgent.configuration.max_steps }} · Timeout {{ selectedAgent.configuration.timeout_seconds }}s
                  </el-descriptions-item>
                  <el-descriptions-item label="允许工具白名单" :span="2">
                    <el-tag v-for="t in selectedAgent.tool_permissions" :key="t" size="small" effect="plain" style="margin-right: 6px">
                      {{ t }}
                    </el-tag>
                    <span v-if="selectedAgent.tool_permissions.length === 0" class="muted">纯推理模式（无外部工具）</span>
                  </el-descriptions-item>
                </el-descriptions>

                <div v-if="canManage" style="margin-top: 10px">
                  <el-button
                    size="small"
                    :type="selectedAgent.status === 'ACTIVE' ? 'warning' : 'success'"
                    plain
                    @click="toggleAgentStatus(selectedAgent)"
                  >
                    {{ selectedAgent.status === 'ACTIVE' ? '停用 Agent' : '启用 Agent' }}
                  </el-button>
                </div>

                <h4 class="section-sub">不可变版本历史（{{ versions.length }}）</h4>
                <el-table :data="versions" border size="small" empty-text="暂无版本记录">
                  <el-table-column prop="version" label="版本" width="75">
                    <template #default="{ row }">v{{ row.version }}</template>
                  </el-table-column>
                  <el-table-column prop="system_prompt_version" label="Prompt 版本" width="110" />
                  <el-table-column prop="change_summary" label="变更摘要" min-width="180" />
                  <el-table-column label="时间" width="160">
                    <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
                  </el-table-column>
                </el-table>

                <h4 class="section-sub">已注册受控工具目录（{{ tools.length }}）</h4>
                <el-table :data="tools" border size="small" empty-text="暂无受控工具">
                  <el-table-column prop="tool_name" label="工具名称" width="180">
                    <template #default="{ row }"><code class="eaop-code-pill">{{ row.tool_name }}</code></template>
                  </el-table-column>
                  <el-table-column prop="tool_type" label="类型" width="135" />
                  <el-table-column prop="risk_level" label="风险" width="90" />
                  <el-table-column label="需审批" width="85">
                    <template #default="{ row }">{{ row.requires_approval ? '是' : '否' }}</template>
                  </el-table-column>
                  <el-table-column prop="description" label="描述" min-width="160" show-overflow-tooltip />
                </el-table>
              </div>
            </template>
            <el-empty v-else description="请先在左侧选择一个 Agent 查看详细定义与版本" :image-size="60" />
          </el-tab-pane>
        </el-tabs>
      </GlassCard>
    </div>

    <AgentRegistryDialog
      v-model:agent-dialog-visible="agentDialogVisible"
      v-model:tool-dialog-visible="toolDialogVisible"
      :tools="tools"
      @saved="loadAll"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import AgentRegistryDialog from './components/AgentRegistryDialog.vue'
import AgentRunWorkbench from './components/AgentRunWorkbench.vue'
import AgentRunInspectorPanel from './components/AgentRunInspectorPanel.vue'
import {
  checkAgentEngineHealthApi,
  getAgentObservabilitySummaryApi,
  listAgentRunsApi,
  listAgentToolsApi,
  listAgentVersionsApi,
  listAgentsApi,
  listApprovalsApi,
  updateAgentApi,
} from '@/api/agentEngine'
import { extractErrorMessage } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type {
  AgentApprovalRecord,
  AgentObservabilitySummary,
  AgentRecord,
  AgentRunRecord,
  AgentRunsPage,
  AgentToolRecord,
  AgentVersionRecord,
} from '@/types/agentEngine'
import { formatDateTime } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()

const loading = ref(false)
const engineOnline = ref(false)
const loadError = ref('')
const keyword = ref('')
const mainTab = ref('workbench')
const agentDialogVisible = ref(false)
const toolDialogVisible = ref(false)

const agents = ref<AgentRecord[]>([])
const tools = ref<AgentToolRecord[]>([])
const versions = ref<AgentVersionRecord[]>([])
const approvals = ref<AgentApprovalRecord[]>([])
const summary = ref<AgentObservabilitySummary | null>(null)
const runsPage = ref<AgentRunsPage>({ items: [], total: 0, page: 1, page_size: 20 })
const runsQuery = ref<{ page: number; page_size: number; run_id: string }>({ page: 1, page_size: 20, run_id: '' })
const selectedAgent = ref<AgentRecord | null>(null)
const focusedRunId = ref<string | null>(null)
let runsRequestSeq = 0

const canManage = computed(() => {
  if (auth.isSupervisory) return false
  if (auth.hasPermission('ai:agent:manage')) return true
  const roles = auth.profile?.roles ?? []
  return roles.some((r) => ['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN'].includes(r))
})

const canRun = computed(() => {
  if (auth.isSupervisory) return false
  if (auth.hasPermission('ai:agent:run')) return true
  const roles = auth.profile?.roles ?? []
  if (roles.some((r) => ['PLATFORM_SECURITY_AUDITOR', 'GROUP_AUDITOR', 'AUDITOR'].includes(r))) return false
  return roles.length > 0
})

const canApprove = computed(() => {
  if (auth.isSupervisory) return false
  if (auth.hasPermission('ai:approval:review')) return true
  const roles = auth.profile?.roles ?? []
  return roles.some((r) => ['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN', 'APPROVER', 'FINANCE_APPROVER'].includes(r))
})

const filteredAgents = computed(() => {
  const q = keyword.value.trim().toLowerCase()
  if (!q) return agents.value
  return agents.value.filter(
    (a) => a.agent_name.toLowerCase().includes(q) || a.agent_code.toLowerCase().includes(q)
  )
})

const costSummaryText = computed(() => {
  const entries = Object.entries(summary.value?.costs_by_currency ?? {})
  if (entries.length === 0) return '暂无计费成本'
  return entries.map(([c, amt]) => `${amt} ${c}`).join(' · ')
})

async function selectAgent(ag: AgentRecord): Promise<void> {
  selectedAgent.value = ag
  try {
    versions.value = await listAgentVersionsApi(ag.id)
  } catch {
    versions.value = []
  }
}

async function toggleAgentStatus(ag: AgentRecord): Promise<void> {
  const next = ag.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE'
  try {
    const updated = await updateAgentApi(ag.id, { status: next })
    selectedAgent.value = updated
    ElMessage.success(`Agent 状态已切换为 ${next}`)
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新 Agent 状态失败'))
  }
}

async function fetchRunsPage(): Promise<void> {
  const seq = ++runsRequestSeq
  const res = await listAgentRunsApi({
    page: runsQuery.value.page,
    page_size: runsQuery.value.page_size,
    run_id: runsQuery.value.run_id || undefined,
  })
  if (seq === runsRequestSeq) {
    runsPage.value = res
  }
}

async function handleRunsQueryChange(next: { page: number; page_size: number; run_id: string }): Promise<void> {
  runsQuery.value = { ...next }
  try {
    await fetchRunsPage()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '查询运行历史失败'))
  }
}

async function handleRunCompleted(run: AgentRunRecord): Promise<void> {
  focusedRunId.value = run.id
  await loadAll()
}

async function loadAll(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const h = await checkAgentEngineHealthApi()
    engineOnline.value = h.status === 'ready' || h.status === 'degraded'
  } catch {
    engineOnline.value = false
    agents.value = []
    tools.value = []
    versions.value = []
    approvals.value = []
    summary.value = null
    runsPage.value = { items: [], total: 0, page: 1, page_size: 20 }
    selectedAgent.value = null
    loading.value = false
    return
  }

  const errs: string[] = []
  await Promise.allSettled([
    listAgentsApi()
      .then((res) => {
        agents.value = res
        if (res.length > 0 && (!selectedAgent.value || !res.some((x) => x.id === selectedAgent.value?.id))) {
          void selectAgent(res[0])
        } else if (res.length === 0) {
          selectedAgent.value = null
        }
      })
      .catch((e) => errs.push(`Agent 列表: ${extractErrorMessage(e)}`)),
    listAgentToolsApi()
      .then((res) => {
        tools.value = res
      })
      .catch(() => {
        tools.value = []
      }),
    fetchRunsPage()
      .catch((e) => errs.push(`运行记录: ${extractErrorMessage(e)}`)),
    listApprovalsApi()
      .then((res) => {
        approvals.value = res
      })
      .catch(() => {
        approvals.value = []
      }),
    getAgentObservabilitySummaryApi()
      .then((res) => {
        summary.value = res
      })
      .catch(() => {
        summary.value = null
      }),
  ])

  if (errs.length > 0) {
    loadError.value = `部分 Agent Engine 接口返回异常：${errs.join('；')}`
  }
  loading.value = false
}

onMounted(() => {
  void loadAll()
})
</script>

<style scoped>
.agents-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.header-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.kpi-strip {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
  gap: 14px;
}
.studio-layout {
  display: grid;
  grid-template-columns: 310px minmax(0, 1fr);
  gap: 16px;
}
.studio-left {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.agent-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 520px;
  overflow: auto;
}
.agent-item {
  padding: 12px;
  border-radius: 9px;
  background: rgba(3, 7, 18, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  cursor: pointer;
  transition: border-color 0.2s, background 0.2s;
}
.agent-item:hover,
.agent-item.selected {
  border-color: var(--eaop-primary);
  background: rgba(56, 189, 248, 0.1);
}
.agent-item-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  color: var(--eaop-text-primary);
}
.agent-item-meta {
  font-size: 11px;
  color: var(--eaop-text-secondary);
  margin-top: 4px;
}
.agent-item-desc {
  font-size: 11.5px;
  color: var(--eaop-text-muted);
  margin-top: 4px;
  line-height: 1.45;
}
.section-sub {
  margin: 16px 0 8px;
  font-size: 13px;
  color: var(--eaop-primary);
}
.muted {
  color: var(--eaop-text-muted);
  font-size: 12px;
}
@media (max-width: 1080px) {
  .studio-layout {
    grid-template-columns: 1fr;
  }
}
</style>
