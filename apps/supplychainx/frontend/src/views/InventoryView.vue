<template>
  <div class="scx-page">
    <div class="scx-page-header">
      <div>
        <h2 class="scx-page-title">多仓库存台账与预警</h2>
        <p class="scx-page-subtitle">实时库存余额、防超扣出入库控制（FOR UPDATE + 分布式锁）、只追加不可变流水与缺货/安全库存/呆滞预警</p>
      </div>
      <div style="display: flex; gap: 8px; flex-wrap: wrap">
        <el-button
          type="primary"
          :disabled="!auth.canWrite('scx:inventory:manage')"
          data-testid="open-movement-btn"
          @click="openMovementDialog()"
        >
          出入库 / 预占
        </el-button>
        <el-button
          plain
          :disabled="!auth.canWrite('scx:inventory:manage')"
          @click="openThresholdDialog"
        >
          安全库存阈值
        </el-button>
        <el-button
          type="warning"
          plain
          :disabled="!auth.canWrite('scx:alert:manage')"
          data-testid="scan-alerts-btn"
          @click="handleScanAlerts"
        >
          扫描库存预警
        </el-button>
      </div>
    </div>

    <div class="scx-kpi-grid">
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">仓库数量</div>
        <div class="scx-kpi-value">{{ warehouses.length }}</div>
      </div>
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">库存台账 SKU 行数</div>
        <div class="scx-kpi-value">{{ balances.length }}</div>
      </div>
      <div class="scx-kpi-card">
        <div class="scx-kpi-label">未处理预警 (OPEN)</div>
        <div class="scx-kpi-value">{{ openAlertsCount }}</div>
      </div>
    </div>

    <div class="scx-card">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="实时库存台账" name="balances">
          <div class="scx-toolbar">
            <el-input v-model="invFilters.warehouse_code" placeholder="仓库编码" clearable style="width: 150px" />
            <el-input v-model="invFilters.sku_code" placeholder="SKU 编码" clearable style="width: 150px" />
            <el-button :loading="loadingBalances" @click="loadBalances">查询</el-button>
          </div>

          <el-alert v-if="invError" type="error" :title="invError" show-icon :closable="false" style="margin-bottom: 12px" />

          <div class="scx-table-scroll">
            <el-table v-if="balances.length > 0 || loadingBalances" v-loading="loadingBalances" :data="balances" stripe border>
              <el-table-column prop="warehouse_code" label="仓库" width="120">
                <template #default="{ row }"><span class="scx-mono">{{ row.warehouse_code }}</span></template>
              </el-table-column>
              <el-table-column prop="sku_code" label="SKU" width="130">
                <template #default="{ row }"><span class="scx-mono">{{ row.sku_code }}</span></template>
              </el-table-column>
              <el-table-column prop="item_name" label="物料名称" min-width="140" />
              <el-table-column label="在手库存" width="110" align="right">
                <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.on_hand_qty, 2, 0) }}</span></template>
              </el-table-column>
              <el-table-column label="已预占" width="100" align="right">
                <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.reserved_qty, 2, 0) }}</span></template>
              </el-table-column>
              <el-table-column label="可用库存" width="110" align="right">
                <template #default="{ row }">
                  <span class="scx-mono" :style="{ color: compareDecimalStrings(row.available_qty, row.safety_stock_qty) < 0 ? '#dc2626' : '#0f172a', fontWeight: 600 }">
                    {{ formatDecimal(row.available_qty, 2, 0) }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="安全库存" width="105" align="right">
                <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.safety_stock_qty, 2, 0) }}</span></template>
              </el-table-column>
              <el-table-column label="最近异动" width="165">
                <template #default="{ row }">{{ formatDateTime(row.last_movement_at) }}</template>
              </el-table-column>
              <el-table-column label="操作" width="170" fixed="right">
                <template #default="{ row }">
                  <el-button
                    link
                    type="primary"
                    size="small"
                    :disabled="!auth.canWrite('scx:inventory:manage')"
                    @click="openMovementDialog(row)"
                  >
                    出入库
                  </el-button>
                  <el-button link type="info" size="small" @click="openLedgerDrawer(row)">不可变流水</el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="暂无库存台账记录" />
          </div>
        </el-tab-pane>

        <el-tab-pane label="库存预警中心" name="alerts">
          <div class="scx-toolbar">
            <el-select v-model="alertFilters.status" placeholder="预警状态" clearable style="width: 150px" @change="loadAlerts">
              <el-option label="OPEN" value="OPEN" />
              <el-option label="ACKNOWLEDGED" value="ACKNOWLEDGED" />
              <el-option label="RESOLVED" value="RESOLVED" />
            </el-select>
            <el-select v-model="alertFilters.alert_type" placeholder="预警类型" clearable style="width: 185px" @change="loadAlerts">
              <el-option label="缺货 (STOCKOUT)" value="STOCKOUT" />
              <el-option label="低于安全库存 (BELOW_SAFETY_STOCK)" value="BELOW_SAFETY_STOCK" />
              <el-option label="呆滞 (SLOW_MOVING)" value="SLOW_MOVING" />
            </el-select>
            <el-button :loading="loadingAlerts" @click="loadAlerts">刷新</el-button>
          </div>

          <div class="scx-table-scroll">
            <el-table v-if="alerts.length > 0 || loadingAlerts" v-loading="loadingAlerts" :data="alerts" stripe border>
              <el-table-column prop="alert_type" label="预警类型" width="175">
                <template #default="{ row }">
                  <el-tag :type="alertTagType(row.severity)" size="small">{{ row.alert_type }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="warehouse_code" label="仓库" width="110" />
              <el-table-column prop="sku_code" label="SKU" width="120" />
              <el-table-column label="当前 / 阈值" width="130">
                <template #default="{ row }">
                  <span class="scx-mono">{{ formatDecimal(row.current_qty, 2, 0) }} / {{ formatDecimal(row.threshold_qty, 2, 0) }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="status" label="状态" width="130">
                <template #default="{ row }">
                  <el-tag :type="row.status === 'RESOLVED' ? 'success' : row.status === 'ACKNOWLEDGED' ? 'warning' : 'danger'" size="small" effect="plain">
                    {{ row.status }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="message" label="预警详情" min-width="220" />
              <el-table-column label="操作" width="150" fixed="right">
                <template #default="{ row }">
                  <el-button
                    v-if="row.status === 'OPEN'"
                    link
                    type="warning"
                    size="small"
                    :disabled="!auth.canWrite('scx:alert:manage')"
                    @click="handleUpdateAlert(row, 'ACKNOWLEDGED')"
                  >
                    确认
                  </el-button>
                  <el-button
                    v-if="row.status !== 'RESOLVED'"
                    link
                    type="success"
                    size="small"
                    :disabled="!auth.canWrite('scx:alert:manage')"
                    @click="handleUpdateAlert(row, 'RESOLVED')"
                  >
                    解决
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="暂无库存预警记录" />
          </div>
        </el-tab-pane>

        <el-tab-pane label="仓库主数据" name="warehouses">
          <div class="scx-toolbar">
            <el-button
              type="primary"
              size="small"
              :disabled="!auth.canWrite('scx:inventory:manage')"
              @click="warehouseDialogVisible = true"
            >
              新增仓库
            </el-button>
            <el-button size="small" @click="loadWarehouses">刷新</el-button>
          </div>
          <el-table v-if="warehouses.length > 0" :data="warehouses" stripe border>
            <el-table-column prop="warehouse_code" label="仓库编码" width="150" />
            <el-table-column prop="name" label="仓库名称" min-width="180" />
            <el-table-column prop="region" label="大区" width="130" />
            <el-table-column prop="status" label="状态" width="110" />
            <el-table-column label="创建时间" width="170">
              <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
          <el-empty v-else description="暂无仓库主数据" />
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- Immutable Ledger Drawer (Race-Condition Guarded) -->
    <el-drawer v-model="ledgerDrawer.visible.value" :title="`不可变库存流水 — ${ledgerTitle}`" size="min(680px, 95vw)" @close="ledgerDrawer.close()">
      <el-alert
        type="info"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
        title="只追加不可变账本（Append-Only）：后端 PG16 已启用 BEFORE UPDATE OR DELETE 触发器保护，流水记录严禁篡改或删除。"
      />
      <div v-loading="ledgerDrawer.loading.value">
        <el-alert v-if="ledgerDrawer.errorMessage.value" type="error" :title="ledgerDrawer.errorMessage.value" show-icon :closable="false" />
        <el-table v-else-if="ledgerDrawer.data.value && ledgerDrawer.data.value.length > 0" :data="ledgerDrawer.data.value" size="small" border stripe>
          <el-table-column label="时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column prop="movement_type" label="动作" width="150" />
          <el-table-column label="变动量" width="100" align="right">
            <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.qty_delta, 2, 0) }}</span></template>
          </el-table-column>
          <el-table-column label="变动后余额" width="110" align="right">
            <template #default="{ row }"><span class="scx-mono">{{ formatDecimal(row.balance_after, 2, 0) }}</span></template>
          </el-table-column>
          <el-table-column prop="reference_type" label="来源类型" width="115" />
          <el-table-column prop="reference_id" label="来源单号" min-width="120" />
        </el-table>
        <el-empty v-else-if="!ledgerDrawer.loading.value" description="暂无库存流水记录" />
      </div>
    </el-drawer>

    <!-- Anti-Oversell Movement Dialog -->
    <el-dialog v-model="movementVisible" title="执行库存出入库 / 预占（防超扣保护）" width="min(480px, 94vw)">
      <el-alert
        v-if="oversellWarning"
        type="error"
        show-icon
        :closable="false"
        data-testid="anti-oversell-alert"
        style="margin-bottom: 12px"
        :title="oversellWarning"
      />
      <el-form :model="mvForm" label-position="top">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="仓库编码" required>
              <el-input v-model="mvForm.warehouse_code" placeholder="WH-SH-01" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="SKU 编码" required>
              <el-input v-model="mvForm.sku_code" placeholder="SKU-001" />
            </el-form-item>
          </el-col>
        </el-row>
        <div v-if="matchedBalance" style="font-size: 12px; color: #475569; margin-bottom: 10px">
          当前台账：在手 <strong class="scx-mono">{{ formatDecimal(matchedBalance.on_hand_qty, 2, 0) }}</strong> |
          已预占 <strong class="scx-mono">{{ formatDecimal(matchedBalance.reserved_qty, 2, 0) }}</strong> |
          可用 <strong class="scx-mono">{{ formatDecimal(matchedBalance.available_qty, 2, 0) }}</strong>
        </div>
        <el-form-item label="动作类型" required>
          <el-select v-model="mvForm.movement_type" style="width: 100%">
            <el-option label="入库 (INBOUND_RECEIPT)" value="INBOUND_RECEIPT" />
            <el-option label="出库扣减 (OUTBOUND_DEDUCT)" value="OUTBOUND_DEDUCT" />
            <el-option label="库存预占 (RESERVE)" value="RESERVE" />
            <el-option label="释放预占 (RELEASE)" value="RELEASE" />
            <el-option label="盘盈调整 (ADJUSTMENT)" value="ADJUSTMENT" />
          </el-select>
        </el-form-item>
        <el-form-item label="数量（大于 0）" required>
          <el-input v-model="mvForm.quantity" placeholder="例如 10" data-testid="mv-qty-input" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="关联单据类型">
              <el-input v-model="mvForm.reference_type" placeholder="MANUAL" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="关联单据号">
              <el-input v-model="mvForm.reference_id" placeholder="SO-2026-001" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="movementVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          :disabled="Boolean(oversellWarning)"
          data-testid="mv-submit-btn"
          @click="submitMovement"
        >
          确认执行
        </el-button>
      </template>
    </el-dialog>

    <!-- Upsert Threshold Dialog -->
    <el-dialog v-model="thresholdVisible" title="设置安全库存与期初入库" width="min(480px, 94vw)">
      <el-form :model="thForm" label-position="top">
        <el-row :gutter="12">
          <el-col :xs="24" :sm="12">
            <el-form-item label="仓库编码" required><el-input v-model="thForm.warehouse_code" placeholder="WH-SH-01" /></el-form-item>
          </el-col>
          <el-col :xs="24" :sm="12">
            <el-form-item label="SKU 编码" required><el-input v-model="thForm.sku_code" placeholder="SKU-001" /></el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="物料名称"><el-input v-model="thForm.item_name" /></el-form-item>
        <el-row :gutter="12">
          <el-col :xs="24" :sm="8">
            <el-form-item label="安全库存" required><el-input v-model="thForm.safety_stock_qty" /></el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="补货点"><el-input v-model="thForm.reorder_point_qty" /></el-form-item>
          </el-col>
          <el-col :xs="24" :sm="8">
            <el-form-item label="期初入库量"><el-input v-model="thForm.initial_inbound_qty" /></el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="thresholdVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitThreshold">保存配置</el-button>
      </template>
    </el-dialog>

    <!-- Create Warehouse Dialog -->
    <el-dialog v-model="warehouseDialogVisible" title="新增仓库主数据" width="min(420px, 94vw)">
      <el-form :model="whForm" label-position="top">
        <el-form-item label="仓库编码" required><el-input v-model="whForm.warehouse_code" placeholder="WH-SH-01" /></el-form-item>
        <el-form-item label="仓库名称" required><el-input v-model="whForm.name" placeholder="上海华东中心仓" /></el-form-item>
        <el-form-item label="大区"><el-input v-model="whForm.region" placeholder="CN-EAST" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="warehouseDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitWarehouse">创建仓库</el-button>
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
  createWarehouseApi,
  executeInventoryMovementApi,
  listAlertsApi,
  listInventoryBalancesApi,
  listInventoryLedgerApi,
  listWarehousesApi,
  scanInventoryAlertsApi,
  updateAlertStatusApi,
  upsertInventoryThresholdApi,
} from '@/api/scx'
import { extractErrorMessage } from '@/api/client'
import type {
  InventoryAlertItem,
  InventoryBalanceItem,
  InventoryLedgerItem,
  MovementType,
  WarehouseItem,
} from '@/types/scx'
import { compareDecimalStrings, formatDateTime, formatDecimal } from '@/utils/format'

const auth = useAuthStore()
const ledgerDrawer = useDrawerGuard<InventoryLedgerItem[]>()

const activeTab = ref('balances')
const warehouses = ref<WarehouseItem[]>([])
const balances = ref<InventoryBalanceItem[]>([])
const alerts = ref<InventoryAlertItem[]>([])
const loadingBalances = ref(false)
const loadingAlerts = ref(false)
const submitting = ref(false)
const invError = ref('')
const ledgerTitle = ref('')

const invFilters = reactive({ warehouse_code: '', sku_code: '' })
const alertFilters = reactive({ status: '', alert_type: '' })

const openAlertsCount = computed(() => alerts.value.filter((a) => a.status === 'OPEN').length)

function alertTagType(severity: string): 'danger' | 'warning' | 'info' {
  if (severity === 'CRITICAL') return 'danger'
  if (severity === 'WARNING') return 'warning'
  return 'info'
}

async function loadWarehouses(): Promise<void> {
  try {
    warehouses.value = await listWarehousesApi()
  } catch {
    warehouses.value = []
  }
}

async function loadBalances(): Promise<void> {
  loadingBalances.value = true
  invError.value = ''
  try {
    balances.value = await listInventoryBalancesApi({
      warehouse_code: invFilters.warehouse_code.trim() || undefined,
      sku_code: invFilters.sku_code.trim() || undefined,
    })
  } catch (err) {
    invError.value = extractErrorMessage(err, '加载库存台账失败')
  } finally {
    loadingBalances.value = false
  }
}

async function loadAlerts(): Promise<void> {
  loadingAlerts.value = true
  try {
    alerts.value = await listAlertsApi({
      status: alertFilters.status || undefined,
      alert_type: alertFilters.alert_type || undefined,
    })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载库存预警失败'))
  } finally {
    loadingAlerts.value = false
  }
}

function openLedgerDrawer(row: InventoryBalanceItem): void {
  ledgerTitle.value = `${row.warehouse_code} / ${row.sku_code}`
  void ledgerDrawer.openWith(
    (signal) =>
      listInventoryLedgerApi(
        { warehouse_code: row.warehouse_code, sku_code: row.sku_code, limit: 100 },
        signal
      ),
    (err) => extractErrorMessage(err, '加载不可变库存流水失败')
  )
}

// Anti-oversell movement dialog
const movementVisible = ref(false)
const mvForm = reactive({
  warehouse_code: '',
  sku_code: '',
  movement_type: 'INBOUND_RECEIPT' as MovementType,
  quantity: '10',
  reference_type: 'MANUAL',
  reference_id: '',
})

const matchedBalance = computed(() =>
  balances.value.find(
    (b) =>
      b.warehouse_code.toUpperCase() === mvForm.warehouse_code.trim().toUpperCase() &&
      b.sku_code.toUpperCase() === mvForm.sku_code.trim().toUpperCase()
  )
)

const oversellWarning = computed(() => {
  if (!matchedBalance.value) return ''
  const qty = mvForm.quantity.trim()
  if (!qty || compareDecimalStrings(qty, '0') <= 0) return ''
  if (mvForm.movement_type === 'OUTBOUND_DEDUCT' || mvForm.movement_type === 'RESERVE') {
    if (compareDecimalStrings(qty, matchedBalance.value.available_qty) > 0) {
      return `防超扣拦截：请求数量 ${qty} 超过当前可用库存 ${matchedBalance.value.available_qty}（后端同步启用行锁防超卖）。`
    }
  }
  if (mvForm.movement_type === 'RELEASE') {
    if (compareDecimalStrings(qty, matchedBalance.value.reserved_qty) > 0) {
      return `释放预占超限：请求释放 ${qty} 超过当前已预占数量 ${matchedBalance.value.reserved_qty}。`
    }
  }
  return ''
})

function openMovementDialog(row?: InventoryBalanceItem): void {
  mvForm.warehouse_code = row?.warehouse_code || warehouses.value[0]?.warehouse_code || 'WH-SH-01'
  mvForm.sku_code = row?.sku_code || ''
  mvForm.movement_type = row ? 'OUTBOUND_DEDUCT' : 'INBOUND_RECEIPT'
  mvForm.quantity = '1'
  mvForm.reference_type = 'MANUAL'
  mvForm.reference_id = ''
  movementVisible.value = true
}

async function submitMovement(): Promise<void> {
  if (!mvForm.warehouse_code.trim() || !mvForm.sku_code.trim() || compareDecimalStrings(mvForm.quantity, '0') <= 0) {
    ElMessage.warning('请填写合法的仓库编码、SKU 与大于 0 的数量')
    return
  }
  submitting.value = true
  try {
    await executeInventoryMovementApi({
      warehouse_code: mvForm.warehouse_code.trim(),
      sku_code: mvForm.sku_code.trim(),
      movement_type: mvForm.movement_type,
      quantity: mvForm.quantity.trim(),
      reference_type: mvForm.reference_type.trim() || 'MANUAL',
      reference_id: mvForm.reference_id.trim(),
    })
    ElMessage.success('库存异动已入账并写入不可变流水')
    movementVisible.value = false
    await loadBalances()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行库存异动失败'))
  } finally {
    submitting.value = false
  }
}

// Threshold dialog
const thresholdVisible = ref(false)
const thForm = reactive({
  warehouse_code: 'WH-SH-01',
  sku_code: '',
  item_name: '',
  safety_stock_qty: '20',
  reorder_point_qty: '30',
  initial_inbound_qty: '0',
})

function openThresholdDialog(): void {
  thForm.warehouse_code = warehouses.value[0]?.warehouse_code || 'WH-SH-01'
  thForm.sku_code = ''
  thForm.item_name = ''
  thForm.safety_stock_qty = '20'
  thForm.reorder_point_qty = '30'
  thForm.initial_inbound_qty = '0'
  thresholdVisible.value = true
}

async function submitThreshold(): Promise<void> {
  if (!thForm.warehouse_code.trim() || !thForm.sku_code.trim()) {
    ElMessage.warning('请填写仓库编码与 SKU 编码')
    return
  }
  submitting.value = true
  try {
    await upsertInventoryThresholdApi({ ...thForm })
    ElMessage.success('安全库存阈值配置已保存')
    thresholdVisible.value = false
    await loadBalances()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '保存阈值配置失败'))
  } finally {
    submitting.value = false
  }
}

// Warehouse dialog
const warehouseDialogVisible = ref(false)
const whForm = reactive({ warehouse_code: '', name: '', region: 'CN-EAST' })

async function submitWarehouse(): Promise<void> {
  if (!whForm.warehouse_code.trim() || !whForm.name.trim()) {
    ElMessage.warning('请填写仓库编码与名称')
    return
  }
  submitting.value = true
  try {
    await createWarehouseApi({ ...whForm })
    ElMessage.success('仓库创建成功')
    warehouseDialogVisible.value = false
    whForm.warehouse_code = ''
    whForm.name = ''
    await loadWarehouses()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建仓库失败'))
  } finally {
    submitting.value = false
  }
}

async function handleScanAlerts(): Promise<void> {
  submitting.value = true
  try {
    const res = await scanInventoryAlertsApi({
      warehouse_code: invFilters.warehouse_code.trim() || null,
    })
    ElMessage.success(`扫描完成：检查 ${res.scanned_balances} 条台账，新发现 ${res.new_alerts_count} 条预警`)
    activeTab.value = 'alerts'
    await loadAlerts()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '扫描库存预警失败'))
  } finally {
    submitting.value = false
  }
}

async function handleUpdateAlert(row: InventoryAlertItem, status: 'ACKNOWLEDGED' | 'RESOLVED'): Promise<void> {
  try {
    await updateAlertStatusApi(row.id, status)
    ElMessage.success(`预警状态已更新为 ${status}`)
    await loadAlerts()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新预警状态失败'))
  }
}

onMounted(() => {
  void Promise.all([loadWarehouses(), loadBalances(), loadAlerts()])
})
</script>
