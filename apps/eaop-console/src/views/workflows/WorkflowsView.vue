<template>
  <div class="wf-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          工作流与多级审批中心
          <StatusPulse v-if="wfOnline" tone="live" label="工作流与审批引擎在线" />
          <ContractBadge v-else kind="NOT_CONNECTED" text="工作流引擎暂未连接" />
        </h1>
        <p class="eaop-page-subtitle">
          对接 <code>platform/workflow/</code> 与 <code>platform/approval/</code>（<code>/wf-api</code> · 端口 8094）·
          版本化 FSM/DAG 流程引擎、8 态生命周期监控、PG16 Checkpoint 检查点与多级 SoD 审批中心。
        </p>
      </div>

      <div class="header-actions">
        <el-button size="small" plain :loading="checkingHealth" @click="bootstrapWorkflowCenter">
          刷新状态
        </el-button>
        <el-button size="small" type="primary" plain @click="openIamApprovals">
          前往 IAM Admin 处理人员变更审批 (:8091)
        </el-button>
        <span class="scope-pill">租户：{{ auth.profile?.tenant_code }}</span>
      </div>
    </div>

    <el-alert
      v-if="isReadonly"
      class="hq-supervisory-banner"
      title="当前处于集团总部只读监管视角（GROUP_HQ_SUPERVISORY_VIEW）：可跨子公司只读查看流程定义、实例检查点与审批决策流水，所有写操作（新建定义、发起/恢复/取消实例、审批批准/驳回、合规转审）已强制禁用并由后端强拦截。"
      type="warning"
      show-icon
      :closable="false"
    />

    <el-alert
      v-if="!wfOnline && !checkingHealth"
      title="集团工作流与多级审批中心后端暂未连接（/wf-api/health/ready 不可达）。当前不展示任何虚构流程实例或审批单；启动 eaop-workflow-approval-api (:8094) 后点击「刷新状态」即可接入。"
      type="info"
      show-icon
      :closable="false"
    />

    <div class="wf-kpi-grid">
      <KpiMetricCard
        label="版本化流程定义"
        :value="wfOnline ? wfSummary.definitionsTotal : null"
        unit="个"
        subtitle="支持 FSM / DAG 静态环路检测"
        icon="Connection"
        accent="primary"
        :source-kind="wfOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="wfOnline ? 'WF 实测' : '未连接'"
      />
      <KpiMetricCard
        label="活跃流程实例"
        :value="wfOnline ? wfSummary.activeInstances : null"
        unit="条"
        :subtitle="wfOnline ? `总实例 ${wfSummary.instancesTotal} 条 · 待审批挂起 ${wfSummary.waitingApprovals} 条` : '8 态受控状态机 + Checkpoint'"
        icon="RefreshRight"
        accent="cyan"
        :source-kind="wfOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="wfOnline ? 'WF 实测' : '未连接'"
      />
      <KpiMetricCard
        label="集团待办审批单"
        :value="wfOnline ? apprSummary.pending : null"
        unit="单"
        subtitle="Decimal(18,6) 金额分级 · SoD 禁自审"
        icon="Stamp"
        accent="warning"
        :source-kind="wfOnline ? 'LIVE_SYSTEM' : 'NOT_CONNECTED'"
        :source-label="wfOnline ? 'Approval 实测' : '未连接'"
      />
      <KpiMetricCard
        label="IAM 人员变更待审批"
        :value="iamPendingCount"
        unit="单"
        subtitle="真实联动 IAM（处理统一跳转 apps/iam-admin）"
        icon="UserFilled"
        accent="ai"
        :source-kind="iamPendingCount !== null ? 'LIVE_IAM' : 'NOT_CONNECTED'"
        :source-label="iamPendingCount !== null ? 'IAM 实测' : '无权限'"
      />
    </div>

    <GlassCard>
      <el-tabs v-model="activeTab">
        <el-tab-pane label="流程定义与实例监控" name="workflows">
          <WorkflowDefinitionsInstancesPanel
            v-if="wfOnline"
            ref="wfPanelRef"
            :is-readonly="isReadonly"
            :can-manage-definitions="canManageDefinitions"
            :can-execute-instances="canExecuteInstances"
            :can-recover-instances="canRecoverInstances"
            @summary-updated="onWfSummaryUpdated"
            @instance-mutated="onInstanceMutated"
          />
          <el-empty
            v-else
            description="工作流引擎暂未在线，当前无实时流程定义与实例数据（严禁伪造假数据）"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="集团多级审批中心" name="approvals">
          <ApprovalCenterPanel
            v-if="wfOnline"
            ref="apprPanelRef"
            :is-readonly="isReadonly"
            :can-decide-approvals="canDecideApprovals"
            :can-delegate-approvals="canDelegateApprovals"
            :current-user-id="auth.profile?.user_id || ''"
            :current-user-roles="auth.profile?.roles ?? []"
            @summary-updated="onApprSummaryUpdated"
            @decision-submitted="onDecisionSubmitted"
          />
          <el-empty
            v-else
            description="多级审批中心暂未在线，无法加载待办审批单与不可变决策流水"
            :image-size="64"
          />
        </el-tab-pane>

        <el-tab-pane label="IAM 人员审批实时待办（只读联动）" name="iam-pending" lazy>
          <el-alert
            title="依据 M2 架构红线：门户仅提供只读待办概览与直达入口，所有升职/降职/空降/跨子公司审批操作统一在专属治理台 apps/iam-admin 执行。"
            type="info"
            show-icon
            :closable="false"
            style="margin-bottom: 12px"
          />
          <el-table :data="iamPendingList" v-loading="loadingIam" size="small" border>
            <el-table-column prop="target_user_name" label="目标员工" width="140" />
            <el-table-column label="变更类型" min-width="170">
              <template #default="{ row }">{{ CHANGE_TYPE_META[row.change_type] || row.change_type }}</template>
            </el-table-column>
            <el-table-column label="租户流转" min-width="190">
              <template #default="{ row }">{{ row.source_tenant_code }} → {{ row.target_tenant_code }}</template>
            </el-table-column>
            <el-table-column prop="requester_name" label="申请人" width="140" />
            <el-table-column label="提交时间" width="165">
              <template #default="{ row }">
                <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="接口契约（/wf-api）" name="contracts" lazy>
          <ApiContractTable
            title="集团通用工作流与多级审批中心接口契约（/wf-api · :8094）"
            description="全部接口由 eaop-workflow-approval-api 基于 RS256 JWKS 与 PG16 8 表 FORCE RLS 强制租户隔离，wf_state_events 与 appr_decisions 启用 Append-Only 触发器，审批决策强制 SoD 异人复核与 SHA-256 快照防篡改校验。"
            :contracts="contracts"
          />
        </el-tab-pane>
      </el-tabs>
    </GlassCard>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import ApiContractTable from '@/components/ApiContractTable.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import GlassCard from '@/components/GlassCard.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import ApprovalCenterPanel from './components/ApprovalCenterPanel.vue'
import WorkflowDefinitionsInstancesPanel from './components/WorkflowDefinitionsInstancesPanel.vue'
import { EXTERNAL_PORTALS, WORKFLOW_APPROVAL_CONTRACTS } from '@/api/contracts'
import { listPersonnelChangesApi } from '@/api/iam'
import { checkWfHealthApi } from '@/api/workflow'
import { useAuthStore } from '@/stores/auth'
import type { PersonnelChangeSummary } from '@/types/iam'
import { CHANGE_TYPE_META, formatDateTime } from '@/utils/format'

const auth = useAuthStore()
const contracts = WORKFLOW_APPROVAL_CONTRACTS

const activeTab = ref<'workflows' | 'approvals' | 'iam-pending' | 'contracts'>('workflows')
const checkingHealth = ref(false)
const wfOnline = ref(false)

const wfPanelRef = ref<InstanceType<typeof WorkflowDefinitionsInstancesPanel> | null>(null)
const apprPanelRef = ref<InstanceType<typeof ApprovalCenterPanel> | null>(null)

const wfSummary = reactive({
  definitionsTotal: 0,
  instancesTotal: 0,
  activeInstances: 0,
  waitingApprovals: 0,
})

const apprSummary = reactive({
  total: 0,
  pending: 0,
})

const loadingIam = ref(false)
const iamPendingCount = ref<number | null>(null)
const iamPendingList = ref<PersonnelChangeSummary[]>([])

const ADMIN_ROLES = ['PLATFORM_SUPER_ADMIN', 'GROUP_ADMIN', 'TENANT_ADMIN']
const APPROVER_ROLES = ['FINANCE_APPROVER', 'FINANCE_DIRECTOR', 'APPROVER', 'IAM_APPROVER', 'RISK_APPROVER']
const OPERATOR_ROLES = [
  'FINANCE_OPERATOR',
  'BUSINESS_OPERATOR',
  'AGENT_OPERATOR',
  'TENANT_OPERATOR',
  'WORKFLOW_OPERATOR',
]

const isReadonly = computed(
  () => auth.isSupervisory || (auth.profile?.roles ?? []).includes('GROUP_HQ_SUPERVISORY_VIEW')
)

const userRoles = computed(() => auth.profile?.roles ?? [])

const canManageDefinitions = computed(() => {
  if (isReadonly.value) return false
  return auth.hasPermission('wf:definition:manage') || userRoles.value.some((r) => ADMIN_ROLES.includes(r))
})

const canExecuteInstances = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('wf:instance:execute') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || OPERATOR_ROLES.includes(r))
  )
})

const canRecoverInstances = computed(() => {
  if (isReadonly.value) return false
  return auth.hasPermission('wf:instance:recover') || userRoles.value.some((r) => ADMIN_ROLES.includes(r))
})

const canDecideApprovals = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('appr:request:decide') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || APPROVER_ROLES.includes(r))
  )
})

const canDelegateApprovals = computed(() => {
  if (isReadonly.value) return false
  return (
    auth.hasPermission('appr:request:delegate') ||
    userRoles.value.some((r) => ADMIN_ROLES.includes(r) || APPROVER_ROLES.includes(r))
  )
})

function onWfSummaryUpdated(payload: {
  definitionsTotal: number
  instancesTotal: number
  activeInstances: number
  waitingApprovals: number
}): void {
  wfSummary.definitionsTotal = payload.definitionsTotal
  wfSummary.instancesTotal = payload.instancesTotal
  wfSummary.activeInstances = payload.activeInstances
  wfSummary.waitingApprovals = payload.waitingApprovals
}

function onApprSummaryUpdated(payload: { total: number; pending: number }): void {
  apprSummary.total = payload.total
  apprSummary.pending = payload.pending
}

function onInstanceMutated(): void {
  void apprPanelRef.value?.loadRequests()
}

function onDecisionSubmitted(): void {
  void wfPanelRef.value?.loadInstances()
}

function openIamApprovals(): void {
  window.open(`${EXTERNAL_PORTALS.iamAdminUrl}/personnel-changes`, '_blank', 'noopener,noreferrer')
}

async function loadIamPending(): Promise<void> {
  if (!auth.hasPermission('iam:personnel_change:read')) return
  loadingIam.value = true
  try {
    const items = await listPersonnelChangesApi('PENDING')
    iamPendingList.value = items
    iamPendingCount.value = items.length
  } catch {
    iamPendingCount.value = null
  } finally {
    loadingIam.value = false
  }
}

async function bootstrapWorkflowCenter(): Promise<void> {
  checkingHealth.value = true
  try {
    const h = await checkWfHealthApi()
    wfOnline.value = h.status === 'ready' || h.status === 'degraded' || h.status === 'ok'
  } catch {
    wfOnline.value = false
    wfSummary.definitionsTotal = 0
    wfSummary.instancesTotal = 0
    wfSummary.activeInstances = 0
    wfSummary.waitingApprovals = 0
    apprSummary.total = 0
    apprSummary.pending = 0
  } finally {
    checkingHealth.value = false
  }

  if (wfOnline.value) {
    await Promise.all([
      wfPanelRef.value?.refreshAll(),
      apprPanelRef.value?.loadRequests(),
    ])
  }
}

onMounted(() => {
  void bootstrapWorkflowCenter()
  void loadIamPending()
})
</script>

<style scoped>
.wf-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.scope-pill {
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 6px;
  background: rgba(15, 28, 56, 0.72);
  border: 1px solid var(--eaop-border-subtle);
  color: var(--eaop-text-secondary);
}

.wf-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 14px;
}
</style>
