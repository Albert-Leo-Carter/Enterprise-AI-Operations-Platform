<template>
  <div class="wb-wrap">
    <div class="wb-grid">
      <!-- Launch Run Form -->
      <div class="wb-box">
        <div class="box-head">
          <h4>发起 Agent 运行任务（LangGraph Runtime）</h4>
          <el-tag v-if="selectedAgent" size="small" type="primary" effect="plain">
            {{ selectedAgent.agent_code }} · v{{ selectedAgent.version }}
          </el-tag>
        </div>

        <el-form :model="runForm" label-position="top" size="small">
          <el-form-item label="任务指令 (Prompt)">
            <el-input
              v-model="runForm.prompt"
              type="textarea"
              :rows="4"
              placeholder="输入业务任务指令；所有推理经 M3 Model Gateway 执行，租户上下文不可篡改。"
            />
          </el-form-item>
          <div class="row-2">
            <el-form-item label="会话 ID (用户独立短期记忆作用域)">
              <el-input v-model="runForm.session_id" placeholder="自动按用户生成独立 sess-..." />
            </el-form-item>
            <el-form-item label="幂等键 (Idempotency-Key)">
              <el-input v-model="runForm.idempotency_key" placeholder="可选，防止重复提交副作用" />
            </el-form-item>
          </div>
          <div class="btn-row">
            <el-button
              type="primary"
              :loading="running"
              :disabled="!canRun || !selectedAgent || selectedAgent.status !== 'ACTIVE'"
              @click="handleLaunch"
            >
              启动 Agent 执行
            </el-button>
            <el-button
              v-if="latestRun && ['FAILED', 'TIMEOUT'].includes(latestRun.status) && canRun"
              type="warning"
              plain
              :loading="running"
              @click="handleResumeLatest"
            >
              从检查点恢复
            </el-button>
            <el-button
              v-if="latestRun && ['READY', 'QUEUED', 'RUNNING', 'WAITING'].includes(latestRun.status) && canRun"
              type="danger"
              plain
              @click="handleCancelLatest"
            >
              取消任务
            </el-button>
          </div>
        </el-form>
      </div>

      <!-- Live Execution Result & Receipt -->
      <div class="wb-box">
        <div class="box-head">
          <h4>实时状态与运行回执</h4>
          <el-tag v-if="latestRun" size="small" :type="statusTagType(latestRun.status)">
            {{ latestRun.status }}
          </el-tag>
        </div>

        <template v-if="latestRun">
          <div class="meta-strip tabular-num">
            <span>Run: <code>{{ latestRun.run_id.slice(0, 12) }}</code></span>
            <span>步数: {{ latestRun.step_count }}/{{ latestRun.max_steps }}</span>
            <span>Tokens: {{ latestRun.total_tokens }}</span>
            <strong>成本: {{ latestRun.total_cost }} {{ latestRun.currency }}</strong>
            <el-tag v-if="latestRun.idempotent_reused" size="small" type="info">幂等命中复用</el-tag>
          </div>
          <div v-if="latestRun.error_message" class="err-strip">
            [{{ latestRun.error_code }}] {{ latestRun.error_message }}
          </div>
          <pre class="answer-box">{{ latestRun.output_payload?.answer || (latestRun.status === 'WAITING' ? '任务已触发高风险人工审批门控，检查点已持久化，等待异人审批后自动续跑。' : '暂无输出') }}</pre>
        </template>
        <el-empty v-else description="选择左侧 ACTIVE 状态的 Agent 并发起任务，实时查看 LangGraph 推理结果与精确成本" :image-size="56" />
      </div>
    </div>

    <!-- Pending HITL Approvals (SoD Enforced) -->
    <div class="approval-box">
      <div class="box-head">
        <h4>人工介入审批队列（HITL · 强制 SoD 禁自批）</h4>
        <el-button size="small" link type="primary" @click="emit('refresh')">刷新审批</el-button>
      </div>
      <div class="approval-table-scroll">
        <el-table
          :data="approvals"
          border
          size="small"
          row-key="id"
          class="hitl-approval-table"
          style="width: 100%"
          empty-text="当前租户暂无待处理或历史人工审批单"
        >
          <el-table-column type="expand" width="42">
            <template #default="{ row }">
              <div class="hitl-expand-box">
                <div class="hitl-expand-meta">
                  <span><strong>审批单 ID:</strong> <code>{{ row.id }}</code></span>
                  <span><strong>关联 Run ID:</strong> <code>{{ row.run_id }}</code></span>
                  <span><strong>发起人 (User ID):</strong> <code>{{ row.requested_by }}</code></span>
                  <span><strong>触发节点:</strong> <code>{{ row.node_name }}</code></span>
                </div>
                <div class="hitl-expand-label">脱敏业务参数摘要（Proposed Action）</div>
                <pre class="hitl-expand-json">{{ formatSanitizedActionJson(row.proposed_action) }}</pre>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="tool_name" label="高风险工具" min-width="175">
            <template #default="{ row }">
              <el-tooltip :content="row.tool_name" placement="top" :show-after="200">
                <code class="eaop-code-pill hitl-tool-pill">{{ row.tool_name }}</code>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column label="关联 Run / 发起人" min-width="170">
            <template #default="{ row }">
              <div class="hitl-id-cell">
                <el-tooltip :content="`Run ID: ${row.run_id}`" placement="top" :show-after="200">
                  <code class="eaop-code-pill">{{ row.run_id.slice(0, 12) }}</code>
                </el-tooltip>
                <el-tooltip :content="`发起人: ${row.requested_by}`" placement="top" :show-after="200">
                  <span class="hitl-initiator">发起人: {{ row.requested_by.slice(0, 12) }}</span>
                </el-tooltip>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="业务单据 / 参数摘要" min-width="200">
            <template #default="{ row }">
              <el-tooltip
                :content="summarizeProposedAction(row.proposed_action)"
                placement="top"
                :show-after="200"
                popper-class="hitl-reason-tooltip"
              >
                <span class="hitl-reason-text">{{ summarizeProposedAction(row.proposed_action) }}</span>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column prop="risk_level" label="风险" width="76" align="center">
            <template #default="{ row }">
              <el-tag size="small" type="danger">{{ row.risk_level }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="reason" label="拦截原因" min-width="190">
            <template #default="{ row }">
              <el-tooltip
                :content="row.reason || '—'"
                placement="top"
                :show-after="200"
                :disabled="!row.reason"
                popper-class="hitl-reason-tooltip"
              >
                <span class="hitl-reason-text">{{ row.reason || '—' }}</span>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="106" align="center">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.status === 'APPROVED' ? 'success' : row.status === 'PENDING' ? 'warning' : row.status === 'CANCELLED' ? 'info' : 'danger'"
              >
                {{ row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="时间" width="160">
            <template #default="{ row }">
              <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
            </template>
          </el-table-column>
          <el-table-column
            v-if="canApprove"
            label="审批操作"
            width="184"
            min-width="184"
            fixed="right"
            class-name="hitl-action-col"
          >
            <template #default="{ row }">
              <div v-if="row.status === 'PENDING'" class="hitl-action-btns">
                <el-button size="small" link type="success" @click="handleReview(row, 'APPROVED')">批准并续跑</el-button>
                <el-button size="small" link type="danger" @click="handleReview(row, 'REJECTED')">驳回</el-button>
              </div>
              <span v-else class="muted">已处理</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { cancelAgentRunApi, createAgentRunApi, resumeAgentRunApi, reviewApprovalApi } from '@/api/agentEngine'
import { extractErrorMessage } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type { AgentApprovalRecord, AgentRecord, AgentRunRecord } from '@/types/agentEngine'
import { formatDateTime } from '@/utils/format'

const SENSITIVE_KEY_RE = /(token|secret|password|passwd|api[_-]?key|authorization|credential|cookie|private[_-]?key)/i

function buildUserScopedSessionId(userId?: string | null): string {
  const userTag = (userId || 'anon').replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 12) || 'anon'
  const rand = Math.random().toString(36).slice(2, 8)
  return `sess-${userTag}-${rand}`
}

function sanitizeValue(val: unknown): unknown {
  if (val === null || val === undefined) return val
  if (Array.isArray(val)) return val.map(sanitizeValue)
  if (typeof val === 'object') {
    const out: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(val as Record<string, unknown>)) {
      if (SENSITIVE_KEY_RE.test(k)) {
        out[k] = '***REDACTED***'
      } else {
        out[k] = sanitizeValue(v)
      }
    }
    return out
  }
  return val
}

function extractBusinessArgs(proposedAction: Record<string, unknown> | null | undefined): Record<string, unknown> {
  if (!proposedAction || typeof proposedAction !== 'object') return {}
  const nested = proposedAction.arguments
  const raw = nested && typeof nested === 'object' && !Array.isArray(nested)
    ? (nested as Record<string, unknown>)
    : proposedAction
  return sanitizeValue(raw) as Record<string, unknown>
}

function summarizeProposedAction(proposedAction: Record<string, unknown> | null | undefined): string {
  const clean = extractBusinessArgs(proposedAction)
  const entries = Object.entries(clean).filter(([k]) => !['tool_name', 'tool_call_id', 'args_sha256'].includes(k))
  if (entries.length === 0) return '无附加业务参数'
  return entries
    .slice(0, 4)
    .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
    .join(', ')
}

function formatSanitizedActionJson(proposedAction: Record<string, unknown> | null | undefined): string {
  return JSON.stringify(sanitizeValue(proposedAction ?? {}), null, 2)
}

const props = defineProps<{
  selectedAgent: AgentRecord | null
  approvals: AgentApprovalRecord[]
  canRun: boolean
  canApprove: boolean
}>()

const emit = defineEmits<{
  runCompleted: [run: AgentRunRecord]
  refresh: []
}>()

const auth = useAuthStore()
const running = ref(false)
const latestRun = ref<AgentRunRecord | null>(null)
const runForm = reactive({
  prompt: '请核查当前租户业务运行摘要并给出可执行建议。',
  session_id: buildUserScopedSessionId(auth.profile?.user_id),
  idempotency_key: '',
})

watch(
  () => auth.profile?.user_id,
  (uid) => {
    if (uid) {
      runForm.session_id = buildUserScopedSessionId(uid)
    }
  }
)

function statusTagType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'SUCCEEDED') return 'success'
  if (status === 'WAITING' || status === 'RUNNING' || status === 'QUEUED') return 'warning'
  if (status === 'FAILED' || status === 'TIMEOUT') return 'danger'
  return 'info'
}

async function handleLaunch(): Promise<void> {
  if (!props.selectedAgent) return
  if (!runForm.prompt.trim()) {
    ElMessage.warning('请输入任务指令')
    return
  }
  running.value = true
  try {
    const res = await createAgentRunApi({
      agent_id: props.selectedAgent.id,
      prompt: runForm.prompt.trim(),
      session_id: runForm.session_id.trim() || undefined,
      idempotency_key: runForm.idempotency_key.trim() || undefined,
      auto_start: true,
    })
    latestRun.value = res
    ElMessage.success(res.idempotent_reused ? '幂等命中，已返回既有运行记录' : `任务执行完成：${res.status}`)
    emit('runCompleted', res)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '发起 Agent 运行失败'))
  } finally {
    running.value = false
  }
}

async function handleResumeLatest(): Promise<void> {
  if (!latestRun.value) return
  running.value = true
  try {
    const res = await resumeAgentRunApi(latestRun.value.id, latestRun.value.current_checkpoint_id || undefined)
    latestRun.value = res
    ElMessage.success(`已从检查点恢复：${res.status}`)
    emit('runCompleted', res)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '恢复运行失败'))
  } finally {
    running.value = false
  }
}

async function handleCancelLatest(): Promise<void> {
  if (!latestRun.value) return
  try {
    const res = await cancelAgentRunApi(latestRun.value.id)
    latestRun.value = res
    ElMessage.info('任务已取消')
    emit('runCompleted', res)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '取消任务失败'))
  }
}

async function handleReview(ap: AgentApprovalRecord, decision: 'APPROVED' | 'REJECTED'): Promise<void> {
  if (decision === 'APPROVED') {
    const argSummary = summarizeProposedAction(ap.proposed_action)
    try {
      await ElMessageBox.confirm(
        `工具：${ap.tool_name}（风险：${ap.risk_level}）\n关联 Run ID：${ap.run_id}\n发起人：${ap.requested_by}\n脱敏参数摘要：${argSummary}`,
        '确认批准高风险工具执行并续跑？',
        {
          confirmButtonText: '确认批准并续跑',
          cancelButtonText: '取消',
          type: 'warning',
        }
      )
    } catch {
      return
    }
  }
  try {
    const res = await reviewApprovalApi(ap.id, {
      decision,
      comment: decision === 'APPROVED' ? 'Approved via EAOP Console' : 'Rejected via EAOP Console',
      auto_resume: true,
    })
    latestRun.value = res.run
    ElMessage.success(`审批已${decision === 'APPROVED' ? '通过并恢复运行' : '驳回'}`)
    emit('runCompleted', res.run)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '审批操作失败（请确认是否触发 SoD 禁自批）'))
  }
}
</script>

<style scoped>
.wb-wrap {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.wb-grid {
  display: grid;
  grid-template-columns: 1fr 1.15fr;
  gap: 14px;
}
.wb-box,
.approval-box {
  padding: 14px;
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.48);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.box-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.box-head h4 {
  margin: 0;
  font-size: 13px;
  color: var(--eaop-primary);
}
.row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.btn-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.meta-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: var(--eaop-text-secondary);
  padding: 8px 10px;
  border-radius: 8px;
  background: rgba(56, 189, 248, 0.08);
  border: 1px solid rgba(56, 189, 248, 0.22);
}
.err-strip {
  padding: 8px 10px;
  border-radius: 6px;
  background: rgba(239, 68, 68, 0.14);
  border: 1px solid rgba(239, 68, 68, 0.35);
  color: #fca5a5;
  font-size: 12px;
}
.answer-box {
  margin: 0;
  padding: 12px;
  border-radius: 8px;
  min-height: 110px;
  max-height: 220px;
  overflow: auto;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid var(--eaop-border-subtle);
  color: var(--eaop-text-primary);
  font-family: var(--eaop-font-mono);
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
}
.muted {
  color: var(--eaop-text-muted);
  font-size: 12px;
}
.approval-table-scroll {
  width: 100%;
  overflow-x: auto;
}
.hitl-tool-pill {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: middle;
}
.hitl-reason-text {
  display: block;
  width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hitl-id-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.hitl-initiator {
  font-size: 11px;
  color: var(--eaop-text-muted);
}
.hitl-expand-box {
  padding: 10px 14px;
  background: rgba(15, 23, 42, 0.55);
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.hitl-expand-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--eaop-text-secondary);
}
.hitl-expand-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--eaop-primary);
}
.hitl-expand-json {
  margin: 0;
  padding: 8px 10px;
  border-radius: 6px;
  background: rgba(2, 6, 23, 0.7);
  border: 1px solid var(--eaop-border-subtle);
  font-family: var(--eaop-font-mono);
  font-size: 11.5px;
  color: var(--eaop-text-primary);
  overflow-x: auto;
}
.hitl-action-btns {
  display: inline-flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 10px;
  white-space: nowrap;
}
.hitl-action-btns :deep(.el-button + .el-button) {
  margin-left: 0;
}
.hitl-approval-table :deep(td.el-table-fixed-column--right),
.hitl-approval-table :deep(td.hitl-action-col) {
  background-color: var(--eaop-bg-elevated) !important;
  box-shadow: -10px 0 16px -10px rgba(2, 6, 23, 0.92);
}
.hitl-approval-table :deep(th.el-table-fixed-column--right),
.hitl-approval-table :deep(th.hitl-action-col),
.hitl-approval-table :deep(tr.hover-row > td.el-table-fixed-column--right),
.hitl-approval-table :deep(tr:hover > td.el-table-fixed-column--right) {
  background-color: var(--eaop-bg-surface) !important;
}
@media (max-width: 980px) {
  .wb-grid {
    grid-template-columns: 1fr;
  }
}
</style>
