<template>
  <div class="indx-page">
    <div class="indx-page-header">
      <div>
        <h1 class="indx-page-title">预测性维护工单与集团审批</h1>
        <p class="indx-page-subtitle">
          多币种 Decimal 备件维修成本分币种汇总（严禁跨币种相加）；高风险停线工单强制 SHA-256 审批确认与 SoD 异人复核；无完工验收回执严禁结案。
        </p>
      </div>
      <el-button
        type="primary"
        :disabled="!auth.canWrite('indx:workorder:manage')"
        data-testid="open-create-wo-btn"
        @click="openCreateDialog"
      >
        新建维护工单
      </el-button>
    </div>

    <!-- KPI Grid including Multi-Currency Breakdown -->
    <div class="indx-kpi-grid">
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">维护工单总数</div>
        <div class="indx-kpi-value" data-testid="kpi-wo-count">{{ workOrders.length }}</div>
        <div class="indx-kpi-sub">
          <span>草稿 {{ countByStatus('DRAFT') }}</span>
          <span>已结案 {{ countByStatus('CLOSED') }}</span>
        </div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">待集团审批 (PENDING_APPROVAL)</div>
        <div class="indx-kpi-value">{{ countByStatus('PENDING_APPROVAL') }}</div>
        <div class="indx-kpi-sub"><span>停线或 CRITICAL 优先级</span></div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">执行中 (APPROVED / IN_PROGRESS)</div>
        <div class="indx-kpi-value">{{ countByStatus('APPROVED') + countByStatus('IN_PROGRESS') }}</div>
        <div class="indx-kpi-sub"><span>结案前须核验完工回执</span></div>
      </div>
      <div class="indx-kpi-card" data-testid="kpi-multicurrency-totals">
        <div class="indx-kpi-label">备件成本汇总（严格分币种）</div>
        <div v-if="Object.keys(aggregatedCurrencyTotals).length === 0" class="indx-kpi-value">—</div>
        <div v-else class="indx-ccy-pills" style="margin-top: 4px">
          <el-tag
            v-for="(amt, ccy) in aggregatedCurrencyTotals"
            :key="ccy"
            type="info"
            effect="plain"
            class="indx-mono"
          >
            {{ formatCurrencyAmount(ccy, amt) }}
          </el-tag>
        </div>
        <div class="indx-kpi-sub"><span>严禁跨币种直接相加</span></div>
      </div>
    </div>

    <el-alert v-if="loadError" type="error" :title="loadError" show-icon closable @close="loadError = ''" />

    <!-- Work Orders Table -->
    <section class="indx-card">
      <div class="indx-toolbar">
        <el-select v-model="filterStatus" placeholder="按状态筛选" clearable style="width: 190px" @change="loadWorkOrders">
          <el-option label="DRAFT" value="DRAFT" />
          <el-option label="PENDING_APPROVAL" value="PENDING_APPROVAL" />
          <el-option label="APPROVED" value="APPROVED" />
          <el-option label="IN_PROGRESS" value="IN_PROGRESS" />
          <el-option label="CLOSED" value="CLOSED" />
          <el-option label="REJECTED" value="REJECTED" />
        </el-select>

        <el-select v-model="filterEquipmentId" placeholder="按设备筛选" clearable style="width: 220px" @change="loadWorkOrders">
          <el-option
            v-for="eq in equipmentList"
            :key="eq.id"
            :label="`${eq.equipment_code} · ${eq.equipment_name}`"
            :value="eq.id"
          />
        </el-select>

        <el-button :loading="loading" @click="loadWorkOrders">刷新工单</el-button>
      </div>

      <div class="indx-table-scroll">
        <el-table
          :data="workOrders"
          v-loading="loading"
          stripe
          border
          empty-text="暂无维护工单记录"
          data-testid="work-orders-table"
        >
          <el-table-column prop="work_order_number" label="工单编号" min-width="140">
            <template #default="{ row }"><span class="indx-mono">{{ row.work_order_number }}</span></template>
          </el-table-column>
          <el-table-column prop="equipment_code" label="设备编码" width="125">
            <template #default="{ row }"><span class="indx-mono">{{ row.equipment_code }}</span></template>
          </el-table-column>
          <el-table-column prop="title" label="工单标题" min-width="190" show-overflow-tooltip />
          <el-table-column label="优先级 / 停线" width="150">
            <template #default="{ row }">
              <el-tag :type="priorityTagType(row.priority)" size="small">{{ row.priority }}</el-tag>
              <el-tag v-if="row.requires_line_stoppage" type="danger" size="small" effect="plain" style="margin-left: 4px">
                停线
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="150">
            <template #default="{ row }">
              <el-tag :type="woStatusTagType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="分币种备件成本" min-width="190">
            <template #default="{ row }">
              <div v-if="Object.keys(row.cost_totals_by_currency || {}).length > 0" class="indx-ccy-pills">
                <el-tag
                  v-for="(amt, ccy) in row.cost_totals_by_currency"
                  :key="String(ccy)"
                  size="small"
                  type="info"
                  effect="plain"
                  class="indx-mono"
                >
                  {{ formatCurrencyAmount(String(ccy), amt) }}
                </el-tag>
              </div>
              <span v-else class="indx-mono" style="color: var(--indx-muted)">
                预估 {{ formatCurrencyAmount(row.estimated_currency, row.estimated_cost) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="完工回执" width="105">
            <template #default="{ row }">
              <el-tag :type="row.completion_receipt_verified ? 'success' : 'info'" size="small">
                {{ row.completion_receipt_verified ? '已核验' : '未挂载' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button
                link
                type="primary"
                size="small"
                :data-testid="`open-wo-detail-${row.work_order_number}`"
                @click="openDetailDrawer(row.id)"
              >
                详情与处置
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Create Work Order Dialog -->
    <el-dialog v-model="createDialogVisible" title="新建预测性维护工单" width="600px" destroy-on-close>
      <el-form :model="createForm" label-position="top">
        <el-form-item label="目标设备" required>
          <el-select v-model="createForm.equipment_id" placeholder="选择在役设备" style="width: 100%" data-testid="wo-eq-select">
            <el-option
              v-for="eq in equipmentList"
              :key="eq.id"
              :label="`${eq.equipment_code} · ${eq.equipment_name} (${eq.status})`"
              :value="eq.id"
            />
          </el-select>
        </el-form-item>
        <el-alert
          v-if="selectedCreateEquipment?.status === 'DECOMMISSIONED'"
          type="error"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
          title="所选设备已报废（DECOMMISSIONED），后端将返回 409 INDX_EQUIPMENT_DECOMMISSIONED 阻断建单。"
        />
        <el-form-item label="工单标题" required>
          <el-input v-model="createForm.title" placeholder="如 主轴轴承预防性更换与动平衡校正" data-testid="input-wo-title" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="维护类型">
              <el-select v-model="createForm.maintenance_type" style="width: 100%">
                <el-option label="PREDICTIVE" value="PREDICTIVE" />
                <el-option label="PREVENTIVE" value="PREVENTIVE" />
                <el-option label="CORRECTIVE" value="CORRECTIVE" />
                <el-option label="EMERGENCY" value="EMERGENCY" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="优先级">
              <el-select v-model="createForm.priority" style="width: 100%" data-testid="wo-priority-select">
                <el-option label="LOW" value="LOW" />
                <el-option label="MEDIUM" value="MEDIUM" />
                <el-option label="HIGH" value="HIGH" />
                <el-option label="CRITICAL" value="CRITICAL" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="是否需要停线">
              <el-switch v-model="createForm.requires_line_stoppage" active-text="停线审批" data-testid="wo-stoppage-switch" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-alert
          v-if="createForm.requires_line_stoppage || createForm.priority === 'CRITICAL'"
          type="warning"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
          title="高风险停线 / CRITICAL 工单提交后将生成 SHA-256 业务快照并进入集团审批（PENDING_APPROVAL），需异人复核（SoD）。"
        />
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="预估维修费用 (Decimal)">
              <el-input v-model="createForm.estimated_cost" placeholder="0.00" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="预估币种">
              <el-select v-model="createForm.estimated_currency" style="width: 100%">
                <el-option label="CNY" value="CNY" />
                <el-option label="USD" value="USD" />
                <el-option label="EUR" value="EUR" />
                <el-option label="JPY" value="JPY" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="维护说明">
          <el-input v-model="createForm.description" type="textarea" :rows="2" placeholder="故障现象、停线窗口与备件计划" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingCreate" data-testid="submit-create-wo-btn" @click="handleCreateWorkOrder">
          创建草稿工单
        </el-button>
      </template>
    </el-dialog>

    <!-- Work Order Detail & Lifecycle Drawer (Race-Condition Guarded) -->
    <el-drawer
      v-model="detailDrawer.visible.value"
      :title="detailDrawer.data.value ? `工单详情 · ${detailDrawer.data.value.work_order_number}` : '维护工单详情'"
      size="min(720px, 95vw)"
      @closed="detailDrawer.close()"
    >
      <div v-loading="detailDrawer.loading.value" style="min-height: 220px">
        <el-alert v-if="detailDrawer.errorMessage.value" type="error" :title="detailDrawer.errorMessage.value" show-icon />
        <template v-else-if="detailDrawer.data.value">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
            <el-descriptions-item label="工单编号">
              <span class="indx-mono">{{ detailDrawer.data.value.work_order_number }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="当前状态">
              <el-tag :type="woStatusTagType(detailDrawer.data.value.status)" size="small">
                {{ detailDrawer.data.value.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="目标设备">
              <span class="indx-mono">{{ detailDrawer.data.value.equipment_code }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="优先级 / 停线">
              {{ detailDrawer.data.value.priority }} · {{ detailDrawer.data.value.requires_line_stoppage ? '需停线' : '不停线' }}
            </el-descriptions-item>
            <el-descriptions-item label="标题" :span="2">{{ detailDrawer.data.value.title }}</el-descriptions-item>
            <el-descriptions-item label="分币种备件总额" :span="2">
              <div v-if="Object.keys(detailDrawer.data.value.cost_totals_by_currency).length > 0" class="indx-ccy-pills">
                <el-tag
                  v-for="(amt, ccy) in detailDrawer.data.value.cost_totals_by_currency"
                  :key="ccy"
                  type="primary"
                  effect="plain"
                  class="indx-mono"
                >
                  {{ formatCurrencyAmount(ccy, amt) }}
                </el-tag>
              </div>
              <span v-else style="color: var(--indx-muted)">暂无备件明细</span>
            </el-descriptions-item>
          </el-descriptions>

          <!-- Multi-Currency Spare Parts Section -->
          <div class="indx-card" style="margin-bottom: 16px">
            <h3 class="indx-section-title">多币种备件与维修成本明细（Decimal 精度）</h3>
            <el-table
              :data="detailDrawer.data.value.spare_parts"
              stripe
              border
              size="small"
              empty-text="尚未登记备件与维修成本"
              style="margin-bottom: 12px"
            >
              <el-table-column prop="part_code" label="备件编码" width="110">
                <template #default="{ row }"><span class="indx-mono">{{ row.part_code }}</span></template>
              </el-table-column>
              <el-table-column prop="part_name" label="名称" min-width="130" />
              <el-table-column prop="cost_category" label="类别" width="105" />
              <el-table-column label="数量 × 单价" min-width="130">
                <template #default="{ row }">
                  <span class="indx-mono">{{ formatDecimal(row.quantity, 4, 2) }} × {{ formatDecimal(row.unit_cost, 4, 2) }}</span>
                </template>
              </el-table-column>
              <el-table-column label="小计" min-width="125">
                <template #default="{ row }">
                  <span class="indx-mono">{{ formatCurrencyAmount(row.currency, row.line_total) }}</span>
                </template>
              </el-table-column>
            </el-table>

            <div
              v-if="auth.canWrite('indx:workorder:manage') && !['CLOSED', 'REJECTED', 'CANCELLED'].includes(detailDrawer.data.value.status)"
            >
              <el-form :inline="true" size="small" @submit.prevent="handleAddSparePart">
                <el-form-item>
                  <el-input v-model="partForm.part_code" placeholder="备件码" style="width: 95px" data-testid="part-code-input" />
                </el-form-item>
                <el-form-item>
                  <el-input v-model="partForm.part_name" placeholder="备件名称" style="width: 125px" data-testid="part-name-input" />
                </el-form-item>
                <el-form-item>
                  <el-input v-model="partForm.quantity" placeholder="数量" style="width: 72px" data-testid="part-qty-input" />
                </el-form-item>
                <el-form-item>
                  <el-input v-model="partForm.unit_cost" placeholder="单价" style="width: 85px" data-testid="part-cost-input" />
                </el-form-item>
                <el-form-item>
                  <el-select v-model="partForm.currency" style="width: 80px" data-testid="part-ccy-select">
                    <el-option label="CNY" value="CNY" />
                    <el-option label="USD" value="USD" />
                    <el-option label="EUR" value="EUR" />
                    <el-option label="JPY" value="JPY" />
                  </el-select>
                </el-form-item>
                <el-form-item>
                  <el-button type="primary" :loading="submittingPart" data-testid="add-part-btn" @click="handleAddSparePart">
                    添加备件
                  </el-button>
                </el-form-item>
              </el-form>
            </div>
          </div>

          <!-- Workflow Action 1: Submit DRAFT -->
          <div v-if="detailDrawer.data.value.status === 'DRAFT'" class="indx-card" style="margin-bottom: 16px">
            <h3 class="indx-section-title">提交维护工单</h3>
            <p style="margin: 0 0 10px; font-size: 13px; color: var(--indx-muted)">
              {{
                detailDrawer.data.value.requires_group_approval
                  ? '该工单涉及停线或 CRITICAL 优先级，提交后将冻结审批快照 SHA-256 并进入集团审批队列。'
                  : '常规维护工单提交后将直接批准并允许开工执行。'
              }}
            </p>
            <el-button
              type="primary"
              :disabled="!auth.canWrite('indx:workorder:manage')"
              :loading="submittingAction"
              data-testid="submit-wo-btn"
              @click="handleSubmitWorkOrder"
            >
              提交工单
            </el-button>
          </div>

          <!-- Workflow Action 2: Group Approval (SHA-256 + SoD Frontend Guard) -->
          <div v-if="detailDrawer.data.value.status === 'PENDING_APPROVAL'" class="indx-card" style="margin-bottom: 16px">
            <h3 class="indx-section-title">集团高风险停线审批（SHA-256 + SoD 异人复核）</h3>
            <div style="margin-bottom: 10px">
              <div style="font-size: 12px; color: var(--indx-muted); margin-bottom: 4px">冻结快照摘要 (approval_snapshot_sha256)</div>
              <div class="indx-sha-box" data-testid="wo-snapshot-sha">{{ detailDrawer.data.value.approval_snapshot_sha256 || '—' }}</div>
            </div>

            <el-alert
              v-if="isCurrentUserSodBlocked"
              type="error"
              show-icon
              :closable="false"
              style="margin-bottom: 12px"
              data-testid="sod-block-alert"
              title="INDX_SOD_VIOLATION 前端拦截：您是当前工单的创建人或提交人，依据职责分离（SoD）红线，严禁审批本人提交的高风险停线维护工单。"
            />

            <el-form label-position="top" size="small">
              <el-form-item label="核验快照 SHA-256（须与上方 64 位摘要严格一致）" required>
                <el-input
                  v-model="approvalForm.expected_snapshot_sha256"
                  placeholder="粘贴 64 位小写 hex 摘要"
                  data-testid="approval-sha-input"
                />
              </el-form-item>
              <el-form-item label="审批意见">
                <el-input v-model="approvalForm.notes" placeholder="审批说明" />
              </el-form-item>
              <div style="display: flex; gap: 8px">
                <el-button
                  type="success"
                  :disabled="!canApproveCurrentWo"
                  :loading="submittingAction"
                  data-testid="approve-wo-btn"
                  @click="handleApprovalDecision('APPROVE')"
                >
                  批准通过
                </el-button>
                <el-button
                  type="danger"
                  plain
                  :disabled="!canApproveCurrentWo"
                  :loading="submittingAction"
                  data-testid="reject-wo-btn"
                  @click="handleApprovalDecision('REJECT')"
                >
                  驳回工单
                </el-button>
              </div>
            </el-form>
          </div>

          <!-- Workflow Action 3: Start Execution -->
          <div v-if="detailDrawer.data.value.status === 'APPROVED'" class="indx-card" style="margin-bottom: 16px">
            <h3 class="indx-section-title">开工执行</h3>
            <el-button
              type="primary"
              :disabled="!auth.canWrite('indx:workorder:manage')"
              :loading="submittingAction"
              data-testid="start-wo-btn"
              @click="handleStartWorkOrder"
            >
              开始现场维护 (IN_PROGRESS)
            </el-button>
          </div>

          <!-- Workflow Action 4: Attach Completion Receipt & Close Gate -->
          <div
            v-if="['APPROVED', 'IN_PROGRESS'].includes(detailDrawer.data.value.status)"
            class="indx-card"
            style="margin-bottom: 16px"
          >
            <h3 class="indx-section-title">完工验收回执与结案门禁</h3>

            <el-alert
              v-if="!detailDrawer.data.value.completion_receipt_verified"
              type="warning"
              show-icon
              :closable="false"
              style="margin-bottom: 12px"
              data-testid="receipt-required-alert"
              title="INDX_COMPLETION_RECEIPT_REQUIRED：尚未挂载已校验的完工验收回执（64 位 SHA-256），系统禁止直接结案。"
            />
            <el-alert
              v-else
              type="success"
              show-icon
              :closable="false"
              style="margin-bottom: 12px"
              :title="`完工验收回执已核验：${detailDrawer.data.value.completion_receipt_ref}`"
            />

            <el-form
              v-if="!detailDrawer.data.value.completion_receipt_verified && auth.canWrite('indx:workorder:manage')"
              label-position="top"
              size="small"
              style="margin-bottom: 14px"
            >
              <el-form-item label="回执单号 (receipt_ref)" required>
                <el-input v-model="receiptForm.receipt_ref" placeholder="如 RCPT-2026-001" data-testid="receipt-ref-input" />
              </el-form-item>
              <el-form-item label="回执文件 SHA-256（64 位十六进制）" required>
                <el-input v-model="receiptForm.receipt_sha256" placeholder="64 位 SHA-256 hex" data-testid="receipt-sha-input" />
              </el-form-item>
              <el-form-item label="验收人备注">
                <el-input v-model="receiptForm.inspector_notes" placeholder="现场验收合格记录" />
              </el-form-item>
              <el-button
                type="primary"
                plain
                :loading="submittingAction"
                data-testid="attach-receipt-btn"
                @click="handleAttachReceipt"
              >
                挂载并核验完工回执
              </el-button>
            </el-form>

            <el-divider />

            <el-form label-position="top" size="small">
              <el-form-item label="结案说明">
                <el-input v-model="closureNotes" placeholder="维护闭环总结" data-testid="closure-notes-input" />
              </el-form-item>
              <el-button
                type="success"
                :disabled="!auth.canWrite('indx:workorder:manage') || !detailDrawer.data.value.completion_receipt_verified"
                :loading="submittingAction"
                data-testid="close-wo-btn"
                @click="handleCloseWorkOrder"
              >
                确认结案关闭 (CLOSED)
              </el-button>
            </el-form>
          </div>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  addSparePartApi,
  attachCompletionReceiptApi,
  closeWorkOrderApi,
  createWorkOrderApi,
  decideWorkOrderApprovalApi,
  getWorkOrderApi,
  listEquipmentApi,
  listWorkOrdersApi,
  startWorkOrderApi,
  submitWorkOrderApi,
} from '@/api/indx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import {
  formatCurrencyAmount,
  formatDecimal,
  isSelfApprovalBlocked,
  isValidNonNegativeDecimalInput,
  isValidPositiveDecimalInput,
  isValidSha256Hex,
  sumCurrencyMaps,
} from '@/utils/format'
import type {
  CostCategory,
  EquipmentAsset,
  MaintenanceType,
  MaintenanceWorkOrder,
  WorkOrderPriority,
} from '@/types/indx'

const auth = useAuthStore()

const equipmentList = ref<EquipmentAsset[]>([])
const workOrders = ref<MaintenanceWorkOrder[]>([])
const loading = ref(false)
const loadError = ref('')
const filterStatus = ref('')
const filterEquipmentId = ref('')

const detailDrawer = useDrawerGuard<MaintenanceWorkOrder>()

const aggregatedCurrencyTotals = computed(() =>
  sumCurrencyMaps(workOrders.value.map((w) => w.cost_totals_by_currency || {}))
)

function countByStatus(st: string): number {
  return workOrders.value.filter((w) => w.status === st).length
}

function priorityTagType(p: string): 'danger' | 'warning' | 'info' {
  if (p === 'CRITICAL') return 'danger'
  if (p === 'HIGH') return 'warning'
  return 'info'
}

function woStatusTagType(st: string): 'info' | 'warning' | 'primary' | 'success' | 'danger' {
  if (st === 'DRAFT') return 'info'
  if (st === 'PENDING_APPROVAL') return 'warning'
  if (st === 'APPROVED' || st === 'IN_PROGRESS') return 'primary'
  if (st === 'CLOSED') return 'success'
  return 'danger'
}

const isCurrentUserSodBlocked = computed(() => {
  const wo = detailDrawer.data.value
  const uid = auth.profile?.user_id
  if (!wo || !uid) return false
  return isSelfApprovalBlocked(uid, wo.created_by) || isSelfApprovalBlocked(uid, wo.submitted_by)
})

const canApproveCurrentWo = computed(() => {
  return auth.canWrite('indx:workorder:approve') && !isCurrentUserSodBlocked.value
})

async function loadEquipment(): Promise<void> {
  try {
    const res = await listEquipmentApi({ limit: 200 })
    equipmentList.value = res.items
  } catch {
    // Non-blocking
  }
}

async function loadWorkOrders(): Promise<void> {
  loading.value = true
  try {
    const res = await listWorkOrdersApi({
      status: filterStatus.value || undefined,
      equipment_id: filterEquipmentId.value || undefined,
      limit: 200,
    })
    workOrders.value = res.items
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载维护工单失败')
  } finally {
    loading.value = false
  }
}

// --- Detail Drawer & Sub-Forms ---
const partForm = reactive({
  part_code: '',
  part_name: '',
  cost_category: 'SPARE_PART' as CostCategory,
  quantity: '1',
  unit_cost: '',
  currency: 'CNY',
})

const approvalForm = reactive({
  expected_snapshot_sha256: '',
  notes: '',
})

const receiptForm = reactive({
  receipt_ref: '',
  receipt_sha256: '',
  inspector_notes: '',
})

const closureNotes = ref('')
const submittingPart = ref(false)
const submittingAction = ref(false)

function syncDrawerForms(wo: MaintenanceWorkOrder | null): void {
  if (!wo) return
  approvalForm.expected_snapshot_sha256 = wo.approval_snapshot_sha256 || ''
  approvalForm.notes = ''
  receiptForm.receipt_ref = ''
  receiptForm.receipt_sha256 = ''
  receiptForm.inspector_notes = ''
  closureNotes.value = ''
}

function openDetailDrawer(workOrderId: string): void {
  void detailDrawer
    .openWith(
      (signal) => getWorkOrderApi(workOrderId, signal),
      (err) => extractErrorMessage(err, '加载工单详情失败')
    )
    .then((wo) => {
      syncDrawerForms(wo)
    })
}

async function refreshCurrentDetail(updated: MaintenanceWorkOrder): Promise<void> {
  detailDrawer.data.value = updated
  syncDrawerForms(updated)
  await loadWorkOrders()
}

// --- Create Work Order ---
const createDialogVisible = ref(false)
const submittingCreate = ref(false)
const createForm = reactive({
  equipment_id: '',
  title: '',
  description: '',
  maintenance_type: 'PREDICTIVE' as MaintenanceType,
  priority: 'MEDIUM' as WorkOrderPriority,
  requires_line_stoppage: false,
  estimated_cost: '0.00',
  estimated_currency: 'CNY',
})

const selectedCreateEquipment = computed(() => equipmentList.value.find((e) => e.id === createForm.equipment_id))

function openCreateDialog(): void {
  const activeEq = equipmentList.value.find((e) => e.status !== 'DECOMMISSIONED')
  createForm.equipment_id = activeEq?.id || equipmentList.value[0]?.id || ''
  createForm.title = ''
  createForm.description = ''
  createForm.maintenance_type = 'PREDICTIVE'
  createForm.priority = 'MEDIUM'
  createForm.requires_line_stoppage = false
  createForm.estimated_cost = '0.00'
  createForm.estimated_currency = 'CNY'
  createDialogVisible.value = true
}

async function handleCreateWorkOrder(): Promise<void> {
  if (!createForm.equipment_id || !createForm.title.trim()) {
    ElMessage.warning('请选择目标设备并填写工单标题')
    return
  }
  if (!isValidNonNegativeDecimalInput(createForm.estimated_cost)) {
    ElMessage.warning('预估费用必须为合法非负数字')
    return
  }
  submittingCreate.value = true
  try {
    const wo = await createWorkOrderApi({
      equipment_id: createForm.equipment_id,
      title: createForm.title.trim(),
      description: createForm.description.trim(),
      maintenance_type: createForm.maintenance_type,
      priority: createForm.priority,
      requires_line_stoppage: createForm.requires_line_stoppage,
      estimated_cost: createForm.estimated_cost.trim(),
      estimated_currency: createForm.estimated_currency,
    })
    ElMessage.success(`工单 ${wo.work_order_number} 创建成功`)
    createDialogVisible.value = false
    await loadWorkOrders()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建维护工单失败'))
  } finally {
    submittingCreate.value = false
  }
}

async function handleAddSparePart(): Promise<void> {
  const wo = detailDrawer.data.value
  if (!wo) return
  if (!partForm.part_code.trim() || !partForm.part_name.trim()) {
    ElMessage.warning('请填写备件编码和名称')
    return
  }
  if (!isValidPositiveDecimalInput(partForm.quantity) || !isValidNonNegativeDecimalInput(partForm.unit_cost)) {
    ElMessage.warning('数量须大于 0，单价须为合法非负数字')
    return
  }
  submittingPart.value = true
  try {
    const updated = await addSparePartApi(wo.id, {
      part_code: partForm.part_code.trim(),
      part_name: partForm.part_name.trim(),
      cost_category: partForm.cost_category,
      quantity: partForm.quantity.trim(),
      unit_cost: partForm.unit_cost.trim(),
      currency: partForm.currency,
    })
    partForm.part_code = ''
    partForm.part_name = ''
    partForm.quantity = '1'
    partForm.unit_cost = ''
    ElMessage.success('备件成本明细已添加')
    await refreshCurrentDetail(updated)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '添加备件明细失败'))
  } finally {
    submittingPart.value = false
  }
}

async function handleSubmitWorkOrder(): Promise<void> {
  const wo = detailDrawer.data.value
  if (!wo) return
  submittingAction.value = true
  try {
    const updated = await submitWorkOrderApi(wo.id)
    ElMessage.success(`工单已提交，当前状态：${updated.status}`)
    await refreshCurrentDetail(updated)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '提交工单失败'))
  } finally {
    submittingAction.value = false
  }
}

async function handleApprovalDecision(decision: 'APPROVE' | 'REJECT'): Promise<void> {
  const wo = detailDrawer.data.value
  if (!wo) return
  if (isCurrentUserSodBlocked.value) {
    ElMessage.error('INDX_SOD_VIOLATION：创建人/提交人不得审批本人工单')
    return
  }
  if (!isValidSha256Hex(approvalForm.expected_snapshot_sha256)) {
    ElMessage.warning('请输入合法的 64 位十六进制 SHA-256 快照摘要')
    return
  }
  submittingAction.value = true
  try {
    const updated = await decideWorkOrderApprovalApi(wo.id, {
      decision,
      expected_snapshot_sha256: approvalForm.expected_snapshot_sha256.trim().toLowerCase(),
      notes: approvalForm.notes.trim(),
    })
    ElMessage.success(`审批决策已生效：${updated.status}`)
    await refreshCurrentDetail(updated)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '集团审批提交失败'))
  } finally {
    submittingAction.value = false
  }
}

async function handleStartWorkOrder(): Promise<void> {
  const wo = detailDrawer.data.value
  if (!wo) return
  submittingAction.value = true
  try {
    const updated = await startWorkOrderApi(wo.id)
    ElMessage.success('工单已进入现场维护状态 (IN_PROGRESS)')
    await refreshCurrentDetail(updated)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '开工失败'))
  } finally {
    submittingAction.value = false
  }
}

async function handleAttachReceipt(): Promise<void> {
  const wo = detailDrawer.data.value
  if (!wo) return
  if (!receiptForm.receipt_ref.trim()) {
    ElMessage.warning('请填写完工验收回执单号')
    return
  }
  if (!isValidSha256Hex(receiptForm.receipt_sha256)) {
    ElMessage.warning('回执 SHA-256 必须为 64 位十六进制字符')
    return
  }
  submittingAction.value = true
  try {
    const updated = await attachCompletionReceiptApi(wo.id, {
      receipt_ref: receiptForm.receipt_ref.trim(),
      receipt_sha256: receiptForm.receipt_sha256.trim().toLowerCase(),
      inspector_notes: receiptForm.inspector_notes.trim(),
    })
    ElMessage.success('完工验收回执已挂载并核验通过')
    await refreshCurrentDetail(updated)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '挂载完工回执失败'))
  } finally {
    submittingAction.value = false
  }
}

async function handleCloseWorkOrder(): Promise<void> {
  const wo = detailDrawer.data.value
  if (!wo) return
  if (!wo.completion_receipt_verified) {
    ElMessage.error('INDX_COMPLETION_RECEIPT_REQUIRED：必须先挂载并核验完工回执方可结案')
    return
  }
  submittingAction.value = true
  try {
    const updated = await closeWorkOrderApi(wo.id, { closure_notes: closureNotes.value.trim() })
    ElMessage.success(`工单 ${updated.work_order_number} 已结案关闭`)
    await refreshCurrentDetail(updated)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '工单结案失败'))
  } finally {
    submittingAction.value = false
  }
}

onMounted(() => {
  void Promise.all([loadEquipment(), loadWorkOrders()])
})
</script>
