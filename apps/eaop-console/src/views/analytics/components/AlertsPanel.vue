<template>
  <div class="obs-panel">
    <div class="panel-toolbar">
      <div class="toolbar-filters">
        <el-select v-model="eventFilters.severity" size="small" clearable placeholder="告警级别" style="width: 120px" @change="loadEvents">
          <el-option label="CRITICAL" value="CRITICAL" />
          <el-option label="WARNING" value="WARNING" />
          <el-option label="INFO" value="INFO" />
        </el-select>
        <el-select v-model="eventFilters.metric_type" size="small" clearable placeholder="指标类型" style="width: 190px" @change="loadEvents">
          <el-option v-for="m in METRIC_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
        </el-select>
        <el-button size="small" plain :loading="loading" @click="loadAll">刷新规则与流水</el-button>
      </div>
      <div class="toolbar-actions">
        <el-button
          size="small"
          type="warning"
          plain
          :disabled="isReadonly || !canManageAlerts"
          :loading="evaluating"
          @click="handleEvaluate"
        >
          立即评估试触发
        </el-button>
        <el-button
          size="small"
          type="primary"
          :disabled="isReadonly || !canManageAlerts"
          @click="dialogVisible = true"
        >
          新建告警规则
        </el-button>
      </div>
    </div>

    <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon :closable="false" />
    <el-alert
      v-if="lastEvalResult"
      :title="`实时评估完成：检查 ${lastEvalResult.evaluated_rules} 条启用规则，触发 ${lastEvalResult.triggered_count} 条新告警，Redis 冷却去重抑制 ${lastEvalResult.suppressed_by_cooldown} 条。`"
      type="info"
      show-icon
      closable
      @close="lastEvalResult = null"
    />

    <!-- Alert Rules Section -->
    <div class="section-block">
      <div class="section-title">阈值告警规则（{{ rules.length }} 条）</div>
      <el-table v-if="rules.length > 0" :data="rules" size="small" v-loading="loading">
        <el-table-column prop="rule_code" label="规则编码" min-width="140">
          <template #default="{ row }">
            <code class="eaop-code-pill">{{ row.rule_code }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="规则名称" min-width="150" />
        <el-table-column prop="metric_type" label="监控指标" width="175" />
        <el-table-column label="作用域" width="120">
          <template #default="{ row }">{{ row.source_module || '全部模块' }}</template>
        </el-table-column>
        <el-table-column label="阈值" width="140" align="right">
          <template #default="{ row }">
            <span class="tabular-num">{{ row.threshold_value }}{{ row.currency ? ` ${row.currency}` : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="窗口 / 冷却" width="130">
          <template #default="{ row }">
            <span class="tabular-num">{{ row.window_minutes }}m / {{ row.cooldown_seconds }}s</span>
          </template>
        </el-table-column>
        <el-table-column label="级别" width="95">
          <template #default="{ row }">
            <el-tag size="small" :type="row.severity === 'CRITICAL' ? 'danger' : row.severity === 'WARNING' ? 'warning' : 'info'">
              {{ row.severity }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="启停" width="85" fixed="right">
          <template #default="{ row }">
            <el-switch
              :model-value="row.enabled"
              :disabled="isReadonly || !canManageAlerts"
              size="small"
              @change="(val: string | number | boolean) => handleToggleRule(row, Boolean(val))"
            />
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else-if="!loading" description="当前租户尚未配置告警规则" :image-size="52" />
    </div>

    <!-- Alert Events Section -->
    <div class="section-block">
      <div class="section-title">不可变告警触发审计流水（PG16 Append-Only · {{ events.length }} 条）</div>
      <el-table v-if="events.length > 0" :data="events" size="small" v-loading="loading">
        <el-table-column label="级别" width="95">
          <template #default="{ row }">
            <el-tag size="small" :type="row.severity === 'CRITICAL' ? 'danger' : row.severity === 'WARNING' ? 'warning' : 'info'">
              {{ row.severity }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="rule_code" label="规则编码" width="145">
          <template #default="{ row }">
            <code class="eaop-code-pill">{{ row.rule_code }}</code>
          </template>
        </el-table-column>
        <el-table-column prop="metric_type" label="指标类型" width="170" />
        <el-table-column label="实测值 / 阈值" width="175">
          <template #default="{ row }">
            <span class="tabular-num">{{ row.observed_value }} / {{ row.threshold_value }} {{ row.currency || '' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="summary_redacted" label="脱敏告警摘要" min-width="220" show-overflow-tooltip />
        <el-table-column label="触发时间" width="150">
          <template #default="{ row }">
            <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-else-if="!loading" description="当前暂无告警触发记录" :image-size="52" />
    </div>

    <!-- Create Alert Rule Dialog -->
    <el-dialog v-model="dialogVisible" title="新建 M7 阈值告警规则" width="540px" destroy-on-close>
      <el-form :model="form" label-width="110px" size="small">
        <el-form-item label="规则编码" required>
          <el-input v-model="form.rule_code" placeholder="如 p95_latency_guard" />
        </el-form-item>
        <el-form-item label="规则名称" required>
          <el-input v-model="form.name" placeholder="如 模型网关 P95 延迟预警" />
        </el-form-item>
        <el-form-item label="指标类型" required>
          <el-select v-model="form.metric_type" style="width: 100%">
            <el-option v-for="m in METRIC_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标模块">
          <el-select v-model="form.source_module" clearable placeholder="留空表示全模块" style="width: 100%">
            <el-option v-for="m in MODULE_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="阈值" required>
          <el-input v-model="form.threshold_value" placeholder="如 1500 或 10.000000" />
        </el-form-item>
        <el-form-item v-if="form.metric_type === 'DAILY_COST_DECIMAL'" label="币种" required>
          <el-input v-model="form.currency" placeholder="如 USD / CNY" />
        </el-form-item>
        <el-form-item label="严重级别">
          <el-select v-model="form.severity" style="width: 100%">
            <el-option label="INFO" value="INFO" />
            <el-option label="WARNING" value="WARNING" />
            <el-option label="CRITICAL" value="CRITICAL" />
          </el-select>
        </el-form-item>
        <el-form-item label="滑动窗口 (分)">
          <el-input-number v-model="form.window_minutes" :min="1" :max="10080" />
        </el-form-item>
        <el-form-item label="冷却秒数">
          <el-input-number v-model="form.cooldown_seconds" :min="1" :max="86400" />
        </el-form-item>
        <el-form-item label="Webhook URL">
          <el-input v-model="form.webhook_url" placeholder="可选（后端强制 SSRF 防护，禁止内网/私网地址）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dialogVisible = false">取消</el-button>
        <el-button size="small" type="primary" :loading="submitting" :disabled="isReadonly" @click="handleCreateRule">
          创建规则
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  createAlertRuleApi,
  evaluateAlertsApi,
  listAlertEventsApi,
  listAlertRulesApi,
  updateAlertRuleApi,
} from '@/api/observability'
import { extractErrorMessage } from '@/api/client'
import type {
  AlertEvaluateResult,
  AlertEventRecord,
  AlertMetricType,
  AlertRuleRecord,
  AlertSeverity,
  ObsSourceModule,
} from '@/types/observability'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canManageAlerts: boolean
  targetTenantId?: string
}>()

const METRIC_OPTIONS: Array<{ label: string; value: AlertMetricType }> = [
  { label: 'P95 延迟 (ms)', value: 'LATENCY_P95_MS' },
  { label: 'P99 延迟 (ms)', value: 'LATENCY_P99_MS' },
  { label: '错误率 (%)', value: 'ERROR_RATE_PCT' },
  { label: '日精确成本 (Decimal)', value: 'DAILY_COST_DECIMAL' },
  { label: '幻觉率 (%)', value: 'HALLUCINATION_RATE_PCT' },
]

const MODULE_OPTIONS: Array<{ label: string; value: ObsSourceModule }> = [
  { label: 'M3 Model Gateway', value: 'model_gateway' },
  { label: 'M4 Agent Engine', value: 'agent_engine' },
  { label: 'M5 Orchestration', value: 'orchestration' },
  { label: 'M6 RAG Engine', value: 'rag_engine' },
  { label: 'M6 Memory', value: 'memory' },
  { label: 'M6 Tool Registry', value: 'tool_registry' },
  { label: 'M7 Observability', value: 'observability' },
]

const loading = ref(false)
const evaluating = ref(false)
const submitting = ref(false)
const errorMsg = ref('')
const dialogVisible = ref(false)
const rules = ref<AlertRuleRecord[]>([])
const events = ref<AlertEventRecord[]>([])
const lastEvalResult = ref<AlertEvaluateResult | null>(null)

const eventFilters = reactive({
  severity: '',
  metric_type: '',
})

const form = reactive<{
  rule_code: string
  name: string
  metric_type: AlertMetricType
  source_module: ObsSourceModule | ''
  threshold_value: string
  currency: string
  window_minutes: number
  severity: AlertSeverity
  cooldown_seconds: number
  webhook_url: string
}>({
  rule_code: '',
  name: '',
  metric_type: 'LATENCY_P95_MS',
  source_module: '',
  threshold_value: '1000',
  currency: 'USD',
  window_minutes: 60,
  severity: 'WARNING',
  cooldown_seconds: 300,
  webhook_url: '',
})

async function loadEvents(): Promise<void> {
  try {
    const evRes = await listAlertEventsApi({
      severity: eventFilters.severity || undefined,
      metric_type: eventFilters.metric_type || undefined,
      target_tenant_id: props.targetTenantId || undefined,
      limit: 50,
    })
    events.value = evRes.items
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, '拉取告警流水失败')
  }
}

async function loadAll(): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    const [rRes, eRes] = await Promise.all([
      listAlertRulesApi(props.targetTenantId || undefined),
      listAlertEventsApi({
        severity: eventFilters.severity || undefined,
        metric_type: eventFilters.metric_type || undefined,
        target_tenant_id: props.targetTenantId || undefined,
        limit: 50,
      }),
    ])
    rules.value = rRes.items
    events.value = eRes.items
  } catch (err) {
    errorMsg.value = extractErrorMessage(err, '加载告警规则与流水失败')
  } finally {
    loading.value = false
  }
}

async function handleCreateRule(): Promise<void> {
  if (!form.rule_code.trim() || !form.name.trim() || !form.threshold_value.trim()) {
    ElMessage.warning('请填写规则编码、名称与阈值')
    return
  }
  submitting.value = true
  try {
    await createAlertRuleApi({
      rule_code: form.rule_code.trim(),
      name: form.name.trim(),
      metric_type: form.metric_type,
      source_module: form.source_module || null,
      threshold_value: form.threshold_value.trim(),
      currency: form.metric_type === 'DAILY_COST_DECIMAL' ? form.currency.trim().toUpperCase() : null,
      window_minutes: form.window_minutes,
      severity: form.severity,
      cooldown_seconds: form.cooldown_seconds,
      webhook_url: form.webhook_url.trim() || null,
      enabled: true,
    })
    ElMessage.success('告警规则创建成功')
    dialogVisible.value = false
    form.rule_code = ''
    form.name = ''
    form.webhook_url = ''
    await loadAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建告警规则失败'))
  } finally {
    submitting.value = false
  }
}

async function handleToggleRule(rule: AlertRuleRecord, enabled: boolean): Promise<void> {
  try {
    await updateAlertRuleApi(rule.id, { enabled })
    rule.enabled = enabled
    ElMessage.success(`规则 ${rule.rule_code} 已${enabled ? '启用' : '停用'}`)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新规则状态失败'))
  }
}

async function handleEvaluate(): Promise<void> {
  evaluating.value = true
  try {
    lastEvalResult.value = await evaluateAlertsApi()
    await loadEvents()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行告警评估失败'))
  } finally {
    evaluating.value = false
  }
}

watch(
  () => props.targetTenantId,
  () => {
    void loadAll()
  }
)

onMounted(() => {
  void loadAll()
})
</script>

<style scoped>
.obs-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.toolbar-filters,
.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.section-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.section-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}
</style>
