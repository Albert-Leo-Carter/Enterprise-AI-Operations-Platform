<template>
  <div class="indx-page">
    <div class="indx-page-header">
      <div>
        <h1 class="indx-page-title">AI 智能故障根因诊断</h1>
        <p class="indx-page-subtitle">
          短事务汇总设备遥测上下文后强制执行 PII 与 PLC 凭证脱敏再外呼 M3 Model Gateway；上游不可用时无缝降级至确定性工业规则引擎（DETERMINISTIC_FALLBACK）。
        </p>
      </div>
      <el-button
        type="primary"
        :disabled="!auth.canWrite('indx:ai:diagnose')"
        data-testid="open-trigger-ai-btn"
        @click="openTriggerDialog"
      >
        触发 AI 故障诊断
      </el-button>
    </div>

    <div class="indx-kpi-grid">
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">历史诊断报告</div>
        <div class="indx-kpi-value" data-testid="kpi-ai-count">{{ diagnostics.length }}</div>
        <div class="indx-kpi-sub"><span>当前租户可审计诊断记录</span></div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">Model Gateway 直出</div>
        <div class="indx-kpi-value">{{ modelGatewayCount }}</div>
        <div class="indx-kpi-sub"><span>source_mode = MODEL_GATEWAY</span></div>
      </div>
      <div class="indx-kpi-card">
        <div class="indx-kpi-label">确定性规则降级</div>
        <div class="indx-kpi-value" data-testid="kpi-fallback-count">{{ fallbackCount }}</div>
        <div class="indx-kpi-sub"><span>source_mode = DETERMINISTIC_FALLBACK</span></div>
      </div>
    </div>

    <el-alert v-if="loadError" type="error" :title="loadError" show-icon closable @close="loadError = ''" />

    <!-- Diagnostics Table -->
    <section class="indx-card">
      <div class="indx-toolbar">
        <el-select v-model="filterTargetType" placeholder="诊断对象类型" clearable style="width: 165px" @change="loadDiagnostics">
          <el-option label="EQUIPMENT" value="EQUIPMENT" />
          <el-option label="ALERT" value="ALERT" />
          <el-option label="WORK_ORDER" value="WORK_ORDER" />
        </el-select>
        <el-select v-model="filterSeverity" placeholder="风险级别" clearable style="width: 140px" @change="loadDiagnostics">
          <el-option label="CRITICAL" value="CRITICAL" />
          <el-option label="HIGH" value="HIGH" />
          <el-option label="MEDIUM" value="MEDIUM" />
          <el-option label="LOW" value="LOW" />
        </el-select>
        <el-button :loading="loading" @click="loadDiagnostics">刷新报告</el-button>
      </div>

      <div class="indx-table-scroll">
        <el-table
          :data="diagnostics"
          v-loading="loading"
          stripe
          border
          empty-text="暂无 AI 故障诊断报告"
          data-testid="ai-diagnostics-table"
        >
          <el-table-column prop="target_type" label="对象类型" width="120" />
          <el-table-column prop="diagnostic_type" label="诊断类型" min-width="165" />
          <el-table-column prop="root_cause_category" label="根因归类" min-width="180">
            <template #default="{ row }"><span class="indx-mono">{{ row.root_cause_category }}</span></template>
          </el-table-column>
          <el-table-column label="级别" width="105">
            <template #default="{ row }">
              <el-tag :type="severityTagType(row.severity)" size="small">{{ row.severity }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="置信度" width="95">
            <template #default="{ row }">
              <span class="indx-mono">{{ formatDecimal(row.confidence_score, 2, 2) }}%</span>
            </template>
          </el-table-column>
          <el-table-column label="推理来源" min-width="175">
            <template #default="{ row }">
              <el-tag
                :type="row.source_mode === 'DETERMINISTIC_FALLBACK' ? 'warning' : 'success'"
                size="small"
                :data-testid="`source-mode-tag-${row.id}`"
              >
                {{ row.source_mode === 'DETERMINISTIC_FALLBACK' ? 'DETERMINISTIC_FALLBACK 降级' : row.source_mode }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="创建时间" min-width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openReportDrawer(row)">查看报告</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>

    <!-- Trigger AI Diagnostic Dialog -->
    <el-dialog v-model="triggerDialogVisible" title="触发 AI 故障根因诊断" width="540px" destroy-on-close>
      <el-form :model="triggerForm" label-position="top">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="诊断对象类型" required>
              <el-select v-model="triggerForm.target_type" style="width: 100%" @change="triggerForm.target_id = ''">
                <el-option label="EQUIPMENT（设备）" value="EQUIPMENT" />
                <el-option label="ALERT（异常告警）" value="ALERT" />
                <el-option label="WORK_ORDER（维护工单）" value="WORK_ORDER" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="诊断模型场景" required>
              <el-select v-model="triggerForm.diagnostic_type" style="width: 100%">
                <el-option label="ROOT_CAUSE_ANALYSIS" value="ROOT_CAUSE_ANALYSIS" />
                <el-option label="VIBRATION_SPECTRUM" value="VIBRATION_SPECTRUM" />
                <el-option label="THERMAL_DRIFT" value="THERMAL_DRIFT" />
                <el-option label="OEE_LOSS_ATTRIBUTION" value="OEE_LOSS_ATTRIBUTION" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="目标对象 ID" required>
          <el-select
            v-if="targetOptions.length > 0"
            v-model="triggerForm.target_id"
            filterable
            allow-create
            placeholder="选择或输入目标 UUID"
            style="width: 100%"
            data-testid="ai-target-select"
          >
            <el-option v-for="opt in targetOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
          <el-input v-else v-model="triggerForm.target_id" placeholder="请输入目标设备/告警/工单 UUID" data-testid="ai-target-input" />
        </el-form-item>

        <el-form-item label="优先外呼 M3 Model Gateway">
          <el-switch
            v-model="triggerForm.use_model_gateway"
            active-text="启用（不可用自动降级 DETERMINISTIC_FALLBACK）"
          />
        </el-form-item>

        <el-form-item label="补充诊断上下文（敏感邮箱/手机/PLC 凭证将在出站前自动脱敏）">
          <el-input
            v-model="triggerForm.context_notes"
            type="textarea"
            :rows="3"
            placeholder="可输入现场异响、温升趋势或巡检备注"
            data-testid="ai-context-notes"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="triggerDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingTrigger" data-testid="submit-ai-diagnose-btn" @click="handleTriggerDiagnostic">
          开始诊断
        </el-button>
      </template>
    </el-dialog>

    <!-- Diagnostic Detail Drawer -->
    <el-drawer
      v-model="reportDrawer.visible.value"
      title="AI 故障根因诊断详情与脱敏证据"
      size="min(680px, 95vw)"
      @closed="reportDrawer.close()"
    >
      <template v-if="reportDrawer.data.value">
        <el-alert
          v-if="reportDrawer.data.value.source_mode === 'DETERMINISTIC_FALLBACK'"
          type="warning"
          show-icon
          :closable="false"
          style="margin-bottom: 14px"
          data-testid="drawer-fallback-banner"
          title="DETERMINISTIC_FALLBACK 降级来源：当前诊断由确定性工业规则引擎生成（M3 Model Gateway 未配置或暂不可用），保障产线故障诊断零中断。"
        />

        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="根因归类">
            <span class="indx-mono">{{ reportDrawer.data.value.root_cause_category }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="风险级别">
            <el-tag :type="severityTagType(reportDrawer.data.value.severity)" size="small">
              {{ reportDrawer.data.value.severity }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="推理来源">{{ reportDrawer.data.value.source_mode }}</el-descriptions-item>
          <el-descriptions-item label="模型 / 引擎">{{ reportDrawer.data.value.model_used }}</el-descriptions-item>
          <el-descriptions-item label="置信度">
            <span class="indx-mono">{{ formatDecimal(reportDrawer.data.value.confidence_score, 2, 2) }}%</span>
          </el-descriptions-item>
          <el-descriptions-item label="诊断时间">{{ formatDateTime(reportDrawer.data.value.created_at) }}</el-descriptions-item>
        </el-descriptions>

        <div class="indx-card" style="margin-bottom: 14px">
          <h3 class="indx-section-title">诊断结论摘要</h3>
          <p style="margin: 0; font-size: 13px; line-height: 1.6" data-testid="ai-diagnostic-summary">
            {{ reportDrawer.data.value.diagnostic_summary }}
          </p>
        </div>

        <div class="indx-card" style="margin-bottom: 14px">
          <h3 class="indx-section-title">维护处置建议</h3>
          <ul style="margin: 0; padding-left: 18px; font-size: 13px; line-height: 1.7">
            <li v-for="(rec, idx) in reportDrawer.data.value.recommendations" :key="idx">{{ rec }}</li>
          </ul>
        </div>

        <div class="indx-card">
          <h3 class="indx-section-title">脱敏出站摘要（PII / PLC 凭证已过滤）</h3>
          <div class="indx-sha-box" data-testid="ai-redacted-prompt" style="white-space: pre-wrap">
            {{ reportDrawer.data.value.redacted_prompt_summary }}
          </div>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
  createAIDiagnosticApi,
  listAIDiagnosticsApi,
  listAlertsApi,
  listEquipmentApi,
  listWorkOrdersApi,
} from '@/api/indx'
import { extractErrorMessage } from '@/api/client'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import { formatDateTime, formatDecimal } from '@/utils/format'
import type {
  AIDiagnostic,
  AnomalyAlert,
  DiagnosticTargetType,
  DiagnosticType,
  EquipmentAsset,
  MaintenanceWorkOrder,
} from '@/types/indx'

const auth = useAuthStore()

const diagnostics = ref<AIDiagnostic[]>([])
const equipmentList = ref<EquipmentAsset[]>([])
const alertList = ref<AnomalyAlert[]>([])
const workOrderList = ref<MaintenanceWorkOrder[]>([])

const loading = ref(false)
const loadError = ref('')
const filterTargetType = ref('')
const filterSeverity = ref('')

const reportDrawer = useDrawerGuard<AIDiagnostic>()

const modelGatewayCount = computed(() => diagnostics.value.filter((d) => d.source_mode === 'MODEL_GATEWAY').length)
const fallbackCount = computed(
  () => diagnostics.value.filter((d) => d.source_mode === 'DETERMINISTIC_FALLBACK').length
)

function severityTagType(sev: string): 'danger' | 'warning' | 'info' {
  if (sev === 'CRITICAL') return 'danger'
  if (sev === 'HIGH' || sev === 'MEDIUM') return 'warning'
  return 'info'
}

async function loadDiagnostics(): Promise<void> {
  loading.value = true
  try {
    const res = await listAIDiagnosticsApi({
      target_type: filterTargetType.value || undefined,
      severity: filterSeverity.value || undefined,
      limit: 200,
    })
    diagnostics.value = res.items
  } catch (err) {
    loadError.value = extractErrorMessage(err, '加载 AI 故障诊断报告失败')
  } finally {
    loading.value = false
  }
}

async function loadTargetReferences(): Promise<void> {
  const [eqRes, alertRes, woRes] = await Promise.allSettled([
    listEquipmentApi({ limit: 100 }),
    listAlertsApi({ limit: 100 }),
    listWorkOrdersApi({ limit: 100 }),
  ])
  if (eqRes.status === 'fulfilled') equipmentList.value = eqRes.value.items
  if (alertRes.status === 'fulfilled') alertList.value = alertRes.value.items
  if (woRes.status === 'fulfilled') workOrderList.value = woRes.value.items
}

function openReportDrawer(diag: AIDiagnostic): void {
  void reportDrawer.openWith(async () => diag)
}

// --- Trigger Diagnostic ---
const triggerDialogVisible = ref(false)
const submittingTrigger = ref(false)
const triggerForm = reactive({
  target_type: 'EQUIPMENT' as DiagnosticTargetType,
  target_id: '',
  diagnostic_type: 'ROOT_CAUSE_ANALYSIS' as DiagnosticType,
  use_model_gateway: true,
  context_notes: '',
})

const targetOptions = computed(() => {
  if (triggerForm.target_type === 'EQUIPMENT') {
    return equipmentList.value.map((e) => ({
      value: e.id,
      label: `${e.equipment_code} · ${e.equipment_name} (${e.status})`,
    }))
  }
  if (triggerForm.target_type === 'ALERT') {
    return alertList.value.map((a) => ({
      value: a.id,
      label: `${a.alert_number} · ${a.equipment_code} [${a.severity}]`,
    }))
  }
  return workOrderList.value.map((w) => ({
    value: w.id,
    label: `${w.work_order_number} · ${w.title} (${w.status})`,
  }))
})

function openTriggerDialog(): void {
  triggerForm.target_type = 'EQUIPMENT'
  triggerForm.target_id = equipmentList.value[0]?.id || ''
  triggerForm.diagnostic_type = 'ROOT_CAUSE_ANALYSIS'
  triggerForm.use_model_gateway = true
  triggerForm.context_notes = ''
  triggerDialogVisible.value = true
}

async function handleTriggerDiagnostic(): Promise<void> {
  if (!triggerForm.target_id.trim()) {
    ElMessage.warning('请选择或输入诊断目标 ID')
    return
  }
  submittingTrigger.value = true
  try {
    const diag = await createAIDiagnosticApi({
      target_type: triggerForm.target_type,
      target_id: triggerForm.target_id.trim(),
      diagnostic_type: triggerForm.diagnostic_type,
      use_model_gateway: triggerForm.use_model_gateway,
      context_notes: triggerForm.context_notes.trim(),
    })
    ElMessage.success(
      diag.source_mode === 'DETERMINISTIC_FALLBACK'
        ? `诊断完成（已自动降级至 DETERMINISTIC_FALLBACK）：${diag.root_cause_category}`
        : `AI 诊断完成：${diag.root_cause_category}`
    )
    triggerDialogVisible.value = false
    await loadDiagnostics()
    openReportDrawer(diag)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '触发 AI 故障诊断失败'))
  } finally {
    submittingTrigger.value = false
  }
}

onMounted(() => {
  void Promise.all([loadDiagnostics(), loadTargetReferences()])
})
</script>
