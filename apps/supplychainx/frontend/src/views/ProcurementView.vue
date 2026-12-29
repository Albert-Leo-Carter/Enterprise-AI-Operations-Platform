<template>
  <div class="scx-page">
    <div class="scx-page-header">
      <div>
        <h2 class="scx-page-title">多币种采购订单与三单匹配</h2>
        <p class="scx-page-subtitle">严格按币种分列 Decimal 精确金额、幂等下单、高额单 SHA-256 异人审批（SoD）与 PO/Receipt/Invoice 三单核对</p>
      </div>
      <div style="display: flex; gap: 8px; flex-wrap: wrap">
        <el-button
          type="primary"
          :disabled="!auth.canWrite('scx:po:manage')"
          data-testid="create-po-btn"
          @click="openCreatePoDialog"
        >
          新建采购订单
        </el-button>
        <el-button
          type="success"
          plain
          :disabled="!auth.canWrite('scx:receipt:manage')"
          data-testid="create-receipt-btn"
          @click="openCreateReceiptDialog"
        >
          收货三单匹配
        </el-button>
      </div>
    </div>

    <!-- Multi-currency KPI strip (NEVER sums across currencies) -->
    <div class="scx-kpi-grid" data-testid="currency-totals-grid">
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">采购订单总数</div>
        <div class="scx-kpi-value">{{ pos.length }}</div>
      </div>
      <div
        v-for="(amount, ccy) in totalsByCurrency"
        :key="ccy"
        class="scx-kpi-card"
        :data-testid="`currency-total-${ccy}`"
      >
        <div class="scx-kpi-label">{{ ccy }} 采购总额（严禁跨币种混加）</div>
        <div class="scx-kpi-value scx-mono">{{ formatCurrencyAmount(ccy, amount) }}</div>
      </div>
      <div v-if="Object.keys(totalsByCurrency).length === 0" class="scx-kpi-card">
        <div class="scx-kpi-label">分币种采购总额</div>
        <div class="scx-kpi-value" style="font-size: 15px; color: #94a3b8">暂无订单数据</div>
      </div>
    </div>

    <div class="scx-card">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="采购订单 (PO)" name="orders">
          <div class="scx-toolbar">
            <el-select v-model="poFilters.status" placeholder="订单状态" clearable style="width: 170px" @change="loadPOs">
              <el-option label="DRAFT" value="DRAFT" />
              <el-option label="PENDING_APPROVAL" value="PENDING_APPROVAL" />
              <el-option label="APPROVED" value="APPROVED" />
              <el-option label="REJECTED" value="REJECTED" />
              <el-option label="PARTIALLY_RECEIVED" value="PARTIALLY_RECEIVED" />
              <el-option label="RECEIVED" value="RECEIVED" />
            </el-select>
            <el-select v-model="poFilters.currency" placeholder="币种" clearable style="width: 120px" @change="loadPOs">
              <el-option label="CNY" value="CNY" />
              <el-option label="USD" value="USD" />
              <el-option label="EUR" value="EUR" />
            </el-select>
            <el-button :loading="loadingPOs" @click="loadPOs">刷新</el-button>
          </div>

          <el-alert v-if="poError" type="error" :title="poError" show-icon :closable="false" style="margin-bottom: 12px" />

          <div class="scx-table-scroll">
            <el-table v-if="pos.length > 0 || loadingPOs" v-loading="loadingPOs" :data="pos" stripe border>
              <el-table-column prop="po_number" label="PO 单号" min-width="140">
                <template #default="{ row }">
                  <span class="scx-mono">{{ row.po_number }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="currency" label="币种" width="80" />
              <el-table-column label="含税总额" min-width="150" align="right">
                <template #default="{ row }">
                  <span class="scx-mono">{{ formatCurrencyAmount(row.currency, row.total_amount) }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="status" label="状态" width="160">
                <template #default="{ row }">
                  <el-tag :type="poStatusType(row.status)" size="small">{{ row.status }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="高额审批" width="100">
                <template #default="{ row }">
                  <el-tag :type="row.requires_approval ? 'warning' : 'info'" size="small" effect="plain">
                    {{ row.requires_approval ? '需审批' : '直通' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="创建时间" width="170">
                <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
              </el-table-column>
              <el-table-column label="操作" width="170" fixed="right">
                <template #default="{ row }">
                  <el-button link type="primary" size="small" @click="openPoDrawer(row)">详情 / 审批</el-button>
                  <el-button
                    v-if="row.status === 'DRAFT'"
                    link
                    type="success"
                    size="small"
                    :disabled="!auth.canWrite('scx:po:manage')"
                    @click="handleSubmitDraft(row)"
                  >
                    提交
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="暂无采购订单" />
          </div>
        </el-tab-pane>

        <el-tab-pane label="收货与三单匹配 (Receipts)" name="receipts">
          <div class="scx-toolbar">
            <el-select v-model="receiptFilters.match_status" placeholder="匹配结果" clearable style="width: 180px" @change="loadReceipts">
              <el-option label="MATCHED (匹配入库)" value="MATCHED" />
              <el-option label="AMOUNT_VARIANCE (金额差异)" value="AMOUNT_VARIANCE" />
            </el-select>
            <el-button :loading="loadingReceipts" @click="loadReceipts">刷新</el-button>
          </div>

          <el-alert v-if="receiptError" type="error" :title="receiptError" show-icon :closable="false" style="margin-bottom: 12px" />

          <div class="scx-table-scroll">
            <el-table v-if="receipts.length > 0 || loadingReceipts" v-loading="loadingReceipts" :data="receipts" stripe border>
              <el-table-column prop="receipt_number" label="收货单号" min-width="140">
                <template #default="{ row }"><span class="scx-mono">{{ row.receipt_number }}</span></template>
              </el-table-column>
              <el-table-column prop="warehouse_code" label="入库仓" width="120" />
              <el-table-column prop="invoice_number" label="发票号" min-width="130" />
              <el-table-column label="收货含税额" min-width="140" align="right">
                <template #default="{ row }"><span class="scx-mono">{{ formatCurrencyAmount(row.currency, row.receipt_total) }}</span></template>
              </el-table-column>
              <el-table-column label="发票金额" min-width="140" align="right">
                <template #default="{ row }"><span class="scx-mono">{{ formatCurrencyAmount(row.currency, row.invoice_amount) }}</span></template>
              </el-table-column>
              <el-table-column label="偏差金额" min-width="130" align="right">
                <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.variance_amount, 6, 2) }}</span></template>
              </el-table-column>
              <el-table-column label="三单核对结论" width="150">
                <template #default="{ row }">
                  <el-tag :type="row.match_status === 'MATCHED' ? 'success' : 'danger'" size="small">
                    {{ row.match_status }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="收货时间" width="170">
                <template #default="{ row }">{{ formatDateTime(row.received_at) }}</template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="暂无收货与三单匹配记录" />
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- PO Detail & Approval Drawer (Race-Condition Guarded) -->
    <el-drawer v-model="poDrawer.visible.value" title="采购订单详情与高额审批" size="min(620px, 95vw)" @close="poDrawer.close()">
      <div v-loading="poDrawer.loading.value">
        <el-alert v-if="poDrawer.errorMessage.value" type="error" :title="poDrawer.errorMessage.value" show-icon :closable="false" />
        <template v-else-if="poDrawer.data.value">
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="PO 单号"><span class="scx-mono">{{ poDrawer.data.value.po_number }}</span></el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="poStatusType(poDrawer.data.value.status)" size="small">{{ poDrawer.data.value.status }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="币种与金额">
              <span class="scx-mono">
                小计 {{ formatCurrencyAmount(poDrawer.data.value.currency, poDrawer.data.value.subtotal_amount) }} |
                税额 {{ formatCurrencyAmount(poDrawer.data.value.currency, poDrawer.data.value.tax_amount) }} |
                总额 {{ formatCurrencyAmount(poDrawer.data.value.currency, poDrawer.data.value.total_amount) }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="幂等键 (Idempotency-Key)">
              <span class="scx-mono">{{ poDrawer.data.value.idempotency_key }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="审批快照 SHA-256">
              <span class="scx-mono" style="word-break: break-all; font-size: 12px">{{ poDrawer.data.value.approval_snapshot_sha256 }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="制单人 ID"><span class="scx-mono">{{ poDrawer.data.value.created_by }}</span></el-descriptions-item>
            <el-descriptions-item v-if="poDrawer.data.value.approved_by" label="审批人 ID">
              <span class="scx-mono">{{ poDrawer.data.value.approved_by }}</span>
            </el-descriptions-item>
            <el-descriptions-item v-if="poDrawer.data.value.rejection_reason" label="驳回原因">
              {{ poDrawer.data.value.rejection_reason }}
            </el-descriptions-item>
          </el-descriptions>

          <h4 style="margin: 16px 0 8px">订单明细行</h4>
          <el-table :data="poDrawer.data.value.lines" size="small" border>
            <el-table-column prop="sku_code" label="SKU" width="110" />
            <el-table-column prop="item_name" label="物料名称" min-width="120" />
            <el-table-column label="订购/已收" width="130">
              <template #default="{ row }">
                <span class="scx-mono">{{ formatDecimal(row.ordered_qty, 2, 0) }} / {{ formatDecimal(row.received_qty, 2, 0) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="单价" width="100" align="right">
              <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.unit_price, 4, 2) }}</span></template>
            </el-table-column>
            <el-table-column label="行总额" width="120" align="right">
              <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.line_total, 4, 2) }}</span></template>
            </el-table-column>
          </el-table>

          <!-- High-Value PO Approval Section with SoD Frontend Guard -->
          <div v-if="poDrawer.data.value.status === 'PENDING_APPROVAL'" class="scx-approval-box">
            <h4 style="margin: 0 0 10px">高额采购单 SHA-256 快照审批</h4>
            <el-alert
              v-if="isSelfCreatedPo"
              type="error"
              show-icon
              :closable="false"
              data-testid="sod-self-approval-alert"
              style="margin-bottom: 12px"
              title="职责分离 (SoD) 前端拦截：当前账号为该高额采购单制单人，不可审批或驳回本人创建的订单（后端同步强制校验 403 SCX_SOD_VIOLATION）。"
            />
            <el-input
              v-model="approvalComment"
              type="textarea"
              :rows="2"
              placeholder="审批意见（驳回时建议填写原因）"
              :disabled="isSelfCreatedPo || !auth.canWrite('scx:po:approve')"
              style="margin-bottom: 12px"
            />
            <div style="display: flex; gap: 10px">
              <el-button
                type="success"
                :loading="submitting"
                :disabled="isSelfCreatedPo || !auth.canWrite('scx:po:approve')"
                data-testid="po-approve-btn"
                @click="handleApprovalDecision('APPROVE')"
              >
                校验 SHA-256 并批准
              </el-button>
              <el-button
                type="danger"
                plain
                :loading="submitting"
                :disabled="isSelfCreatedPo || !auth.canWrite('scx:po:approve')"
                data-testid="po-reject-btn"
                @click="handleApprovalDecision('REJECT')"
              >
                驳回
              </el-button>
            </div>
          </div>
        </template>
      </div>
    </el-drawer>

    <!-- Create PO Dialog -->
    <el-dialog v-model="createPoVisible" title="新建多币种采购订单（幂等防重）" width="min(740px, 95vw)">
      <el-form :model="poForm" label-position="top">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="PO 单号" required>
              <el-input v-model="poForm.po_number" placeholder="如 PO-2026-0001" data-testid="po-number-input" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="Idempotency-Key（幂等键）" required>
              <el-input v-model="poIdempotencyKey" class="scx-mono">
                <template #append>
                  <el-button @click="poIdempotencyKey = createIdempotencyKey('po')">重新生成</el-button>
                </template>
              </el-input>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="14">
            <el-form-item label="供应商（仅 ACTIVE 可下单）" required>
              <el-select v-model="poForm.supplier_id" placeholder="选择合作中供应商" style="width: 100%" data-testid="po-supplier-select">
                <el-option
                  v-for="s in supplierOptions"
                  :key="s.id"
                  :label="`${s.supplier_code} - ${s.name} (${s.status})`"
                  :value="s.id"
                  :disabled="s.status !== 'ACTIVE'"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="10">
            <el-form-item label="订单币种" required>
              <el-select v-model="poForm.currency" style="width: 100%">
                <el-option label="CNY" value="CNY" />
                <el-option label="USD" value="USD" />
                <el-option label="EUR" value="EUR" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-alert
          v-if="estimatedPoTotal >= getApprovalThreshold(poForm.currency)"
          type="warning"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
          :title="`高额订单提示：预估含税总额 ${poForm.currency} ${estimatedPoTotal.toFixed(2)} 已达到审批阈值 (${poForm.currency} ${getApprovalThreshold(poForm.currency)})，提交后将进入 PENDING_APPROVAL 并生成 SHA-256 审批快照。`"
        />

        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px">
          <strong>订单明细行</strong>
          <el-button size="small" @click="addPoLine">+ 添加明细行</el-button>
        </div>

        <div v-for="(line, idx) in poForm.lines" :key="idx" class="scx-line-row">
          <el-input v-model="line.sku_code" placeholder="SKU 编码" style="width: 130px" />
          <el-input v-model="line.item_name" placeholder="物料名称" style="flex: 1; min-width: 120px" />
          <el-input v-model="line.ordered_qty" placeholder="数量" style="width: 95px" />
          <el-input v-model="line.unit_price" placeholder="单价" style="width: 105px" />
          <el-input v-model="line.tax_rate" placeholder="税率(如0.13)" style="width: 100px" />
          <el-button v-if="poForm.lines.length > 1" link type="danger" @click="poForm.lines.splice(idx, 1)">删除</el-button>
        </div>

        <el-form-item label="备注" style="margin-top: 10px">
          <el-input v-model="poForm.notes" type="textarea" :rows="2" />
        </el-form-item>

        <el-checkbox v-model="poForm.submit_immediately">创建后立即提交</el-checkbox>
      </el-form>
      <template #footer>
        <el-button @click="createPoVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" data-testid="po-create-confirm" @click="submitCreatePo">
          确认下单
        </el-button>
      </template>
    </el-dialog>

    <!-- Create 3-Way Match Receipt Dialog -->
    <el-dialog v-model="createReceiptVisible" title="创建收货单与三单匹配 (PO / Receipt / Invoice)" width="min(680px, 95vw)">
      <el-form :model="receiptForm" label-position="top">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="关联已审批 PO" required>
              <el-select v-model="receiptForm.po_id" placeholder="选择待收货 PO" style="width: 100%" @change="onReceiptPoChange">
                <el-option
                  v-for="p in receivablePOs"
                  :key="p.id"
                  :label="`${p.po_number} (${p.currency} ${formatDecimal(p.total_amount)})`"
                  :value="p.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="收货单号" required>
              <el-input v-model="receiptForm.receipt_number" placeholder="如 RCPT-2026-0001" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="入库仓编码" required>
              <el-input v-model="receiptForm.warehouse_code" placeholder="如 WH-SH-01" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="发票号" required>
              <el-input v-model="receiptForm.invoice_number" placeholder="INV-2026-001" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item :label="`发票金额 (${receiptForm.currency || '币种随PO'})`" required>
              <el-input v-model="receiptForm.invoice_amount" placeholder="精确金额" />
            </el-form-item>
          </el-col>
        </el-row>

        <template v-if="receiptForm.lines.length > 0">
          <div style="margin-bottom: 8px; font-weight: 600">本次收货明细（严禁超出剩余可收数量）</div>
          <div v-for="rl in receiptForm.lines" :key="rl.po_line_id" class="scx-line-row">
            <span class="scx-mono" style="width: 120px">{{ rl.sku_code }}</span>
            <span style="font-size: 12px; color: #64748b; width: 140px">剩余: {{ formatDecimal(rl.remaining_qty, 2, 0) }}</span>
            <el-input v-model="rl.received_qty" placeholder="实收数量" style="width: 140px" />
          </div>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="createReceiptVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCreateReceipt">执行三单匹配</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import {
  createPurchaseOrderApi,
  createReceiptApi,
  decidePurchaseOrderApprovalApi,
  getPurchaseOrderApi,
  listPurchaseOrdersApi,
  listReceiptsApi,
  listSuppliersApi,
  submitPurchaseOrderApi,
} from '@/api/scx'
import { extractErrorMessage } from '@/api/client'
import type { PurchaseOrderItem, ReceiptItem, SupplierItem } from '@/types/scx'
import {
  compareDecimalStrings,
  createIdempotencyKey,
  formatCurrencyAmount,
  formatDateTime,
  formatDecimal,
  getApprovalThreshold,
  subtractDecimalStrings,
} from '@/utils/format'

const auth = useAuthStore()
const poDrawer = useDrawerGuard<PurchaseOrderItem>()

const activeTab = ref('orders')
const pos = ref<PurchaseOrderItem[]>([])
const totalsByCurrency = ref<Record<string, string>>({})
const receipts = ref<ReceiptItem[]>([])
const supplierOptions = ref<SupplierItem[]>([])

const loadingPOs = ref(false)
const loadingReceipts = ref(false)
const submitting = ref(false)
const poError = ref('')
const receiptError = ref('')

const poFilters = reactive({ status: '', currency: '' })
const receiptFilters = reactive({ match_status: '' })

const receivablePOs = computed(() =>
  pos.value.filter((p) => p.status === 'APPROVED' || p.status === 'PARTIALLY_RECEIVED')
)

const isSelfCreatedPo = computed(() =>
  Boolean(poDrawer.data.value && auth.profile?.user_id && poDrawer.data.value.created_by === auth.profile.user_id)
)

function poStatusType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'APPROVED' || status === 'RECEIVED') return 'success'
  if (status === 'PENDING_APPROVAL' || status === 'PARTIALLY_RECEIVED') return 'warning'
  if (status === 'REJECTED') return 'danger'
  return 'info'
}

async function loadPOs(): Promise<void> {
  loadingPOs.value = true
  poError.value = ''
  try {
    const data = await listPurchaseOrdersApi({
      status: poFilters.status || undefined,
      currency: poFilters.currency || undefined,
    })
    pos.value = data.items
    totalsByCurrency.value = data.totals_by_currency
  } catch (err) {
    poError.value = extractErrorMessage(err, '加载采购订单失败')
  } finally {
    loadingPOs.value = false
  }
}

async function loadReceipts(): Promise<void> {
  loadingReceipts.value = true
  receiptError.value = ''
  try {
    receipts.value = await listReceiptsApi({
      match_status: receiptFilters.match_status || undefined,
    })
  } catch (err) {
    receiptError.value = extractErrorMessage(err, '加载收货三单匹配记录失败')
  } finally {
    loadingReceipts.value = false
  }
}

const approvalComment = ref('')

function openPoDrawer(row: PurchaseOrderItem): void {
  approvalComment.value = ''
  void poDrawer.openWith(
    (signal) => getPurchaseOrderApi(row.id, signal),
    (err) => extractErrorMessage(err, '加载采购订单详情失败')
  )
}

async function handleSubmitDraft(row: PurchaseOrderItem): Promise<void> {
  submitting.value = true
  try {
    const updated = await submitPurchaseOrderApi(row.id)
    ElMessage.success(`采购单 ${updated.po_number} 已提交，当前状态：${updated.status}`)
    await loadPOs()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '提交采购单失败'))
  } finally {
    submitting.value = false
  }
}

async function handleApprovalDecision(action: 'APPROVE' | 'REJECT'): Promise<void> {
  const po = poDrawer.data.value
  if (!po) return
  if (isSelfCreatedPo.value) {
    ElMessage.error('职责分离 (SoD) 拦截：制单人不可审批本人创建的高额采购单')
    return
  }
  submitting.value = true
  try {
    const updated = await decidePurchaseOrderApprovalApi(po.id, {
      action,
      snapshot_sha256: po.approval_snapshot_sha256,
      comment: approvalComment.value.trim(),
    })
    poDrawer.data.value = updated
    ElMessage.success(action === 'APPROVE' ? '采购单已批准' : '采购单已驳回')
    await loadPOs()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行审批决策失败'))
  } finally {
    submitting.value = false
  }
}

// Create PO Dialog
const createPoVisible = ref(false)
const poIdempotencyKey = ref(createIdempotencyKey('po'))
const poForm = reactive({
  po_number: '',
  supplier_id: '',
  currency: 'CNY',
  notes: '',
  submit_immediately: true,
  lines: [{ sku_code: '', item_name: '', ordered_qty: '10', unit_price: '100.00', tax_rate: '0.13' }],
})

const estimatedPoTotal = computed(() =>
  poForm.lines.reduce((acc, ln) => {
    const qty = Number(ln.ordered_qty) || 0
    const price = Number(ln.unit_price) || 0
    const tax = Number(ln.tax_rate) || 0
    return acc + qty * price * (1 + tax)
  }, 0)
)

function addPoLine(): void {
  poForm.lines.push({ sku_code: '', item_name: '', ordered_qty: '1', unit_price: '0.00', tax_rate: '0.00' })
}

async function openCreatePoDialog(): Promise<void> {
  poIdempotencyKey.value = createIdempotencyKey('po')
  poForm.po_number = ''
  poForm.supplier_id = ''
  poForm.currency = 'CNY'
  poForm.notes = ''
  poForm.submit_immediately = true
  poForm.lines = [{ sku_code: '', item_name: '', ordered_qty: '10', unit_price: '100.00', tax_rate: '0.13' }]
  createPoVisible.value = true
  try {
    supplierOptions.value = await listSuppliersApi({ limit: 200 })
  } catch {
    supplierOptions.value = []
  }
}

async function submitCreatePo(): Promise<void> {
  if (!poForm.po_number.trim() || !poForm.supplier_id) {
    ElMessage.warning('请填写 PO 单号并选择合作中供应商')
    return
  }
  if (poForm.lines.some((l) => !l.sku_code.trim() || !l.item_name.trim())) {
    ElMessage.warning('请完善全部明细行的 SKU 与物料名称')
    return
  }
  submitting.value = true
  try {
    const created = await createPurchaseOrderApi(
      {
        po_number: poForm.po_number.trim(),
        supplier_id: poForm.supplier_id,
        currency: poForm.currency,
        notes: poForm.notes.trim(),
        submit_immediately: poForm.submit_immediately,
        lines: poForm.lines.map((l) => ({
          sku_code: l.sku_code.trim(),
          item_name: l.item_name.trim(),
          currency: poForm.currency,
          ordered_qty: l.ordered_qty,
          unit_price: l.unit_price,
          tax_rate: l.tax_rate || '0',
        })),
      },
      poIdempotencyKey.value.trim()
    )
    ElMessage.success(`采购单 ${created.po_number} 创建成功（状态：${created.status}）`)
    createPoVisible.value = false
    await loadPOs()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建采购订单失败'))
  } finally {
    submitting.value = false
  }
}

// Create Receipt Dialog
const createReceiptVisible = ref(false)
const receiptForm = reactive({
  po_id: '',
  receipt_number: '',
  warehouse_code: 'WH-SH-01',
  currency: 'CNY',
  invoice_number: '',
  invoice_amount: '',
  lines: [] as Array<{ po_line_id: string; sku_code: string; remaining_qty: string; received_qty: string }>,
})

function openCreateReceiptDialog(): void {
  receiptForm.po_id = ''
  receiptForm.receipt_number = ''
  receiptForm.warehouse_code = 'WH-SH-01'
  receiptForm.currency = 'CNY'
  receiptForm.invoice_number = ''
  receiptForm.invoice_amount = ''
  receiptForm.lines = []
  createReceiptVisible.value = true
}

function onReceiptPoChange(poId: string): void {
  const po = pos.value.find((p) => p.id === poId)
  if (!po) return
  receiptForm.currency = po.currency
  receiptForm.invoice_amount = po.total_amount
  receiptForm.lines = po.lines.map((ln) => {
    const rem = subtractDecimalStrings(ln.ordered_qty, ln.received_qty)
    return {
      po_line_id: ln.id,
      sku_code: ln.sku_code,
      remaining_qty: rem,
      received_qty: rem,
    }
  })
}

async function submitCreateReceipt(): Promise<void> {
  if (!receiptForm.po_id || !receiptForm.receipt_number.trim() || !receiptForm.invoice_number.trim()) {
    ElMessage.warning('请完整填写收货单号、关联 PO 与发票信息')
    return
  }
  const activeLines = receiptForm.lines.filter((l) => compareDecimalStrings(l.received_qty, '0') > 0)
  if (activeLines.length === 0) {
    ElMessage.warning('至少需要一行大于 0 的收货数量')
    return
  }
  for (const ln of activeLines) {
    if (compareDecimalStrings(ln.received_qty, ln.remaining_qty) > 0) {
      ElMessage.error(`SKU ${ln.sku_code} 实收数量超出 PO 剩余可收数量 (${ln.remaining_qty})`)
      return
    }
  }
  submitting.value = true
  try {
    const created = await createReceiptApi({
      receipt_number: receiptForm.receipt_number.trim(),
      po_id: receiptForm.po_id,
      warehouse_code: receiptForm.warehouse_code.trim(),
      currency: receiptForm.currency,
      invoice_number: receiptForm.invoice_number.trim(),
      invoice_amount: receiptForm.invoice_amount,
      lines: activeLines.map((l) => ({
        po_line_id: l.po_line_id,
        received_qty: l.received_qty,
      })),
    })
    if (created.match_status === 'MATCHED') {
      ElMessage.success(`三单匹配通过 (${created.receipt_number})，库存已自动入账`)
    } else {
      ElMessage.warning(`三单匹配存在差异 (${created.match_status})，偏差 ${created.variance_amount}，未自动入库`)
    }
    createReceiptVisible.value = false
    await Promise.all([loadPOs(), loadReceipts()])
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建收货三单匹配失败'))
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  void Promise.all([loadPOs(), loadReceipts()])
})
</script>

<style scoped>
.scx-approval-box {
  margin-top: 18px;
  padding: 14px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.scx-line-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
</style>
