<template>
  <div class="insp-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">运行历史、拓扑回放、检查点与失败分析（共 {{ runsPage.total }} 条）</span>
        <span class="toolbar-desc">点击任意运行记录即可下钻查看 LangGraph 实时节点拓扑、工具审计、PG16 检查点及 Append-Only 日志</span>
      </div>
      <div class="toolbar-actions">
        <el-input
          v-model="runIdSearch"
          size="small"
          clearable
          placeholder="按 Run ID 检索..."
          style="width: 210px"
          @keyup.enter="handleSearchRunId"
          @clear="handleSearchRunId"
        />
        <el-button size="small" type="primary" plain @click="handleSearchRunId">检索</el-button>
        <el-button v-if="canManage" size="small" type="warning" plain :loading="recovering" @click="handleRecoverStale">
          恢复过期 Worker 任务
        </el-button>
        <el-button size="small" @click="emit('refresh')">刷新历史</el-button>
      </div>
    </div>

    <el-table :data="runsPage.items" border size="small" highlight-current-row empty-text="当前租户暂无 Agent 运行历史" @row-click="selectRun">
      <el-table-column label="Run ID / Trace" min-width="180">
        <template #default="{ row }">
          <div><code class="eaop-code-pill">{{ row.run_id.slice(0, 14) }}</code></div>
          <div class="sub">{{ row.trace_id }}</div>
        </template>
      </el-table-column>
      <el-table-column prop="agent_code" label="Agent" width="145">
        <template #default="{ row }">{{ row.agent_code }} v{{ row.agent_version }}</template>
      </el-table-column>
      <el-table-column label="状态" width="115">
        <template #default="{ row }">
          <el-tag
            size="small"
            :type="row.status === 'SUCCEEDED' ? 'success' : row.status === 'WAITING' || row.status === 'RUNNING' ? 'warning' : row.status === 'FAILED' || row.status === 'TIMEOUT' ? 'danger' : 'info'"
          >
            {{ row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="步数 / 重试" width="105">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.step_count }} 步 · R{{ row.retry_count }}</span>
        </template>
      </el-table-column>
      <el-table-column label="Tokens / 成本" width="155">
        <template #default="{ row }">
          <div class="tabular-num">{{ row.total_tokens }} tok</div>
          <div class="sub tabular-num">{{ row.total_cost }} {{ row.currency }}</div>
        </template>
      </el-table-column>
      <el-table-column label="开始时间" width="155">
        <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="100" fixed="right">
        <template #default="{ row }">
          <el-button size="small" link type="primary" @click.stop="selectRun(row)">下钻检查</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="pagination-row">
      <el-pagination
        background
        layout="total, sizes, prev, pager, next"
        size="small"
        :total="runsPage.total"
        :current-page="runsPage.page"
        :page-size="runsPage.page_size"
        :page-sizes="[10, 20, 50, 100]"
        @current-change="handlePageChange"
        @size-change="handlePageSizeChange"
      />
    </div>

    <!-- Selected Run Drilldown -->
    <div v-if="activeRun" class="drill-box">
      <div class="drill-head">
        <div>
          <strong>运行追踪详情：<code>{{ activeRun.run_id }}</code></strong>
          <span class="sub"> · Agent: {{ activeRun.agent_code }} · 当前节点: {{ activeRun.current_node || '—' }} · Fencing #{{ activeRun.fencing_token }}</span>
        </div>
        <el-tag size="small">{{ activeRun.status }}</el-tag>
      </div>

      <el-tabs v-model="subTab">
        <el-tab-pane label="单 Agent 执行拓扑" name="graph">
          <LangGraphCanvas
            v-if="runGraph"
            :graph="runGraph"
            :selected-node-id="selectedNode?.id ?? null"
            @select-node="(n) => (selectedNode = n)"
          />
          <el-empty v-else description="正在加载单 Agent 执行拓扑..." :image-size="48" />
        </el-tab-pane>

        <el-tab-pane :label="`工具调用记录 (${toolCalls.length})`" name="tools">
          <el-table :data="toolCalls" border size="small" empty-text="本次运行未触发工具调用">
            <el-table-column prop="tool_name" label="工具" width="160">
              <template #default="{ row }"><code class="eaop-code-pill">{{ row.tool_name }}</code></template>
            </el-table-column>
            <el-table-column prop="tool_type" label="协议" width="130" />
            <el-table-column prop="status" label="状态" width="135">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'SUCCEEDED' ? 'success' : 'danger'">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="耗时" width="85">
              <template #default="{ row }">{{ row.duration_ms }}ms</template>
            </el-table-column>
            <el-table-column prop="error_message" label="异常 / 审计说明" min-width="180" show-overflow-tooltip>
              <template #default="{ row }">{{ row.error_message || JSON.stringify(row.output_summary) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`PG16 检查点 (${checkpoints.length})`" name="checkpoints">
          <el-table :data="checkpoints" border size="small" empty-text="暂无持久化检查点">
            <el-table-column prop="checkpoint_id" label="Checkpoint ID" min-width="190">
              <template #default="{ row }"><code class="eaop-code-pill">{{ row.checkpoint_id }}</code></template>
            </el-table-column>
            <el-table-column prop="node_name" label="节点" width="140" />
            <el-table-column prop="step_number" label="Step" width="75" />
            <el-table-column label="时间" width="155">
              <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column v-if="canRun" label="操作" width="120">
              <template #default="{ row }">
                <el-button
                  v-if="['FAILED', 'TIMEOUT'].includes(activeRun.status)"
                  size="small"
                  link
                  type="warning"
                  :disabled="detailLoading || resuming"
                  @click="handleResumeFromCheckpoint(row.checkpoint_id)"
                >
                  从此断点续跑
                </el-button>
                <span v-else class="sub">{{ activeRun.status === 'WAITING' ? '审批驱动' : '—' }}</span>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane :label="`执行日志 (${events.length})`" name="events">
          <el-table :data="events" border size="small" max-height="260" empty-text="暂无执行事件">
            <el-table-column prop="event_type" label="事件" width="185">
              <template #default="{ row }"><code class="eaop-code-pill">{{ row.event_type }}</code></template>
            </el-table-column>
            <el-table-column prop="node_name" label="节点" width="135" />
            <el-table-column prop="status" label="状态" width="105" />
            <el-table-column label="耗时 / Tok" width="115">
              <template #default="{ row }">{{ row.latency_ms }}ms · {{ row.tokens }}</template>
            </el-table-column>
            <el-table-column label="详情 / 错误" min-width="200" show-overflow-tooltip>
              <template #default="{ row }">{{ row.error_message || JSON.stringify(row.payload) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="失败归因分析" name="failures">
          <el-table :data="summary?.failure_breakdown ?? []" border size="small" empty-text="当前租户暂无失败记录">
            <el-table-column prop="error_code" label="错误码分类" min-width="200">
              <template #default="{ row }"><code class="eaop-code-pill">{{ row.error_code }}</code></template>
            </el-table-column>
            <el-table-column prop="count" label="累计发生次数" width="140" />
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import LangGraphCanvas from '@/views/orchestration/LangGraphCanvas.vue'
import {
  getRunCheckpointsApi,
  getRunEventsApi,
  getRunGraphApi,
  getRunToolCallsApi,
  recoverStaleRunsApi,
  resumeAgentRunApi,
} from '@/api/agentEngine'
import { extractErrorMessage } from '@/api/client'
import type {
  AgentCheckpointRecord,
  AgentObservabilitySummary,
  AgentRunEventRecord,
  AgentRunRecord,
  AgentRunsPage,
  AgentToolCallRecord,
  SingleAgentGraphSnapshot,
} from '@/types/agentEngine'
import type { OrchestrationNodeSpec } from '@/types/console'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  runsPage: AgentRunsPage
  summary: AgentObservabilitySummary | null
  initialRunId?: string | null
  canRun: boolean
  canManage: boolean
}>()

const emit = defineEmits<{
  refresh: []
  queryChange: [query: { page: number; page_size: number; run_id: string }]
}>()

const subTab = ref('graph')
const activeRun = ref<AgentRunRecord | null>(null)
const runGraph = ref<SingleAgentGraphSnapshot | null>(null)
const selectedNode = ref<OrchestrationNodeSpec | null>(null)
const toolCalls = ref<AgentToolCallRecord[]>([])
const checkpoints = ref<AgentCheckpointRecord[]>([])
const events = ref<AgentRunEventRecord[]>([])
const recovering = ref(false)
const detailLoading = ref(false)
const resuming = ref(false)
const runIdSearch = ref('')
let selectRequestSeq = 0

function handleSearchRunId(): void {
  emit('queryChange', {
    page: 1,
    page_size: props.runsPage.page_size,
    run_id: runIdSearch.value.trim(),
  })
}

function handlePageChange(page: number): void {
  emit('queryChange', {
    page,
    page_size: props.runsPage.page_size,
    run_id: runIdSearch.value.trim(),
  })
}

function handlePageSizeChange(pageSize: number): void {
  emit('queryChange', {
    page: 1,
    page_size: pageSize,
    run_id: runIdSearch.value.trim(),
  })
}

async function selectRun(run: AgentRunRecord): Promise<void> {
  const seq = ++selectRequestSeq
  const targetRunId = run.id
  activeRun.value = run
  detailLoading.value = true
  // AI11: Clear stale detail state immediately before fetching new run
  selectedNode.value = null
  runGraph.value = null
  toolCalls.value = []
  checkpoints.value = []
  events.value = []

  const [g, tc, ck, ev] = await Promise.allSettled([
    getRunGraphApi(targetRunId),
    getRunToolCallsApi(targetRunId),
    getRunCheckpointsApi(targetRunId),
    getRunEventsApi(targetRunId),
  ])

  // AI11: Discard out-of-order / stale responses if user already switched runs
  if (seq !== selectRequestSeq || activeRun.value?.id !== targetRunId) {
    return
  }

  runGraph.value = g.status === 'fulfilled' ? g.value : null
  toolCalls.value = tc.status === 'fulfilled' ? tc.value : []
  checkpoints.value = ck.status === 'fulfilled' ? ck.value : []
  events.value = ev.status === 'fulfilled' ? ev.value : []
  detailLoading.value = false
}

watch(
  () => [props.runsPage.items, props.initialRunId] as const,
  ([items, initId]) => {
    if (initId) {
      const hit = items.find((x) => x.id === initId)
      if (hit) {
        void selectRun(hit)
        return
      }
    }
    if (!activeRun.value && items.length > 0) {
      void selectRun(items[0])
    }
  },
  { immediate: true }
)

async function handleResumeFromCheckpoint(checkpointId: string): Promise<void> {
  if (!activeRun.value || detailLoading.value || resuming.value) return
  resuming.value = true
  try {
    const res = await resumeAgentRunApi(activeRun.value.id, checkpointId)
    ElMessage.success(`已从检查点 ${checkpointId.slice(0, 10)} 恢复运行：${res.status}`)
    emit('refresh')
    await selectRun(res)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '从检查点恢复失败'))
  } finally {
    resuming.value = false
  }
}

async function handleRecoverStale(): Promise<void> {
  recovering.value = true
  try {
    const res = await recoverStaleRunsApi()
    ElMessage.success(`已扫描并恢复 ${res.recovered_count} 个过期 Worker 任务`)
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '恢复任务失败'))
  } finally {
    recovering.value = false
  }
}
</script>

<style scoped>
.insp-wrap {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.toolbar-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.toolbar-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}
.toolbar-desc,
.sub {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
.toolbar-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.pagination-row {
  display: flex;
  justify-content: flex-end;
}
.drill-box {
  padding: 14px;
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.48);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.drill-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
}
</style>
