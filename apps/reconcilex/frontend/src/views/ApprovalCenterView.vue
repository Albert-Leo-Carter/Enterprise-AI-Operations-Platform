<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import AppLayout from '@/components/AppLayout.vue'
import ApprovalTimeline from '@/components/ApprovalTimeline.vue'
import MoneyText from '@/components/MoneyText.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  decideApprovalApi,
  decideBatchApprovalApi,
  listPendingApprovalsApi,
  listPendingBatchApprovalsApi,
} from '@/api/exceptions'
import { useAuthStore } from '@/stores/auth'
import type { BatchResolution, ExceptionResolution } from '@/types/api'
import {
  extractApiError,
  formatDateTime,
  formatShortId,
  getActionTypeMeta,
  getExceptionTypeMeta,
  getRiskLevelMeta,
  sumMoneyStrings,
} from '@/utils/formatters'

const auth = useAuthStore()
const canApprove = computed(
  () => auth.hasPermission('approval:approve_l1') || auth.hasPermission('approval:approve_l2')
)

const activeTab = ref<'single' | 'batch'>('single')
const singleItems = ref<ExceptionResolution[]>([])
const batchItems = ref<BatchResolution[]>([])
const comments = reactive<Record<string, string>>({})
const loading = ref(false)
const actingId = ref<string | null>(null)
const errorMsg = ref('')
const successMsg = ref('')

const highRiskCount = computed(
  () =>
    singleItems.value.filter((i) => i.risk_level === 'HIGH').length +
    batchItems.value.filter((i) => i.risk_level === 'HIGH').length
)

const totalPendingAmount = computed(() =>
  sumMoneyStrings([
    ...singleItems.value.map((i) => i.adjustment_amount),
    ...batchItems.value.map((i) => i.total_abs_diff_amount),
  ])
)

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const [s, b] = await Promise.all([listPendingApprovalsApi(), listPendingBatchApprovalsApi()])
    singleItems.value = s
    batchItems.value = b
  } catch (err) {
    errorMsg.value = extractApiError(err, '加载待审批单据失败')
  } finally {
    loading.value = false
  }
}

async function decideSingle(id: string, decision: 'APPROVED' | 'REJECTED') {
  actingId.value = id
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await decideApprovalApi(id, {
      decision,
      comment: comments[id]?.trim() || (decision === 'APPROVED' ? '核查无误，同意执行' : '证据不足，退回补充'),
    })
    successMsg.value = decision === 'APPROVED' ? '已批准该单笔处置单' : '已驳回该单笔处置单'
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '审批操作失败（请检查职责分离与审批权限）')
  } finally {
    actingId.value = null
  }
}

async function decideBatch(id: string, decision: 'APPROVED' | 'REJECTED') {
  actingId.value = id
  errorMsg.value = ''
  successMsg.value = ''
  try {
    await decideBatchApprovalApi(id, {
      decision,
      comment: comments[id]?.trim() || (decision === 'APPROVED' ? '批量金额与证据核实无误，同意通过' : '退回重审'),
    })
    successMsg.value = decision === 'APPROVED' ? '已批准该批量处置单' : '已驳回该批量处置单'
    await load()
  } catch (err) {
    errorMsg.value = extractApiError(err, '批量审批操作失败')
  } finally {
    actingId.value = null
  }
}

onMounted(load)
</script>

<template>
  <AppLayout>
    <div class="page-header">
      <div>
        <h1 class="page-title">分级审批中心</h1>
        <p class="page-desc">
          严格执行职责分离（SoD）与金额快照防篡改机制，高风险与大额批量调账强制经过 L1 + L2 双人异人复核。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn btn-outline" :disabled="loading" @click="load">刷新待办</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-if="successMsg" class="alert-success">{{ successMsg }}</div>

    <div class="kpi-grid-3">
      <div class="kpi-card">
        <div class="kpi-label"><span>{{ canApprove ? '待我审批单据总数' : '租户待审批单据总数' }}</span></div>
        <div class="kpi-value" :style="{ color: singleItems.length + batchItems.length > 0 ? '#b45309' : '#0f172a' }">
          {{ singleItems.length + batchItems.length }} 单
        </div>
        <div class="kpi-foot">
          <span>单笔 {{ singleItems.length }} 单 · 批量 {{ batchItems.length }} 单</span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label"><span>高危双人复核单据</span><span class="badge badge-red">L1 + L2</span></div>
        <div class="kpi-value" :style="{ color: highRiskCount > 0 ? '#dc2626' : '#059669' }">
          {{ highRiskCount }} 单
        </div>
        <div class="kpi-foot"><span>超过高危阈值强制双人异人审批</span></div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label"><span>累计待批涉及金额</span></div>
        <div class="kpi-value"><MoneyText :amount="totalPendingAmount" /></div>
        <div class="kpi-foot"><span>SHA-256 审批快照全程锁定防篡改</span></div>
      </div>
    </div>

    <div v-if="!canApprove" class="alert-warning">
      <span>
        <strong>只读监管模式（职责分离 SoD）：</strong>
        当前角色（租户管理员 / 合规审计员）仅可监管查看待审批单据进度，禁止执行资金批准或驳回操作；实际审批须由 L1 / L2 财务审批员完成。
      </span>
    </div>
    <div v-else class="alert-info">
      <span>
        <strong>内控合规提示：</strong>
        提单人不可自审；进入 L2 终审的处置单不可由 L1 初审人重复审批；所有审批意见与快照哈希写入只追加审计表。
      </span>
    </div>

    <div style="margin-bottom: 14px">
      <div class="tab-bar">
        <button
          type="button"
          class="tab-btn"
          :class="{ active: activeTab === 'single' }"
          @click="activeTab = 'single'"
        >
          单笔处置审批 ({{ singleItems.length }})
        </button>
        <button
          type="button"
          class="tab-btn"
          :class="{ active: activeTab === 'batch' }"
          @click="activeTab = 'batch'"
        >
          批量处置审批 ({{ batchItems.length }})
        </button>
      </div>
    </div>

    <!-- Single Approvals -->
    <div v-if="activeTab === 'single'" class="stack-md">
      <div v-if="singleItems.length === 0" class="card">
        <div class="empty-state">
          <div class="empty-state-title">当前无待审批的单笔处置单</div>
          <div class="empty-state-desc">所有待办均已处理完毕，可切换查看批量处置审批。</div>
        </div>
      </div>

      <article v-for="item in singleItems" :key="item.id" class="card approval-card">
        <div class="app-head">
          <div class="app-tags">
            <StatusBadge :meta="getActionTypeMeta(item.action_type)" />
            <StatusBadge :meta="getRiskLevelMeta(item.risk_level)" />
            <span class="badge badge-gray">单号 {{ formatShortId(item.id) }}</span>
          </div>
          <div class="app-amount">
            <span class="muted">调整金额：</span>
            <MoneyText :amount="item.adjustment_amount" style="font-size: 16px" />
          </div>
        </div>

        <div class="app-reason">{{ item.reason }}</div>

        <div class="app-meta">
          <span>提单人: <code>{{ formatShortId(item.proposer_id) }}</code></span>
          <span>关联异常: <code>{{ formatShortId(item.exception_id) }}</code></span>
          <span>凭证附件: {{ item.attachments.length > 0 ? item.attachments.join(', ') : '无' }}</span>
          <span>提交时间: {{ formatDateTime(item.created_at) }}</span>
        </div>

        <div class="app-timeline-wrap">
          <ApprovalTimeline
            :required-levels="item.required_approval_levels"
            :current-level="item.current_approval_level"
            :status="item.status"
            :approvals="item.approvals"
          />
        </div>

        <div v-if="canApprove" class="app-action-bar">
          <input
            v-model="comments[item.id]"
            class="input input-sm"
            placeholder="填写审批意见（选填，将永久写入不可篡改审批记录）"
          />
          <button
            class="btn btn-success btn-sm"
            :disabled="actingId === item.id"
            @click="decideSingle(item.id, 'APPROVED')"
          >
            批准通过
          </button>
          <button
            class="btn btn-danger-outline btn-sm"
            :disabled="actingId === item.id"
            @click="decideSingle(item.id, 'REJECTED')"
          >
            驳回退回
          </button>
        </div>
      </article>
    </div>

    <!-- Batch Approvals -->
    <div v-else class="stack-md">
      <div v-if="batchItems.length === 0" class="card">
        <div class="empty-state">
          <div class="empty-state-title">当前无待审批的批量处置单</div>
          <div class="empty-state-desc">同类聚类批量处置单提交后将在此展示累计风险与明细汇总。</div>
        </div>
      </div>

      <article v-for="b in batchItems" :key="b.id" class="card approval-card">
        <div class="app-head">
          <div class="app-tags">
            <StatusBadge :meta="getActionTypeMeta(b.action_type)" />
            <StatusBadge :meta="getExceptionTypeMeta(b.exception_type)" />
            <StatusBadge :meta="getRiskLevelMeta(b.risk_level)" />
            <span class="badge badge-blue">批量 {{ b.item_count }} 笔</span>
          </div>
          <div class="app-amount">
            <span class="muted">累计绝对差额：</span>
            <MoneyText :amount="b.total_abs_diff_amount" style="font-size: 16px" />
          </div>
        </div>

        <div class="app-reason">{{ b.reason }}</div>

        <div class="app-meta">
          <span>批量单号: <code>{{ formatShortId(b.id) }}</code></span>
          <span>提单人: <code>{{ formatShortId(b.proposer_id) }}</code></span>
          <span>实际总调账额: <MoneyText :amount="b.total_adjustment_amount" /></span>
          <span>凭证: {{ b.attachments.length > 0 ? b.attachments.join(', ') : '无' }}</span>
          <span>提交时间: {{ formatDateTime(b.created_at) }}</span>
        </div>

        <div class="app-timeline-wrap">
          <ApprovalTimeline
            :required-levels="b.required_approval_levels"
            :current-level="b.current_approval_level"
            :status="b.status"
            :approvals="b.approvals"
          />
        </div>

        <div v-if="canApprove" class="app-action-bar">
          <input
            v-model="comments[b.id]"
            class="input input-sm"
            placeholder="填写批量审批意见（选填）"
          />
          <button
            class="btn btn-success btn-sm"
            :disabled="actingId === b.id"
            @click="decideBatch(b.id, 'APPROVED')"
          >
            批准批量通过
          </button>
          <button
            class="btn btn-danger-outline btn-sm"
            :disabled="actingId === b.id"
            @click="decideBatch(b.id, 'REJECTED')"
          >
            驳回退回
          </button>
        </div>
      </article>
    </div>
  </AppLayout>
</template>

<style scoped>
.approval-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.app-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.app-tags {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.app-amount {
  display: flex;
  align-items: baseline;
  gap: 4px;
  font-size: 13px;
}

.app-reason {
  font-size: 13.5px;
  color: var(--text-main);
  padding: 10px 12px;
  background: #f8fafc;
  border-radius: 7px;
  border: 1px solid var(--border-color);
}

.app-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--text-muted);
}

.app-timeline-wrap {
  padding-top: 8px;
  border-top: 1px dashed var(--border-color);
}

.app-action-bar {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
