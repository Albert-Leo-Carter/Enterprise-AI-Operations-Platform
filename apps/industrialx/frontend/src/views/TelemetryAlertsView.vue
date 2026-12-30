<template>
  <div class="indx-page">
    <div class="indx-page-header">
      <div>
        <h1 class="indx-page-title">工业遥测采集与异常预警</h1>
        <p class="indx-page-subtitle">
          版本化阈值/漂移规则评估、Idempotency-Key 防重传感器采集、PG16 Append-Only 不可变遥测流水与告警闭环处置。
        </p>
      </div>
      <div class="indx-toolbar" style="margin-bottom: 0">
        <el-button data-testid="open-telemetry-drawer-btn" @click="openTelemetryDrawer()">
          不可变遥测流水
        </el-button>
        <el-button
          :disabled="!auth.canWrite('indx:telemetry:rule_manage')"
          data-testid="open-create-rule-btn"
          @click="openRuleDialog"
        >
          发布阈值规则
        </el-button>
        <el-button
          type="primary"
          :disabled="!auth.canWrite('indx:telemetry:ingest')"
          data-testid="open-ingest-btn"
          @click="openIngestDialog"
        >
          采集遥测指标
        </el-button>
      </div>
    </div>

    <div class="indx-kpi-grid">
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">活跃遥测规则</div>
        <div class="indx-kpi-value">{{ rules.length }}</div>
        <div class="indx-kpi-sub"><span>版本化阈值 & 漂移规则</span></div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">未闭环异常告警 (OPEN)</div>
        <div class="indx-kpi-value" data-testid="kpi-open-alerts">{{ openAlertsCount }}</div>
        <div class="indx-kpi-sub">
          <span>已确认 {{ acknowledgedAlertsCount }}</span>
          <span>已解决 {{ resolvedAlertsCount }}</span>
        </div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">严重告警 (CRITICAL)</div>
        <div class="indx-kpi-value">{{ criticalAlertsCount }}</div>
        <div class="indx-kpi-sub"><span>命中严重阈值或高漂移</span></div>
      </div>
    </div>

    <el-alert v-if="loadError" type="error" :title="loadError" show-icon closable @close="loadError = ''" />

    <!-- Anomaly Alerts Table -->
    <section class="indx-card">
      <div class="indx-toolbar">
        <h2 class="indx-section-title" style="margin: 0; margin-right: auto">异常预警处置</h2>
        <el-select v-model="alertFilterStatus" placeholder="告警状态" clearable style="width: 150px" @change="loadAlerts">
          <el-option label="OPEN" value="OPEN" />
          <el-option label="ACKNOWLEDGED" value="ACKNOWLEDGED" />
          <el-option label="RESOLVED" value="RESOLVED" />
        </el-select>
        <el-select v-model="alertFilterSeverity" placeholder="告警级别" clearable style="width: 140px" @change="loadAlerts">
          <el-option label="CRITICAL" value="CRITICAL" />
          <el-option label="HIGH" value="HIGH" />
          <el-option label="MEDIUM" value="MEDIUM" />
          <el-option label="LOW" value="LOW" />
        </el-select>
        <el-button :loading="loadingAlerts" @click="loadAlerts">刷新告警</el-button>
      </div>

      <div class="indx-table-scroll">
        <el-table
          :data="alerts"
          v-loading="loadingAlerts"
          stripe
          border
          empty-text="暂无异常预警记录"
          data-testid="alerts-table"
        >
          <el-table-column prop="alert_number" label="告警编号" min-width="140">
            <template #default="{ row }">
              <span class="indx-mono">{{ row.alert_number }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="equipment_code" label="设备编码" min-width="125">
            <template #default="{ row }">
              <el-button link type="primary" @click="openTelemetryDrawer(row.equipment_id, row.equipment_code)">
                <span class="indx-mono">{{ row.equipment_code }}</span>
              </el-button>
            </template>
          </el-table-column>
          <el-table-column prop="metric_type" label="指标类型" width="125" />
          <el-table-column label="级别" width="105">
            <template #default="{ row }">
              <el-tag :type="severityTagType(row.severity)" size="small">{{ row.severity }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="130">
            <template #default="{ row }">
              <el-tag :type="alertStatusTagType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="实测值 / 阈值" min-width="165">
            <template #default="{ row }">
              <span class="indx-mono">
                {{ formatDecimal(row.measured_value, 4, 2) }} / {{ formatDecimal(row.threshold_value, 4, 2) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column prop="summary" label="触发摘要" min-width="220" show-overflow-tooltip />
          <el-table-column label="操作" width="160" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.status === 'OPEN'"
                link
                type="warning"
                size="small"
                :disabled="!auth.canWrite('indx:alert:manage')"
                :data-testid="`ack-alert-${row.alert_number}`"
                @click="openAlertActionDialog(row, 'acknowledge')"
              >
                确认
              </el-button>
              <el-button
                v-if="row.status !== 'RESOLVED'"
                link
                type="success"
                size="small"
                :disabled="!auth.canWrite('indx:alert:manage')"
                :data-testid="`resolve-alert-${row.alert_number}`"
                @click="openAlertActionDialog(row, 'resolve')"
              >
                闭环解决
              </el-button>
              <span v-else style="font-size: 12px; color: var(--indx-muted)">已闭环</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Versioned Telemetry Rules Table -->
    <section class="indx-card">
      <div class="indx-toolbar">
        <h2 class="indx-section-title" style="margin: 0; margin-right: auto">版本化遥测阈值与漂移规则</h2>
        <el-select v-model="ruleFilterMetric" placeholder="按指标筛选" clearable style="width: 160px" @change="loadRules">
          <el-option v-for="m in METRIC_TYPES" :key="m" :label="m" :value="m" />
        </el-select>
        <el-checkbox v-model="ruleActiveOnly" @change="loadRules">仅显示生效版本</el-checkbox>
        <el-button :loading="loadingRules" @click="loadRules">刷新规则</el-button>
      </div>

      <div class="indx-table-scroll">
        <el-table :data="rules" v-loading="loadingRules" stripe border empty-text="暂无遥测阈值规则">
          <el-table-column prop="rule_code" label="规则编码" min-width="140">
            <template #default="{ row }">
              <span class="indx-mono">{{ row.rule_code }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="rule_name" label="规则名称" min-width="170" />
          <el-table-column prop="metric_type" label="指标" width="125" />
          <el-table-column label="比较条件" min-width="170">
            <template #default="{ row }">
              <span class="indx-mono">
                {{ row.comparison_op }} 警:{{ row.warning_threshold ?? '—' }} / 严:{{ row.critical_threshold ?? '—' }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="漂移阈值" width="110">
            <template #default="{ row }">
              <span class="indx-mono">{{ row.drift_pct_threshold ? `${row.drift_pct_threshold}%` : '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="版本 / 状态" width="130">
            <template #default="{ row }">
              <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
                v{{ row.version }} · {{ row.is_active ? '生效' : '历史' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Create Telemetry Rule Dialog -->
    <el-dialog v-model="ruleDialogVisible" title="发布版本化遥测规则" width="520px" destroy-on-close>
      <el-form :model="ruleForm" label-position="top">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="规则编码（同编码自动递增版本）" required>
              <el-input v-model="ruleForm.rule_code" placeholder="TEMP-HIGH-01" data-testid="input-rule-code" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="规则名称" required>
              <el-input v-model="ruleForm.rule_name" placeholder="主轴温度过热预警" data-testid="input-rule-name" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="指标类型" required>
              <el-select v-model="ruleForm.metric_type" style="width: 100%">
                <el-option v-for="m in METRIC_TYPES" :key="m" :label="m" :value="m" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="比较算子" required>
              <el-select v-model="ruleForm.comparison_op" style="width: 100%">
                <el-option label="GT (>)" value="GT" />
                <el-option label="GTE (>=)" value="GTE" />
                <el-option label="LT (<)" value="LT" />
                <el-option label="LTE (<=)" value="LTE" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="默认严重级别" required>
              <el-select v-model="ruleForm.severity" style="width: 100%">
                <el-option label="LOW" value="LOW" />
                <el-option label="MEDIUM" value="MEDIUM" />
                <el-option label="HIGH" value="HIGH" />
                <el-option label="CRITICAL" value="CRITICAL" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item label="告警阈值">
              <el-input v-model="ruleForm.warning_threshold" placeholder="75.0" data-testid="input-rule-warn" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="严重阈值">
              <el-input v-model="ruleForm.critical_threshold" placeholder="90.0" data-testid="input-rule-crit" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="漂移百分比 (%)">
              <el-input v-model="ruleForm.drift_pct_threshold" placeholder="20.0" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="ruleDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingRule" data-testid="submit-rule-btn" @click="handleCreateRule">
          发布规则
        </el-button>
      </template>
    </el-dialog>

    <!-- Ingest Telemetry Dialog -->
    <el-dialog v-model="ingestDialogVisible" title="传感器遥测指标采集" width="520px" destroy-on-close>
      <el-form :model="ingestForm" label-position="top">
        <el-form-item label="目标设备" required>
          <el-select v-model="ingestForm.equipment_id" placeholder="选择设备" style="width: 100%" data-testid="ingest-eq-select">
            <el-option
              v-for="eq in equipmentList"
              :key="eq.id"
              :label="`${eq.equipment_code} · ${eq.equipment_name} (${eq.status})`"
              :value="eq.id"
            />
          </el-select>
        </el-form-item>
        <el-alert
          v-if="selectedIngestEquipment?.status === 'DECOMMISSIONED'"
          type="error"
          show-icon
          :closable="false"
          style="margin-bottom: 12px"
          title="所选设备已报废（DECOMMISSIONED），后端将返回 409 INDX_EQUIPMENT_DECOMMISSIONED 阻断写入。"
        />
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="指标类型" required>
              <el-select v-model="ingestForm.metric_type" style="width: 100%">
                <el-option v-for="m in METRIC_TYPES" :key="m" :label="m" :value="m" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="实测值 (Decimal)" required>
              <el-input v-model="ingestForm.metric_value" placeholder="如 95.50" data-testid="input-ingest-value" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="单位">
              <el-input v-model="ingestForm.unit" placeholder="°C / mm/s / A / %" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="基线值（可选）">
              <el-input v-model="ingestForm.baseline_value" placeholder="用于计算漂移率" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="Idempotency-Key（留空自动生成，同键异载荷返回 409）">
          <el-input v-model="ingestForm.idempotency_key" placeholder="自动携带防重幂等键" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="ingestDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingIngest" data-testid="submit-ingest-btn" @click="handleIngest">
          上报遥测
        </el-button>
      </template>
    </el-dialog>

    <!-- Alert Action Dialog -->
    <el-dialog
      v-model="alertActionDialogVisible"
      :title="alertActionType === 'acknowledge' ? '确认异常告警' : '闭环解决异常告警'"
      width="440px"
      destroy-on-close
    >
      <el-form label-position="top">
        <el-form-item label="处置备注">
          <el-input
            v-model="alertActionNotes"
            type="textarea"
            :rows="3"
            placeholder="请填写现场排查或闭环说明"
            data-testid="alert-action-notes"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="alertActionDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingAlertAction" data-testid="submit-alert-action-btn" @click="handleAlertAction">
          确认提交
        </el-button>
      </template>
    </el-dialog>

    <!-- Immutable Append-Only Telemetry Ledger Drawer (Race-Condition Guarded) -->
    <el-drawer
      v-model="telemetryDrawer.visible.value"
      :title="drawerEquipmentCode ? `不可变遥测流水 · ${drawerEquipmentCode}` : '不可变遥测流水（Append-Only）'"
      size="min(760px, 95vw)"
      @closed="telemetryDrawer.close()"
    >
      <el-alert
        type="info"
        show-icon
        :closable="false"
        style="margin-bottom: 12px"
        title="Append-Only 不可变流水：indx_telemetry_records 绑定 PG16 BEFORE UPDATE OR DELETE 触发器，严禁事后篡改或删除历史传感器数据。"
      />
      <div class="indx-toolbar">
        <el-select v-model="drawerMetricType" placeholder="全部指标" clearable style="width: 160px" @change="reloadTelemetryDrawer">
          <el-option v-for="m in METRIC_TYPES" :key="m" :label="m" :value="m" />
        </el-select>
        <el-checkbox v-model="drawerAnomalyOnly" @change="reloadTelemetryDrawer">仅看异常记录</el-checkbox>
        <el-button size="small" :loading="telemetryDrawer.loading.value" @click="reloadTelemetryDrawer">刷新流水</el-button>
      </div>

      <div v-loading="telemetryDrawer.loading.value" style="min-height: 200px">
        <el-alert v-if="telemetryDrawer.errorMessage.value" type="error" :title="telemetryDrawer.errorMessage.value" show-icon />
        <el-table
          v-else
          :data="telemetryDrawer.data.value ?? []"
          stripe
          border
          size="small"
          empty-text="暂无传感器遥测流水"
          data-testid="telemetry-ledger-table"
        >
          <el-table-column prop="equipment_code" label="设备" width="115">
            <template #default="{ row }"><span class="indx-mono">{{ row.equipment_code }}</span></template>
          </el-table-column>
          <el-table-column prop="metric_type" label="指标" width="115" />
          <el-table-column label="实测值" width="120">
            <template #default="{ row }">
              <span class="indx-mono">{{ formatDecimal(row.metric_value, 4, 2) }} {{ row.unit }}</span>
            </template>
          </el-table-column>
          <el-table-column label="漂移率" width="90">
            <template #default="{ row }">
              <span class="indx-mono">{{ row.drift_pct ? `${formatDecimal(row.drift_pct, 2, 2)}%` : '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="评估状态" width="115">
            <template #default="{ row }">
              <el-tag :type="row.anomaly_detected ? 'danger' : 'success'" size="small">
                {{ row.evaluation_status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="idempotency_key" label="幂等键" min-width="150" show-overflow-tooltip>
            <template #default="{ row }"><span class="indx-mono">{{ row.idempotency_key }}</span></template>
          </el-table-column>
          <el-table-column label="采集时间" min-width="150">
            <template #default="{ row }">{{ formatDateTime(row.recorded_at) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  acknowledgeAlertApi,
  createTelemetryRuleApi,
  ingestTelemetryApi,
  listAlertsApi,
  listEquipmentApi,
  listTelemetryRecordsApi,
  listTelemetryRulesApi,
  resolveAlertApi,
} from '@/api/indx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import { formatDateTime, formatDecimal, isValidSignedDecimalInput } from '@/utils/format'
import type {
  AlertSeverity,
  AnomalyAlert,
  ComparisonOp,
  EquipmentAsset,
  MetricType,
  TelemetryRecord,
  TelemetryRule,
} from '@/types/indx'

const METRIC_TYPES: MetricType[] = ['TEMPERATURE', 'VIBRATION', 'CURRENT', 'OEE', 'PRESSURE', 'RPM']

const auth = useAuthStore()

const equipmentList = ref<EquipmentAsset[]>([])
const rules = ref<TelemetryRule[]>([])
const alerts = ref<AnomalyAlert[]>([])
const loadingRules = ref(false)
const loadingAlerts = ref(false)
const loadError = ref('')

const alertFilterStatus = ref('')
const alertFilterSeverity = ref('')
const ruleFilterMetric = ref('')
const ruleActiveOnly = ref(true)

const telemetryDrawer = useDrawerGuard<TelemetryRecord[]>()
const drawerEquipmentId = ref<string | undefined>(undefined)
const drawerEquipmentCode = ref<string>('')
const drawerMetricType = ref<string>('')
const drawerAnomalyOnly = ref(false)

const openAlertsCount = computed(() => alerts.value.filter((a) => a.status === 'OPEN').length)
const acknowledgedAlertsCount = computed(() => alerts.value.filter((a) => a.status === 'ACKNOWLEDGED').length)
const resolvedAlertsCount = computed(() => alerts.value.filter((a) => a.status === 'RESOLVED').length)
const criticalAlertsCount = computed(() => alerts.value.filter((a) => a.severity === 'CRITICAL').length)

function severityTagType(sev: string): 'danger' | 'warning' | 'info' {
  if (sev === 'CRITICAL') return 'danger'
  if (sev === 'HIGH' || sev === 'MEDIUM') return 'warning'
  return 'info'
}

function alertStatusTagType(status: string): 'danger' | 'warning' | 'success' {
  if (status === 'OPEN') return 'danger'
  if (status === 'ACKNOWLEDGED') return 'warning'
  return 'success'
}

async function loadEquipment(): Promise<void> {
  try {
    const res = await listEquipmentApi({ limit: 200 })
    equipmentList.value = res.items
  } catch {
    // Non-blocking for alert/rule display
  }
}

async function loadRules(): Promise<void> {
  loadingRules.value = true
  try {
    const res = await listTelemetryRulesApi({
      metric_type: ruleFilterMetric.value || undefined,
      active_only: ruleActiveOnly.value,
      limit: 200,
    })
    rules.value = res.items
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载遥测规则失败')
  } finally {
    loadingRules.value = false
  }
}

async function loadAlerts(): Promise<void> {
  loadingAlerts.value = true
  try {
    const res = await listAlertsApi({
      status: alertFilterStatus.value || undefined,
      severity: alertFilterSeverity.value || undefined,
      limit: 200,
    })
    alerts.value = res.items
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载异常告警失败')
  } finally {
    loadingAlerts.value = false
  }
}

function openTelemetryDrawer(equipmentId?: string, equipmentCode = ''): void {
  drawerEquipmentId.value = equipmentId
  drawerEquipmentCode.value = equipmentCode
  reloadTelemetryDrawer()
}

function reloadTelemetryDrawer(): void {
  void telemetryDrawer.openWith(
    async (signal) => {
      const res = await listTelemetryRecordsApi(
        {
          equipment_id: drawerEquipmentId.value,
          metric_type: drawerMetricType.value || undefined,
          anomaly_only: drawerAnomalyOnly.value,
          limit: 100,
        },
        signal
      )
      return res.items
    },
    (err) => extractErrorMessage(err, '加载遥测流水失败')
  )
}

// --- Publish Telemetry Rule ---
const ruleDialogVisible = ref(false)
const submittingRule = ref(false)
const ruleForm = reactive({
  rule_code: '',
  rule_name: '',
  metric_type: 'TEMPERATURE' as MetricType,
  comparison_op: 'GT' as ComparisonOp,
  warning_threshold: '75.00',
  critical_threshold: '90.00',
  drift_pct_threshold: '',
  severity: 'HIGH' as AlertSeverity,
})

function openRuleDialog(): void {
  ruleForm.rule_code = ''
  ruleForm.rule_name = ''
  ruleForm.metric_type = 'TEMPERATURE'
  ruleForm.comparison_op = 'GT'
  ruleForm.warning_threshold = '75.00'
  ruleForm.critical_threshold = '90.00'
  ruleForm.drift_pct_threshold = ''
  ruleForm.severity = 'HIGH'
  ruleDialogVisible.value = true
}

async function handleCreateRule(): Promise<void> {
  if (!ruleForm.rule_code.trim() || !ruleForm.rule_name.trim()) {
    ElMessage.warning('请填写规则编码与规则名称')
    return
  }
  if (!ruleForm.warning_threshold.trim() && !ruleForm.critical_threshold.trim() && !ruleForm.drift_pct_threshold.trim()) {
    ElMessage.warning('告警阈值、严重阈值、漂移百分比至少填写一项')
    return
  }
  submittingRule.value = true
  try {
    const created = await createTelemetryRuleApi({
      rule_code: ruleForm.rule_code.trim(),
      rule_name: ruleForm.rule_name.trim(),
      metric_type: ruleForm.metric_type,
      comparison_op: ruleForm.comparison_op,
      warning_threshold: ruleForm.warning_threshold.trim() || null,
      critical_threshold: ruleForm.critical_threshold.trim() || null,
      drift_pct_threshold: ruleForm.drift_pct_threshold.trim() || null,
      severity: ruleForm.severity,
    })
    ElMessage.success(`规则 ${created.rule_code} v${created.version} 发布成功`)
    ruleDialogVisible.value = false
    await loadRules()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '发布遥测规则失败'))
  } finally {
    submittingRule.value = false
  }
}

// --- Ingest Telemetry ---
const ingestDialogVisible = ref(false)
const submittingIngest = ref(false)
const ingestForm = reactive({
  equipment_id: '',
  metric_type: 'TEMPERATURE' as MetricType,
  metric_value: '',
  unit: '°C',
  baseline_value: '',
  idempotency_key: '',
})

const selectedIngestEquipment = computed(() => equipmentList.value.find((e) => e.id === ingestForm.equipment_id))

function openIngestDialog(): void {
  const firstActive = equipmentList.value.find((e) => e.status !== 'DECOMMISSIONED')
  ingestForm.equipment_id = firstActive?.id || equipmentList.value[0]?.id || ''
  ingestForm.metric_type = 'TEMPERATURE'
  ingestForm.metric_value = ''
  ingestForm.unit = '°C'
  ingestForm.baseline_value = ''
  ingestForm.idempotency_key = ''
  ingestDialogVisible.value = true
}

async function handleIngest(): Promise<void> {
  if (!ingestForm.equipment_id) {
    ElMessage.warning('请选择目标设备')
    return
  }
  if (!isValidSignedDecimalInput(ingestForm.metric_value)) {
    ElMessage.warning('请输入合法的实测数值')
    return
  }
  submittingIngest.value = true
  try {
    const rec = await ingestTelemetryApi(
      {
        equipment_id: ingestForm.equipment_id,
        metric_type: ingestForm.metric_type,
        metric_value: ingestForm.metric_value.trim(),
        unit: ingestForm.unit.trim(),
        baseline_value: ingestForm.baseline_value.trim() || null,
        idempotency_key: ingestForm.idempotency_key.trim() || undefined,
      },
      ingestForm.idempotency_key.trim() || undefined
    )
    const alertCount = rec.generated_alerts?.length ?? 0
    if (rec.idempotent_replay) {
      ElMessage.info(`幂等回放（未重复写入）：评估状态 ${rec.evaluation_status}`)
    } else if (alertCount > 0) {
      ElMessage.warning(`遥测已入库并触发 ${alertCount} 条异常告警（${rec.evaluation_status}）`)
    } else {
      ElMessage.success(`遥测已入库（${rec.evaluation_status}）`)
    }
    ingestDialogVisible.value = false
    await loadAlerts()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '遥测采集失败'))
  } finally {
    submittingIngest.value = false
  }
}

// --- Alert Acknowledge / Resolve ---
const alertActionDialogVisible = ref(false)
const alertActionType = ref<'acknowledge' | 'resolve'>('acknowledge')
const alertActionTarget = ref<AnomalyAlert | null>(null)
const alertActionNotes = ref('')
const submittingAlertAction = ref(false)

function openAlertActionDialog(alert: AnomalyAlert, action: 'acknowledge' | 'resolve'): void {
  alertActionTarget.value = alert
  alertActionType.value = action
  alertActionNotes.value = ''
  alertActionDialogVisible.value = true
}

async function handleAlertAction(): Promise<void> {
  if (!alertActionTarget.value) return
  submittingAlertAction.value = true
  try {
    if (alertActionType.value === 'acknowledge') {
      await acknowledgeAlertApi(alertActionTarget.value.id, { notes: alertActionNotes.value.trim() })
      ElMessage.success(`告警 ${alertActionTarget.value.alert_number} 已确认`)
    } else {
      await resolveAlertApi(alertActionTarget.value.id, { notes: alertActionNotes.value.trim() })
      ElMessage.success(`告警 ${alertActionTarget.value.alert_number} 已闭环解决`)
    }
    alertActionDialogVisible.value = false
    await loadAlerts()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '告警状态更新失败'))
  } finally {
    submittingAlertAction.value = false
  }
}

onMounted(() => {
  void Promise.all([loadEquipment(), loadRules(), loadAlerts()])
})
</script>
