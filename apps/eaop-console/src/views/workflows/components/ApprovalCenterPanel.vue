<template>
  <div class="appr-panel">
    <div class="panel-toolbar">
      <div class="toolbar-left">
        <h3 class="section-title">集团多级审批中心</h3>
        <el-select
          v-model="statusFilter"
          size="small"
          style="width: 150px"
          @change="onFilterChange"
        >
          <el-option label="待办审批 (PENDING)" value="PENDING" />
          <el-option label="全部审批单" value="" />
          <el-option label="已批准 (APPROVED)" value="APPROVED" />
          <el-option label="已驳回 (REJECTED)" value="REJECTED" />
          <el-option label="已取消 (CANCELLED)" value="CANCELLED" />
          <el-option label="已超时 (TIMEOUT)" value="TIMEOUT" />
        </el-select>
        <el-select
          v-model="sourceAppFilter"
          size="small"
          clearable
          placeholder="全部来源应用"
          style="width: 150px"
          @change="onFilterChange"
        >
          <el-option label="全部来源应用" value="" />
          <el-option label="reconcilex" value="reconcilex" />
          <el-option label="iam" value="iam" />
          <el-option label="agent_engine" value="agent_engine" />
          <el-option label="orchestration" value="orchestration" />
          <el-option label="general" value="general" />
        </el-select>
        <el-button size="small" plain :loading="loadingList" @click="loadRequests">刷新待办</el-button>
      </div>
      <div class="toolbar-right">
        <el-tag size="small" type="info" effect="plain">SoD 双人异人复核 + SHA-256 快照防篡改</el-tag>
      </div>
    </div>

    <div class="appr-table-scroll">
      <el-table :data="pagedRequests" v-loading="loadingList" size="small" border class="appr-table">
        <el-table-column label="审批单 / 业务单号" min-width="210">
          <template #default="{ row }">
            <div class="title-cell">
              <span class="req-title">{{ row.title }}</span>
              <div class="req-meta">
                <code class="mono-code">{{ row.business_key }}</code>
                <el-tag size="small" effect="plain">{{ row.source_app }}</el-tag>
                <span class="sub-dim">{{ row.template_code }}</span>
              </div>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="金额与币种" width="165">
          <template #default="{ row }">
            <div class="amount-cell">
              <span v-if="row.amount !== null && row.amount !== undefined" class="tabular-num amount-val">
                {{ row.amount }} {{ row.currency }}
              </span>
              <span v-else class="sub-dim">无金额 ({{ row.currency }})</span>
              <el-tag v-if="row.matched_tier_code" size="small" type="info" effect="plain">
                {{ row.matched_tier_code }}
              </el-tag>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="发起人 / SoD" min-width="175">
          <template #default="{ row }">
            <div class="requester-cell">
              <span>{{ row.requested_by_email || shortId(row.requested_by) }}</span>
              <el-tag
                v-if="isSelfRequest(row)"
                size="small"
                type="danger"
                effect="dark"
                class="sod-badge"
              >
                SoD 禁自审
              </el-tag>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="业务快照 SHA-256" width="168">
          <template #default="{ row }">
            <el-tooltip :content="row.snapshot_sha256" placement="top">
              <code class="mono-code sha-chip">{{ row.snapshot_sha256.slice(0, 16) }}…</code>
            </el-tooltip>
          </template>
        </el-table-column>

        <el-table-column label="当前级次与进度" width="160">
          <template #default="{ row }">
            <div class="stage-cell">
              <span class="tabular-num">第 {{ row.current_stage_order }} / {{ row.total_stages }} 级</span>
              <span v-if="activeStageSummary(row)" class="sub-dim">{{ activeStageSummary(row) }}</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="108">
          <template #default="{ row }">
            <el-tag size="small" :type="approvalStatusType(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>

        <el-table-column label="创建时间" width="155">
          <template #default="{ row }">
            <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="275" fixed="right">
          <template #default="{ row }">
            <div class="appr-action-btns">
              <el-tooltip
                v-if="isSelfRequest(row) && row.status === 'PENDING'"
                content="SoD 合规拦截：发起人严禁审批或驳回本人提交的审批单"
                placement="top"
              >
                <span>
                  <el-button size="small" type="success" plain disabled>批准</el-button>
                </span>
              </el-tooltip>
              <el-button
                v-else
                size="small"
                type="success"
                plain
                :disabled="isReadonly || !canDecideApprovals || row.status !== 'PENDING'"
                @click="openDecisionDialog(row, 'APPROVE')"
              >
                批准
              </el-button>

              <el-button
                size="small"
                type="danger"
                plain
                :disabled="isReadonly || !canDecideApprovals || row.status !== 'PENDING' || isSelfRequest(row)"
                @click="openDecisionDialog(row, 'REJECT')"
              >
                驳回
              </el-button>

              <el-button
                size="small"
                type="warning"
                plain
                :disabled="isReadonly || !canDelegateApprovals || row.status !== 'PENDING'"
                @click="openDelegateDialog(row)"
              >
                转审
              </el-button>

              <el-button size="small" link type="primary" @click="openDecisionDrawer(row)">
                决策流水
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div v-if="requests.length > 0" class="pagination-bar">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="requests.length"
        :page-sizes="[10, 20, 50]"
        layout="total, sizes, prev, pager, next"
        size="small"
      />
    </div>

    <!-- Approve / Reject Anti-Misoperation Confirmation Dialog -->
    <el-dialog
      v-model="decisionDialogVisible"
      :title="decisionAction === 'APPROVE' ? '批准审批单 — 防误操作二次确认' : '驳回审批单 — 防误操作二次确认'"
      width="560px"
      destroy-on-close
    >
      <template v-if="decisionTarget">
        <el-alert
          v-if="isSelfRequest(decisionTarget)"
          title="SoD 双人异人复核拦截：当前登录用户为该审批单发起人，禁止执行自审操作。"
          type="error"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
        />
        <el-alert
          v-else
          :title="decisionAction === 'APPROVE'
            ? '请核对下方金额、币种与 SHA-256 业务快照摘要，提交后将写入 PG16 不可变审批决策流水。'
            : '驳回将立即终结整张审批单并取消后续待审级次，关联工作流也将同步进入 REJECTED 终态。'"
          :type="decisionAction === 'APPROVE' ? 'info' : 'warning'"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
        />

        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="审批标题" :span="2">{{ decisionTarget.title }}</el-descriptions-item>
          <el-descriptions-item label="业务单号">{{ decisionTarget.business_key }}</el-descriptions-item>
          <el-descriptions-item label="金额与币种">
            <strong class="tabular-num">
              {{ decisionTarget.amount !== null ? `${decisionTarget.amount} ${decisionTarget.currency}` : `无金额 (${decisionTarget.currency})` }}
            </strong>
          </el-descriptions-item>
          <el-descriptions-item label="发起人">{{ decisionTarget.requested_by_email || decisionTarget.requested_by }}</el-descriptions-item>
          <el-descriptions-item label="当前级次">
            第 {{ decisionTarget.current_stage_order }} / {{ decisionTarget.total_stages }} 级
          </el-descriptions-item>
          <el-descriptions-item label="SHA-256 校验摘要" :span="2">
            <code class="mono-code break-all">{{ decisionTarget.snapshot_sha256 }}</code>
          </el-descriptions-item>
        </el-descriptions>

        <el-form label-width="90px" size="small" style="margin-top: 14px">
          <el-form-item label="审批意见">
            <el-input
              v-model="decisionComment"
              type="textarea"
              :rows="3"
              maxlength="512"
              show-word-limit
              :placeholder="decisionAction === 'APPROVE' ? '请输入审批通过意见（可选）' : '请输入驳回原因（建议必填）'"
            />
          </el-form-item>
        </el-form>
      </template>

      <template #footer>
        <el-button size="small" @click="decisionDialogVisible = false">取消</el-button>
        <el-button
          size="small"
          :type="decisionAction === 'APPROVE' ? 'success' : 'danger'"
          :loading="submittingDecision"
          :disabled="isReadonly || !decisionTarget || isSelfRequest(decisionTarget)"
          @click="submitDecision"
        >
          {{ decisionAction === 'APPROVE' ? '确认批准' : '确认驳回' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Compliant Delegation / Transfer Dialog -->
    <el-dialog v-model="delegateDialogVisible" title="合规转审 / 委托审批任务" width="540px" destroy-on-close>
      <template v-if="delegateTarget">
        <el-alert
          title="合规护栏：禁止转审回原发起人（SoD 403）、禁止转审给本人、禁止向超出当前级次授权范围或超出转审人权限交集的目标越权转审。"
          type="info"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
        />
        <el-form label-width="115px" size="small">
          <el-form-item label="审批单">{{ delegateTarget.title }} ({{ delegateTarget.business_key }})</el-form-item>
          <el-form-item label="目标受托人 UUID" required>
            <el-input
              v-model="delegateForm.delegate_to_user_id"
              placeholder="输入受托审批人 IAM User UUID"
            />
          </el-form-item>
          <el-form-item label="受托人角色" required>
            <el-input
              v-model="delegateForm.delegate_to_roles_text"
              placeholder="逗号分隔，如 FINANCE_APPROVER,FINANCE_DIRECTOR"
            />
            <div v-if="delegateStageRoles.length > 0" class="sub-dim">
              当前级次允许角色：{{ delegateStageRoles.join('、') }}
            </div>
          </el-form-item>
          <el-form-item label="转审原因" required>
            <el-input
              v-model="delegateForm.reason"
              type="textarea"
              :rows="3"
              maxlength="256"
              placeholder="至少 2 个字符，如：出差期间委托同级财务审批人代审"
            />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button size="small" @click="delegateDialogVisible = false">取消</el-button>
        <el-button
          size="small"
          type="warning"
          :loading="submittingDelegate"
          :disabled="isReadonly"
          @click="submitDelegate"
        >
          确认合规转审
        </el-button>
      </template>
    </el-dialog>

    <!-- Immutable Approval Decisions & Multi-Stage Audit Drawer -->
    <el-drawer v-model="drawerVisible" title="审批多级进度与不可变决策审计流水" size="680px">
      <div v-loading="loadingDetail">
        <template v-if="activeDetail">
          <el-alert
            title="PG16 Append-Only 不可变审计保障：appr_decisions 绑定 BEFORE UPDATE OR DELETE 触发器，任何审批与转审记录永久不可篡改。"
            type="success"
            show-icon
            :closable="false"
            style="margin-bottom: 12px"
          />

          <el-descriptions :column="2" size="small" border>
            <el-descriptions-item label="审批单 ID" :span="2">
              <code class="mono-code">{{ activeDetail.id }}</code>
            </el-descriptions-item>
            <el-descriptions-item label="标题" :span="2">{{ activeDetail.title }}</el-descriptions-item>
            <el-descriptions-item label="金额与币种">
              <strong class="tabular-num">
                {{ activeDetail.amount !== null ? `${activeDetail.amount} ${activeDetail.currency}` : `无金额 (${activeDetail.currency})` }}
              </strong>
            </el-descriptions-item>
            <el-descriptions-item label="匹配分级">{{ activeDetail.matched_tier_code || '默认级次' }}</el-descriptions-item>
            <el-descriptions-item label="发起人">{{ activeDetail.requested_by_email || activeDetail.requested_by }}</el-descriptions-item>
            <el-descriptions-item label="回调状态">{{ activeDetail.callback_status }}</el-descriptions-item>
            <el-descriptions-item label="SHA-256 业务快照" :span="2">
              <code class="mono-code break-all">{{ activeDetail.snapshot_sha256 }}</code>
            </el-descriptions-item>
          </el-descriptions>

          <h4 class="drawer-subtitle">多级串联 / 会签进度（{{ activeDetail.tasks?.length ?? 0 }} 级）</h4>
          <el-table :data="activeDetail.tasks ?? []" size="small" border>
            <el-table-column prop="stage_order" label="级次" width="60" />
            <el-table-column prop="stage_name" label="节点名称" min-width="130" />
            <el-table-column label="审批模式" width="118">
              <template #default="{ row }">
                <el-tag size="small" :type="row.stage_mode === 'COUNTERSIGN' ? 'warning' : 'primary'">
                  {{ row.stage_mode === 'COUNTERSIGN' ? '会签' : '串联' }} ({{ row.approved_count }}/{{ row.required_approvals }})
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="授权角色" min-width="140">
              <template #default="{ row }">{{ (row.approver_roles ?? []).join(', ') }}</template>
            </el-table-column>
            <el-table-column label="状态" width="98">
              <template #default="{ row }">
                <el-tag size="small" :type="approvalStatusType(row.status)">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
          </el-table>

          <h4 class="drawer-subtitle">不可变审批决策流水（{{ activeDetail.decisions?.length ?? 0 }} 条）</h4>
          <el-empty
            v-if="!activeDetail.decisions || activeDetail.decisions.length === 0"
            description="暂无审批或转审决策记录"
            :image-size="48"
          />
          <el-table v-else :data="activeDetail.decisions" size="small" border>
            <el-table-column prop="stage_order" label="级次" width="56" />
            <el-table-column label="动作" width="96">
              <template #default="{ row }">
                <el-tag
                  size="small"
                  :type="row.action === 'APPROVE' ? 'success' : row.action === 'REJECT' ? 'danger' : 'warning'"
                >
                  {{ row.action }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="审批人 / 角色" min-width="145">
              <template #default="{ row }">
                <div><code class="mono-code">{{ shortId(row.reviewed_by) }}</code></div>
                <div class="sub-dim">{{ (row.reviewed_by_roles ?? []).join(', ') }}</div>
              </template>
            </el-table-column>
            <el-table-column prop="comment" label="意见 / 转审说明" min-width="150" show-overflow-tooltip />
            <el-table-column label="时间" width="150">
              <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>

          <h4 class="drawer-subtitle">业务快照载荷（只读）</h4>
          <pre class="json-preview">{{ JSON.stringify(activeDetail.snapshot_payload, null, 2) }}</pre>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  decideApprovalRequestApi,
  delegateApprovalRequestApi,
  getApprovalRequestDetailApi,
  listApprovalRequestsApi,
} from '@/api/workflow'
import { extractErrorMessage } from '@/api/client'
import type { ApprRequestRecord } from '@/types/workflow'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canDecideApprovals: boolean
  canDelegateApprovals: boolean
  currentUserId: string
  currentUserRoles: string[]
}>()

const emit = defineEmits<{
  (e: 'summary-updated', payload: { total: number; pending: number }): void
  (e: 'decision-submitted'): void
}>()

const requests = ref<ApprRequestRecord[]>([])
const loadingList = ref(false)
const statusFilter = ref('PENDING')
const sourceAppFilter = ref('')
const page = ref(1)
const pageSize = ref(10)
let listReqSeq = 0

const pagedRequests = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return requests.value.slice(start, start + pageSize.value)
})

function shortId(id: string): string {
  if (!id) return '-'
  return id.length > 12 ? `${id.slice(0, 8)}…` : id
}

function isSelfRequest(req: ApprRequestRecord): boolean {
  return Boolean(props.currentUserId && req.requested_by && req.requested_by === props.currentUserId)
}

function activeStageSummary(req: ApprRequestRecord): string {
  const activeTask = req.tasks?.find((t) => t.stage_order === req.current_stage_order)
  if (!activeTask) return ''
  const modeLabel = activeTask.stage_mode === 'COUNTERSIGN' ? '会签' : '串联'
  return `${modeLabel} ${activeTask.approved_count}/${activeTask.required_approvals}`
}

function approvalStatusType(st: string): 'success' | 'warning' | 'danger' | 'info' {
  switch (st) {
    case 'APPROVED':
      return 'success'
    case 'PENDING':
      return 'warning'
    case 'REJECTED':
    case 'TIMEOUT':
      return 'danger'
    default:
      return 'info'
  }
}

async function loadRequests(): Promise<void> {
  const seq = ++listReqSeq
  loadingList.value = true
  try {
    const rows = await listApprovalRequestsApi({
      status: statusFilter.value || undefined,
      source_app: sourceAppFilter.value || undefined,
      limit: 100,
    })
    if (seq !== listReqSeq) return
    requests.value = rows
    page.value = 1
    emit('summary-updated', {
      total: rows.length,
      pending: rows.filter((r) => r.status === 'PENDING').length,
    })
  } catch (err) {
    if (seq !== listReqSeq) return
    ElMessage.error(extractErrorMessage(err, '加载审批列表失败'))
  } finally {
    if (seq === listReqSeq) loadingList.value = false
  }
}

function onFilterChange(): void {
  page.value = 1
  void loadRequests()
}

// Decision Dialog (Approve / Reject)
const decisionDialogVisible = ref(false)
const decisionTarget = ref<ApprRequestRecord | null>(null)
const decisionAction = ref<'APPROVE' | 'REJECT'>('APPROVE')
const decisionComment = ref('')
const submittingDecision = ref(false)

function openDecisionDialog(req: ApprRequestRecord, action: 'APPROVE' | 'REJECT'): void {
  if (props.isReadonly || !props.canDecideApprovals || req.status !== 'PENDING') return
  if (isSelfRequest(req)) {
    ElMessage.warning('SoD 双人异人复核拦截：发起人严禁自审本人提交的审批单')
    return
  }
  decisionTarget.value = req
  decisionAction.value = action
  decisionComment.value = ''
  decisionDialogVisible.value = true
}

async function submitDecision(): Promise<void> {
  if (!decisionTarget.value || props.isReadonly || !props.canDecideApprovals) return
  if (isSelfRequest(decisionTarget.value)) {
    ElMessage.warning('SoD 双人异人复核拦截：禁止自审')
    return
  }
  submittingDecision.value = true
  try {
    const updated = await decideApprovalRequestApi(decisionTarget.value.id, {
      action: decisionAction.value,
      snapshot_sha256: decisionTarget.value.snapshot_sha256,
      comment: decisionComment.value.trim(),
    })
    ElMessage.success(
      decisionAction.value === 'APPROVE'
        ? `审批已通过，当前审批单状态：${updated.status}`
        : `审批已驳回，当前审批单状态：${updated.status}`
    )
    decisionDialogVisible.value = false
    await loadRequests()
    emit('decision-submitted')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '提交审批决策失败'))
  } finally {
    submittingDecision.value = false
  }
}

// Compliant Delegation / Transfer Dialog
const delegateDialogVisible = ref(false)
const delegateTarget = ref<ApprRequestRecord | null>(null)
const delegateStageRoles = ref<string[]>([])
const submittingDelegate = ref(false)
const delegateForm = reactive({
  delegate_to_user_id: '',
  delegate_to_roles_text: '',
  reason: '',
})

async function openDelegateDialog(req: ApprRequestRecord): Promise<void> {
  if (props.isReadonly || !props.canDelegateApprovals || req.status !== 'PENDING') return
  delegateTarget.value = req
  delegateForm.delegate_to_user_id = ''
  delegateForm.reason = ''
  delegateStageRoles.value = []

  const fallbackRoles = props.currentUserRoles.length > 0 ? props.currentUserRoles.join(',') : ''
  delegateForm.delegate_to_roles_text = fallbackRoles
  delegateDialogVisible.value = true

  try {
    const detail = await getApprovalRequestDetailApi(req.id)
    if (delegateTarget.value?.id !== req.id) return
    const activeTask = detail.tasks?.find((t) => t.stage_order === detail.current_stage_order)
    if (activeTask && activeTask.approver_roles.length > 0) {
      delegateStageRoles.value = activeTask.approver_roles
      const intersection = activeTask.approver_roles.filter((r) => props.currentUserRoles.includes(r))
      delegateForm.delegate_to_roles_text = (intersection.length > 0 ? intersection : activeTask.approver_roles).join(',')
    }
  } catch {
    // Keep fallback roles if detail lookup fails
  }
}

async function submitDelegate(): Promise<void> {
  if (!delegateTarget.value || props.isReadonly || !props.canDelegateApprovals) return
  const targetUserId = delegateForm.delegate_to_user_id.trim()
  const roles = delegateForm.delegate_to_roles_text
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
  const reason = delegateForm.reason.trim()

  if (!targetUserId) {
    ElMessage.warning('请输入受托审批人 UUID')
    return
  }
  if (targetUserId === delegateTarget.value.requested_by) {
    ElMessage.warning('SoD 合规拦截：禁止将审批任务转审回原发起人')
    return
  }
  if (targetUserId === props.currentUserId) {
    ElMessage.warning('禁止将审批任务转审给本人')
    return
  }
  if (roles.length === 0) {
    ElMessage.warning('请至少填写一个受托人角色')
    return
  }
  if (reason.length < 2) {
    ElMessage.warning('请填写至少 2 个字符的转审原因')
    return
  }

  submittingDelegate.value = true
  try {
    await delegateApprovalRequestApi(delegateTarget.value.id, {
      delegate_to_user_id: targetUserId,
      delegate_to_roles: roles,
      reason,
    })
    ElMessage.success('合规转审/委托已完成，已写入不可变决策流水')
    delegateDialogVisible.value = false
    await loadRequests()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '转审失败'))
  } finally {
    submittingDelegate.value = false
  }
}

// Immutable Decision Drawer (with race-condition guard)
const drawerVisible = ref(false)
const loadingDetail = ref(false)
const activeDetail = ref<ApprRequestRecord | null>(null)
let detailReqSeq = 0

async function openDecisionDrawer(req: ApprRequestRecord): Promise<void> {
  const seq = ++detailReqSeq
  drawerVisible.value = true
  loadingDetail.value = true
  activeDetail.value = null
  try {
    const detail = await getApprovalRequestDetailApi(req.id)
    if (seq !== detailReqSeq) return
    activeDetail.value = detail
  } catch (err) {
    if (seq !== detailReqSeq) return
    ElMessage.error(extractErrorMessage(err, '加载审批决策流水失败'))
  } finally {
    if (seq === detailReqSeq) loadingDetail.value = false
  }
}

defineExpose({ loadRequests })

onMounted(() => {
  void loadRequests()
})
</script>

<style scoped>
.appr-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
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

.appr-table-scroll {
  width: 100%;
  overflow-x: auto;
}

.title-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.req-title {
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.req-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.amount-cell,
.requester-cell,
.stage-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.amount-val {
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.sod-badge {
  width: fit-content;
}

.mono-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
}

.sha-chip {
  padding: 2px 6px;
  border-radius: 4px;
  background: rgba(15, 28, 56, 0.72);
}

.break-all {
  word-break: break-all;
}

.sub-dim {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.appr-action-btns {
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

.drawer-subtitle {
  margin: 16px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.json-preview {
  margin: 0;
  padding: 8px;
  border-radius: 6px;
  background: rgba(6, 12, 26, 0.7);
  font-size: 11px;
  overflow-x: auto;
  max-height: 220px;
}
</style>
