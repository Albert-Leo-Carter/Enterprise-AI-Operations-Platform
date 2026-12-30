<template>
  <div class="indx-page">
    <div class="indx-page-header">
      <div>
        <h1 class="indx-page-title">产线与设备资产台账</h1>
        <p class="indx-page-subtitle">
          维护产线主数据与工业设备健康评分；设备报废（DECOMMISSIONED）为不可逆终态，全链路阻断遥测写入与维护工单。
        </p>
      </div>
      <div class="indx-toolbar" style="margin-bottom: 0">
        <el-button
          type="default"
          :disabled="!auth.canWrite('indx:equipment:manage')"
          data-testid="open-create-line-btn"
          @click="openCreateLineDialog"
        >
          登记产线
        </el-button>
        <el-button
          type="primary"
          :disabled="!auth.canWrite('indx:equipment:manage')"
          data-testid="open-create-equipment-btn"
          @click="openCreateEquipmentDialog"
        >
          登记设备资产
        </el-button>
      </div>
    </div>

    <!-- KPI Summary (Computed strictly from real API data) -->
    <div class="indx-kpi-grid">
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">产线总数</div>
        <div class="indx-kpi-value" data-testid="kpi-line-count">{{ lines.length }}</div>
        <div class="indx-kpi-sub"><span>当前租户活跃产线</span></div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">设备资产总数</div>
        <div class="indx-kpi-value" data-testid="kpi-equipment-count">{{ equipmentList.length }}</div>
        <div class="indx-kpi-sub">
          <span>运行中 {{ runningCount }}</span>
          <span>报废 {{ decommissionedCount }}</span>
        </div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">维护 / 停机设备</div>
        <div class="indx-kpi-value">{{ maintenanceOrStoppedCount }}</div>
        <div class="indx-kpi-sub"><span>MAINTENANCE + STOPPED</span></div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">在役设备平均健康分</div>
        <div class="indx-kpi-value">{{ avgActiveHealthScore }}</div>
        <div class="indx-kpi-sub"><span>满分 100.00（不含已报废）</span></div>
      </div>
    </div>

    <el-alert
      v-if="loadError"
      type="error"
      :title="loadError"
      show-icon
      closable
      @close="loadError = ''"
    />

    <!-- Production Lines Card -->
    <section class="indx-card">
      <div class="indx-toolbar" style="justify-content: space-between">
        <h2 class="indx-section-title" style="margin: 0">产线主数据</h2>
        <el-button size="small" :loading="loadingLines" @click="loadLines">刷新产线</el-button>
      </div>
      <div class="indx-table-scroll">
        <el-table :data="lines" v-loading="loadingLines" stripe border empty-text="暂无产线数据，请先登记产线">
          <el-table-column prop="line_code" label="产线编码" min-width="130">
            <template #default="{ row }">
              <span class="indx-mono">{{ row.line_code }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="line_name" label="产线名称" min-width="180" />
          <el-table-column prop="plant_code" label="工厂编码" min-width="120" />
          <el-table-column prop="status" label="状态" width="120">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="OEE 目标" width="110">
            <template #default="{ row }">
              <span class="indx-mono">{{ formatDecimal(row.oee_target_pct, 2, 2) }}%</span>
            </template>
          </el-table-column>
          <el-table-column label="登记时间" min-width="165">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Equipment Assets Card -->
    <section class="indx-card">
      <div class="indx-toolbar">
        <el-select
          v-model="filterStatus"
          placeholder="按设备状态筛选"
          clearable
          style="width: 180px"
          @change="loadEquipment"
        >
          <el-option label="运行中 (RUNNING)" value="RUNNING" />
          <el-option label="维护中 (MAINTENANCE)" value="MAINTENANCE" />
          <el-option label="停机 (STOPPED)" value="STOPPED" />
          <el-option label="已报废 (DECOMMISSIONED)" value="DECOMMISSIONED" />
        </el-select>

        <el-select
          v-model="filterLineId"
          placeholder="按所属产线筛选"
          clearable
          style="width: 220px"
          @change="loadEquipment"
        >
          <el-option
            v-for="line in lines"
            :key="line.id"
            :label="`${line.line_code} · ${line.line_name}`"
            :value="line.id"
          />
        </el-select>

        <el-button :loading="loadingEquipment" @click="loadEquipment">刷新台账</el-button>
      </div>

      <div class="indx-table-scroll">
        <el-table
          :data="equipmentList"
          v-loading="loadingEquipment"
          stripe
          border
          empty-text="暂无设备资产记录"
          data-testid="equipment-table"
        >
          <el-table-column prop="equipment_code" label="设备编码" min-width="140">
            <template #default="{ row }">
              <span class="indx-mono">{{ row.equipment_code }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="equipment_name" label="设备名称" min-width="170" />
          <el-table-column prop="asset_type" label="设备类型" min-width="130" />
          <el-table-column label="所属产线" min-width="140">
            <template #default="{ row }">{{ lineLabel(row.line_id) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="145">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="健康评分" min-width="160">
            <template #default="{ row }">
              <div style="display: flex; align-items: center; gap: 8px">
                <el-progress
                  :percentage="healthPercent(row.health_score)"
                  :status="healthProgressStatus(row.health_score, row.status)"
                  :stroke-width="8"
                  :show-text="false"
                  style="width: 72px"
                />
                <span class="indx-mono">{{ formatDecimal(row.health_score, 2, 2) }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="210" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openEquipmentDetail(row.id)">详情</el-button>
              <el-button
                link
                type="warning"
                size="small"
                :disabled="!auth.canWrite('indx:equipment:manage') || row.status === 'DECOMMISSIONED'"
                :data-testid="`transition-btn-${row.equipment_code}`"
                @click="openTransitionDialog(row)"
              >
                {{ row.status === 'DECOMMISSIONED' ? '已报废锁定' : '状态流转' }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Create Production Line Dialog -->
    <el-dialog v-model="createLineDialogVisible" title="登记产线主数据" width="460px" destroy-on-close>
      <el-form :model="lineForm" label-position="top">
        <el-form-item label="产线编码" required>
          <el-input v-model="lineForm.line_code" placeholder="如 LINE-SMT-01" data-testid="input-line-code" />
        </el-form-item>
        <el-form-item label="产线名称" required>
          <el-input v-model="lineForm.line_name" placeholder="如 精密数控加工一线" data-testid="input-line-name" />
        </el-form-item>
        <el-form-item label="工厂编码" required>
          <el-input v-model="lineForm.plant_code" placeholder="如 PLANT-SH-01" />
        </el-form-item>
        <el-form-item label="OEE 目标 (%)" required>
          <el-input v-model="lineForm.oee_target_pct" placeholder="85.00" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createLineDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingLine" data-testid="submit-line-btn" @click="handleCreateLine">
          确认登记
        </el-button>
      </template>
    </el-dialog>

    <!-- Create Equipment Dialog -->
    <el-dialog v-model="createEqDialogVisible" title="登记设备资产" width="540px" destroy-on-close>
      <el-form :model="eqForm" label-position="top">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="设备编码" required>
              <el-input v-model="eqForm.equipment_code" placeholder="如 EQ-CNC-001" data-testid="input-eq-code" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="设备名称" required>
              <el-input v-model="eqForm.equipment_name" placeholder="如 五轴联动加工中心" data-testid="input-eq-name" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="所属产线">
              <el-select v-model="eqForm.line_id" clearable placeholder="可选" style="width: 100%">
                <el-option
                  v-for="line in lines"
                  :key="line.id"
                  :label="`${line.line_code} · ${line.line_name}`"
                  :value="line.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="设备类型" required>
              <el-input v-model="eqForm.asset_type" placeholder="CNC_MACHINE" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="初始状态">
              <el-select v-model="eqForm.status" style="width: 100%">
                <el-option label="RUNNING" value="RUNNING" />
                <el-option label="MAINTENANCE" value="MAINTENANCE" />
                <el-option label="STOPPED" value="STOPPED" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="初始健康分 (0-100)">
              <el-input v-model="eqForm.health_score" placeholder="100.00" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="制造商">
              <el-input v-model="eqForm.manufacturer" placeholder="如 Siemens / Fanuc" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="出厂序列号">
              <el-input v-model="eqForm.serial_number" placeholder="SN-2026-001" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="createEqDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingEq" data-testid="submit-eq-btn" @click="handleCreateEquipment">
          确认登记
        </el-button>
      </template>
    </el-dialog>

    <!-- State Transition Dialog with Irreversible DECOMMISSIONED Guard -->
    <el-dialog v-model="transitionDialogVisible" title="设备状态流转" width="500px" destroy-on-close>
      <template v-if="transitionTarget">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 14px">
          <el-descriptions-item label="设备编码">{{ transitionTarget.equipment_code }}</el-descriptions-item>
          <el-descriptions-item label="当前状态">
            <el-tag :type="statusTagType(transitionTarget.status)" size="small">{{ transitionTarget.status }}</el-tag>
          </el-descriptions-item>
        </el-descriptions>

        <el-form :model="transitionForm" label-position="top">
          <el-form-item label="目标状态" required>
            <el-select v-model="transitionForm.target_status" style="width: 100%" data-testid="transition-target-select">
              <el-option
                v-for="st in allowedNextStatuses(transitionTarget.status)"
                :key="st"
                :label="st === 'DECOMMISSIONED' ? 'DECOMMISSIONED（不可逆报废）' : st"
                :value="st"
              />
            </el-select>
          </el-form-item>

          <el-alert
            v-if="transitionForm.target_status === 'DECOMMISSIONED'"
            type="error"
            show-icon
            :closable="false"
            style="margin-bottom: 14px"
            data-testid="decommission-warning-alert"
            title="高风险不可逆警告：设备进入 DECOMMISSIONED 后，健康分将归零且永久禁止恢复，后端全链路阻断遥测采集、新建/提交/审批/结案维护工单（409 INDX_EQUIPMENT_DECOMMISSIONED）。"
          />

          <el-form-item v-if="transitionForm.target_status === 'DECOMMISSIONED'" label="二次确认（请输入设备编码）" required>
            <el-input
              v-model="transitionForm.confirmCode"
              :placeholder="`请输入 ${transitionTarget.equipment_code} 确认永久报废`"
              data-testid="decommission-confirm-input"
            />
          </el-form-item>

          <el-form-item v-else label="更新健康分（可选，0-100）">
            <el-input v-model="transitionForm.health_score" placeholder="留空则保持当前健康分" />
          </el-form-item>

          <el-form-item label="变更原因" required>
            <el-input
              v-model="transitionForm.reason"
              type="textarea"
              :rows="2"
              placeholder="请填写设备状态变更或报废依据"
              data-testid="transition-reason-input"
            />
          </el-form-item>
        </el-form>
      </template>
      <template #footer>
        <el-button @click="transitionDialogVisible = false">取消</el-button>
        <el-button
          :type="transitionForm.target_status === 'DECOMMISSIONED' ? 'danger' : 'primary'"
          :loading="submittingTransition"
          :disabled="isDecommissionSubmitDisabled"
          data-testid="submit-transition-btn"
          @click="handleTransition"
        >
          {{ transitionForm.target_status === 'DECOMMISSIONED' ? '确认永久报废' : '执行状态流转' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- Equipment Detail Drawer (Race-Condition Guarded) -->
    <el-drawer
      v-model="detailDrawer.visible.value"
      title="设备资产详情"
      size="min(520px, 92vw)"
      @closed="detailDrawer.close()"
    >
      <div v-loading="detailDrawer.loading.value" style="min-height: 180px">
        <el-alert v-if="detailDrawer.errorMessage.value" type="error" :title="detailDrawer.errorMessage.value" show-icon />
        <template v-else-if="detailDrawer.data.value">
          <el-alert
            v-if="detailDrawer.data.value.status === 'DECOMMISSIONED'"
            type="error"
            show-icon
            :closable="false"
            style="margin-bottom: 14px"
            data-testid="detail-decommissioned-block-banner"
            title="INDX_EQUIPMENT_DECOMMISSIONED：该设备已进入不可逆报废终态，系统已全链路阻断遥测写入与维护工单流转。"
          />
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="设备 ID">
              <span class="indx-mono">{{ detailDrawer.data.value.id }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="设备编码">{{ detailDrawer.data.value.equipment_code }}</el-descriptions-item>
            <el-descriptions-item label="设备名称">{{ detailDrawer.data.value.equipment_name }}</el-descriptions-item>
            <el-descriptions-item label="资产类型">{{ detailDrawer.data.value.asset_type }}</el-descriptions-item>
            <el-descriptions-item label="当前状态">
              <el-tag :type="statusTagType(detailDrawer.data.value.status)" size="small">
                {{ detailDrawer.data.value.status }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="健康评分">
              <span class="indx-mono">{{ formatDecimal(detailDrawer.data.value.health_score, 2, 2) }} / 100.00</span>
            </el-descriptions-item>
            <el-descriptions-item label="制造商 / 序列号">
              {{ detailDrawer.data.value.manufacturer || '—' }} / {{ detailDrawer.data.value.serial_number || '—' }}
            </el-descriptions-item>
            <el-descriptions-item label="乐观锁版本">v{{ detailDrawer.data.value.version }}</el-descriptions-item>
            <el-descriptions-item v-if="detailDrawer.data.value.decommissioned_at" label="报废时间">
              {{ formatDateTime(detailDrawer.data.value.decommissioned_at) }}
            </el-descriptions-item>
            <el-descriptions-item v-if="detailDrawer.data.value.decommission_reason" label="报废原因">
              {{ detailDrawer.data.value.decommission_reason }}
            </el-descriptions-item>
            <el-descriptions-item label="更新时间">{{ formatDateTime(detailDrawer.data.value.updated_at) }}</el-descriptions-item>
          </el-descriptions>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  createEquipmentApi,
  createProductionLineApi,
  getEquipmentApi,
  listEquipmentApi,
  listProductionLinesApi,
  transitionEquipmentApi,
} from '@/api/indx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import { formatDateTime, formatDecimal, isValidNonNegativeDecimalInput } from '@/utils/format'
import type { EquipmentAsset, EquipmentStatus, ProductionLine } from '@/types/indx'

const auth = useAuthStore()

const lines = ref<ProductionLine[]>([])
const equipmentList = ref<EquipmentAsset[]>([])
const loadingLines = ref(false)
const loadingEquipment = ref(false)
const loadError = ref('')

const filterStatus = ref<string>('')
const filterLineId = ref<string>('')

const detailDrawer = useDrawerGuard<EquipmentAsset>()

// Computed KPIs from real API data
const runningCount = computed(() => equipmentList.value.filter((e) => e.status === 'RUNNING').length)
const decommissionedCount = computed(() => equipmentList.value.filter((e) => e.status === 'DECOMMISSIONED').length)
const maintenanceOrStoppedCount = computed(
  () => equipmentList.value.filter((e) => e.status === 'MAINTENANCE' || e.status === 'STOPPED').length
)
const avgActiveHealthScore = computed(() => {
  const active = equipmentList.value.filter((e) => e.status !== 'DECOMMISSIONED')
  if (active.length === 0) return '—'
  const sum = active.reduce((acc, item) => acc + Number(item.health_score || 0), 0)
  return (sum / active.length).toFixed(2)
})

function lineLabel(lineId: string | null): string {
  if (!lineId) return '未绑定产线'
  const found = lines.value.find((l) => l.id === lineId)
  return found ? `${found.line_code} (${found.line_name})` : lineId.slice(0, 8)
}

function statusTagType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'RUNNING') return 'success'
  if (status === 'MAINTENANCE') return 'warning'
  if (status === 'DECOMMISSIONED') return 'danger'
  return 'info'
}

function healthPercent(score: string): number {
  const n = Number(score)
  if (Number.isNaN(n)) return 0
  return Math.max(0, Math.min(100, Math.round(n)))
}

function healthProgressStatus(score: string, status: string): 'success' | 'warning' | 'exception' {
  if (status === 'DECOMMISSIONED') return 'exception'
  const n = Number(score)
  if (n >= 80) return 'success'
  if (n >= 50) return 'warning'
  return 'exception'
}

function allowedNextStatuses(current: EquipmentStatus): EquipmentStatus[] {
  const all: EquipmentStatus[] = ['RUNNING', 'MAINTENANCE', 'STOPPED', 'DECOMMISSIONED']
  if (current === 'DECOMMISSIONED') return []
  return all.filter((s) => s !== current)
}

async function loadLines(): Promise<void> {
  loadingLines.value = true
  try {
    const res = await listProductionLinesApi({ limit: 200 })
    lines.value = res.items
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载产线列表失败')
  } finally {
    loadingLines.value = false
  }
}

async function loadEquipment(): Promise<void> {
  loadingEquipment.value = true
  try {
    const res = await listEquipmentApi({
      status: filterStatus.value || undefined,
      line_id: filterLineId.value || undefined,
      limit: 200,
    })
    equipmentList.value = res.items
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载设备资产台账失败')
  } finally {
    loadingEquipment.value = false
  }
}

function openEquipmentDetail(equipmentId: string): void {
  void detailDrawer.openWith(
    (signal) => getEquipmentApi(equipmentId, signal),
    (err) => extractErrorMessage(err, '加载设备详情失败')
  )
}

// --- Create Production Line ---
const createLineDialogVisible = ref(false)
const submittingLine = ref(false)
const lineForm = reactive({
  line_code: '',
  line_name: '',
  plant_code: 'PLANT-01',
  oee_target_pct: '85.00',
})

function openCreateLineDialog(): void {
  lineForm.line_code = ''
  lineForm.line_name = ''
  lineForm.plant_code = 'PLANT-01'
  lineForm.oee_target_pct = '85.00'
  createLineDialogVisible.value = true
}

async function handleCreateLine(): Promise<void> {
  if (!lineForm.line_code.trim() || !lineForm.line_name.trim()) {
    ElMessage.warning('请填写产线编码与产线名称')
    return
  }
  if (!isValidNonNegativeDecimalInput(lineForm.oee_target_pct)) {
    ElMessage.warning('OEE 目标必须为合法数字（0.00–100.00）')
    return
  }
  submittingLine.value = true
  try {
    await createProductionLineApi({
      line_code: lineForm.line_code.trim(),
      line_name: lineForm.line_name.trim(),
      plant_code: lineForm.plant_code.trim() || 'PLANT-01',
      oee_target_pct: lineForm.oee_target_pct.trim(),
    })
    ElMessage.success('产线登记成功')
    createLineDialogVisible.value = false
    await loadLines()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '产线登记失败'))
  } finally {
    submittingLine.value = false
  }
}

// --- Create Equipment ---
const createEqDialogVisible = ref(false)
const submittingEq = ref(false)
const eqForm = reactive({
  equipment_code: '',
  equipment_name: '',
  line_id: '' as string,
  asset_type: 'CNC_MACHINE',
  manufacturer: '',
  serial_number: '',
  status: 'RUNNING' as 'RUNNING' | 'MAINTENANCE' | 'STOPPED',
  health_score: '100.00',
})

function openCreateEquipmentDialog(): void {
  eqForm.equipment_code = ''
  eqForm.equipment_name = ''
  eqForm.line_id = ''
  eqForm.asset_type = 'CNC_MACHINE'
  eqForm.manufacturer = ''
  eqForm.serial_number = ''
  eqForm.status = 'RUNNING'
  eqForm.health_score = '100.00'
  createEqDialogVisible.value = true
}

async function handleCreateEquipment(): Promise<void> {
  if (!eqForm.equipment_code.trim() || !eqForm.equipment_name.trim()) {
    ElMessage.warning('请填写设备编码与设备名称')
    return
  }
  submittingEq.value = true
  try {
    await createEquipmentApi({
      equipment_code: eqForm.equipment_code.trim(),
      equipment_name: eqForm.equipment_name.trim(),
      line_id: eqForm.line_id || null,
      asset_type: eqForm.asset_type.trim() || 'CNC_MACHINE',
      manufacturer: eqForm.manufacturer.trim(),
      serial_number: eqForm.serial_number.trim(),
      status: eqForm.status,
      health_score: eqForm.health_score.trim() || '100.00',
    })
    ElMessage.success('设备资产登记成功')
    createEqDialogVisible.value = false
    await loadEquipment()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '设备资产登记失败'))
  } finally {
    submittingEq.value = false
  }
}

// --- State Transition ---
const transitionDialogVisible = ref(false)
const submittingTransition = ref(false)
const transitionTarget = ref<EquipmentAsset | null>(null)
const transitionForm = reactive({
  target_status: 'MAINTENANCE' as EquipmentStatus,
  reason: '',
  health_score: '',
  confirmCode: '',
})

const isDecommissionSubmitDisabled = computed(() => {
  if (!transitionTarget.value) return true
  if (transitionForm.target_status === 'DECOMMISSIONED') {
    return transitionForm.confirmCode.trim().toUpperCase() !== transitionTarget.value.equipment_code.toUpperCase()
  }
  return false
})

function openTransitionDialog(eq: EquipmentAsset): void {
  transitionTarget.value = eq
  const next = allowedNextStatuses(eq.status)
  transitionForm.target_status = next[0] || 'MAINTENANCE'
  transitionForm.reason = ''
  transitionForm.health_score = ''
  transitionForm.confirmCode = ''
  transitionDialogVisible.value = true
}

async function handleTransition(): Promise<void> {
  if (!transitionTarget.value) return
  if (transitionForm.target_status === 'DECOMMISSIONED') {
    try {
      await ElMessageBox.confirm(
        `确认将设备 ${transitionTarget.value.equipment_code} 永久报废（DECOMMISSIONED）？报废后不可恢复，并将全链路阻断遥测与维护工单。`,
        '不可逆设备报废二次确认',
        { type: 'error', confirmButtonText: '确认永久报废', cancelButtonText: '取消' }
      )
    } catch {
      return
    }
  }

  submittingTransition.value = true
  try {
    await transitionEquipmentApi(transitionTarget.value.id, {
      target_status: transitionForm.target_status,
      reason: transitionForm.reason.trim(),
      health_score:
        transitionForm.target_status !== 'DECOMMISSIONED' && transitionForm.health_score.trim()
          ? transitionForm.health_score.trim()
          : null,
    })
    ElMessage.success(
      transitionForm.target_status === 'DECOMMISSIONED'
        ? `设备 ${transitionTarget.value.equipment_code} 已永久报废并锁定`
        : `设备状态已流转至 ${transitionForm.target_status}`
    )
    transitionDialogVisible.value = false
    await loadEquipment()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '设备状态流转失败'))
  } finally {
    submittingTransition.value = false
  }
}

onMounted(() => {
  void Promise.all([loadLines(), loadEquipment()])
})
</script>
