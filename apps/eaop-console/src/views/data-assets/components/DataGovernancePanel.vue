<template>
  <div class="data-panel">
    <div class="panel-toolbar">
      <div class="toolbar-left">
        <el-button size="small" plain :loading="loading" @click="refreshAll">刷新治理数据</el-button>
      </div>
      <div class="toolbar-right">
        <el-button
          type="primary"
          size="small"
          :disabled="isReadonly || !canManage"
          @click="policyDialogVisible = true"
        >
          新建分类策略
        </el-button>
        <el-button
          type="warning"
          size="small"
          plain
          :disabled="isReadonly || !canManage"
          @click="maskRuleDialogVisible = true"
        >
          新建脱敏规则
        </el-button>
        <el-button
          type="success"
          size="small"
          plain
          :disabled="isReadonly || !canManage"
          @click="sharePolicyDialogVisible = true"
        >
          新建共享策略
        </el-button>
      </div>
    </div>

    <!-- Classification Policies -->
    <h4 class="section-heading">字段分级分类与默认脱敏策略（{{ policies.length }}）</h4>
    <el-table :data="pagedPolicies" v-loading="loading" size="small" border>
      <el-table-column prop="policy_code" label="策略编码" width="150">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.policy_code }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="策略名称" min-width="150" show-overflow-tooltip />
      <el-table-column prop="field_pattern" label="匹配字段模式" min-width="160">
        <template #default="{ row }">
          <span class="font-mono-code">{{ row.field_pattern }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="sensitivity_level" label="敏感分级" width="135">
        <template #default="{ row }">
          <el-tag size="small" :type="row.sensitivity_level === 'RESTRICTED_PII' ? 'danger' : 'warning'">
            {{ row.sensitivity_level }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="pii_tag" label="PII 标签" width="110" />
      <el-table-column prop="default_masking_strategy" label="默认脱敏策略" width="135" />
    </el-table>

    <div v-if="policies.length > pageSize" class="pagination-row">
      <el-pagination
        v-model:current-page="policyPage"
        :page-size="pageSize"
        :total="policies.length"
        layout="total, prev, pager, next"
        small
      />
    </div>

    <!-- Interactive Masking Preview & Cross-Tenant Share Access Evaluation -->
    <div class="dual-cards">
      <div class="sub-box">
        <div class="sub-box-head">
          <strong>脱敏策略实时预览（POST /masking/preview）</strong>
          <el-button size="small" type="primary" plain :loading="previewingMask" @click="runMaskingPreview">
            执行脱敏预览
          </el-button>
        </div>
        <el-input
          v-model="maskPreviewInput"
          type="textarea"
          :rows="3"
          size="small"
          placeholder='输入样例记录 JSON 数组，如 [{"phone":"13800138000","email":"alice@eaop.internal"}]'
        />
        <pre v-if="maskPreviewResult" class="result-pre">{{ JSON.stringify(maskPreviewResult, null, 2) }}</pre>
      </div>

      <div class="sub-box">
        <div class="sub-box-head">
          <strong>跨租户共享访问评估（POST /share-policies/evaluate）</strong>
          <el-button size="small" type="success" plain :loading="evaluatingShare" @click="runShareEvaluation">
            评估访问决策
          </el-button>
        </div>
        <el-form label-width="105px" size="small">
          <el-form-item label="资产全名">
            <el-input v-model="evalForm.asset_qualified_name" placeholder="如 eaop_erp.public.orders" />
          </el-form-item>
          <el-form-item label="目标租户 ID">
            <el-input v-model="evalForm.target_tenant_id" placeholder="目标租户 UUID" />
          </el-form-item>
          <el-form-item label="请求字段">
            <el-input v-model="evalForm.requested_fields_text" placeholder="逗号分隔，如 order_id,amount" />
          </el-form-item>
        </el-form>
        <el-alert
          v-if="shareEvalResult"
          :type="shareEvalResult.allowed ? 'success' : 'error'"
          show-icon
          :closable="false"
          :title="`决策：${shareEvalResult.decision} · ${shareEvalResult.reason}`"
          :description="`允许字段：[${shareEvalResult.approved_fields.join(', ')}] · 拒绝字段：[${shareEvalResult.denied_fields.join(', ')}] · 强制脱敏：${shareEvalResult.require_masking ? '是' : '否'}`"
        />
      </div>
    </div>

    <!-- Immutable Governance Audit Events -->
    <h4 class="section-heading" style="margin-top: 8px">不可变治理审计流水（Append-Only · {{ auditEvents.length }}）</h4>
    <el-table :data="pagedAudits" v-loading="loading" size="small" border>
      <el-table-column prop="event_type" label="事件类型" min-width="180" />
      <el-table-column prop="resource_type" label="资源类型" width="130" />
      <el-table-column prop="resource_id" label="资源标识" min-width="160" show-overflow-tooltip>
        <template #default="{ row }">
          <span class="font-mono-code">{{ row.resource_id }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="decision" label="决策" width="105">
        <template #default="{ row }">
          <el-tag
            size="small"
            :type="row.decision === 'ALLOW' || row.decision === 'RECORDED' ? 'success' : 'danger'"
          >
            {{ row.decision }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="trace_id" label="Trace ID" width="150" show-overflow-tooltip>
        <template #default="{ row }">
          <span class="font-mono-code">{{ row.trace_id || '—' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="时间" width="160">
        <template #default="{ row }">
          <span class="tabular-num">{{ formatDateTime(row.created_at) }}</span>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="auditEvents.length > pageSize" class="pagination-row">
      <el-pagination
        v-model:current-page="auditPage"
        :page-size="pageSize"
        :total="auditEvents.length"
        layout="total, prev, pager, next"
        small
      />
    </div>

    <!-- Create Classification Policy Dialog -->
    <el-dialog v-model="policyDialogVisible" title="新建字段分类策略" width="520px" destroy-on-close>
      <el-form label-width="115px" size="small">
        <el-form-item label="策略编码" required>
          <el-input v-model="policyForm.policy_code" placeholder="如 cls_phone_pii" />
        </el-form-item>
        <el-form-item label="策略名称" required>
          <el-input v-model="policyForm.name" placeholder="如 手机号强脱敏策略" />
        </el-form-item>
        <el-form-item label="字段正则/模式" required>
          <el-input v-model="policyForm.field_pattern" placeholder="如 .*phone.*|mobile" />
        </el-form-item>
        <el-form-item label="敏感分级">
          <el-select v-model="policyForm.sensitivity_level" style="width: 100%">
            <el-option v-for="lv in PII_LEVELS" :key="lv" :label="lv" :value="lv" />
          </el-select>
        </el-form-item>
        <el-form-item label="PII 标签">
          <el-input v-model="policyForm.pii_tag" placeholder="PHONE / EMAIL / ID_CARD / NONE" />
        </el-form-item>
        <el-form-item label="默认脱敏策略">
          <el-select v-model="policyForm.default_masking_strategy" style="width: 100%">
            <el-option v-for="st in MASK_STRATEGIES" :key="st" :label="st" :value="st" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="policyDialogVisible = false">取消</el-button>
        <el-button type="primary" size="small" :loading="submitting" @click="submitPolicy">提交</el-button>
      </template>
    </el-dialog>

    <!-- Create Masking Rule Dialog -->
    <el-dialog v-model="maskRuleDialogVisible" title="新建字段脱敏规则" width="500px" destroy-on-close>
      <el-form label-width="115px" size="small">
        <el-form-item label="规则编码" required>
          <el-input v-model="maskRuleForm.rule_code" placeholder="如 mask_phone_partial" />
        </el-form-item>
        <el-form-item label="规则名称" required>
          <el-input v-model="maskRuleForm.name" placeholder="如 手机号部分掩码" />
        </el-form-item>
        <el-form-item label="目标字段名" required>
          <el-input v-model="maskRuleForm.target_field" placeholder="如 phone" />
        </el-form-item>
        <el-form-item label="脱敏策略">
          <el-select v-model="maskRuleForm.strategy" style="width: 100%">
            <el-option v-for="st in MASK_STRATEGIES" :key="st" :label="st" :value="st" />
          </el-select>
        </el-form-item>
        <el-form-item label="豁免角色">
          <el-input v-model="maskRuleForm.exemptRolesText" placeholder="逗号分隔，如 DATA_GOVERNANCE_OFFICER" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="maskRuleDialogVisible = false">取消</el-button>
        <el-button type="primary" size="small" :loading="submitting" @click="submitMaskRule">提交</el-button>
      </template>
    </el-dialog>

    <!-- Create Cross-Tenant Share Policy Dialog -->
    <el-dialog v-model="sharePolicyDialogVisible" title="新建跨租户共享策略" width="540px" destroy-on-close>
      <el-form label-width="120px" size="small">
        <el-form-item label="策略编码" required>
          <el-input v-model="sharePolicyForm.policy_code" placeholder="如 share_orders_to_beta" />
        </el-form-item>
        <el-form-item label="资产全名" required>
          <el-input v-model="sharePolicyForm.asset_qualified_name" placeholder="如 eaop_erp.public.orders" />
        </el-form-item>
        <el-form-item label="目标租户 UUID" required>
          <el-input v-model="sharePolicyForm.target_tenant_id" placeholder="必须与当前所属租户不同" />
        </el-form-item>
        <el-form-item label="允许字段白名单" required>
          <el-input v-model="sharePolicyForm.allowedFieldsText" placeholder="逗号分隔，如 order_id,amount,currency" />
        </el-form-item>
        <el-form-item label="强制脱敏">
          <el-switch v-model="sharePolicyForm.require_masking" />
        </el-form-item>
        <el-form-item label="共享用途">
          <el-input v-model="sharePolicyForm.purpose" placeholder="如 集团跨子公司供应链协同对账" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="sharePolicyDialogVisible = false">取消</el-button>
        <el-button type="primary" size="small" :loading="submitting" @click="submitSharePolicy">提交</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { extractErrorMessage } from '@/api/client'
import {
  createClassificationPolicyApi,
  createMaskingRuleApi,
  createSharePolicyApi,
  evaluateShareAccessApi,
  listClassificationPoliciesApi,
  listGovernanceAuditEventsApi,
  previewMaskingApi,
} from '@/api/dataPlatform'
import type {
  ClassificationPolicyRecord,
  GovernanceAuditEventRecord,
  MaskStrategy,
  PIILevel,
  ShareEvaluateResult,
} from '@/types/dataPlatform'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  isReadonly: boolean
  canManage: boolean
}>()

const emit = defineEmits<{
  (e: 'summary-updated', payload: { policiesTotal: number; auditEventsTotal: number }): void
}>()

const PII_LEVELS: readonly PIILevel[] = ['PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'RESTRICTED_PII']
const MASK_STRATEGIES: readonly MaskStrategy[] = ['REDACT_PII', 'FULL_MASK', 'PARTIAL_MASK', 'HASH_SHA256']
const pageSize = 10

const loading = ref(false)
const submitting = ref(false)
const policies = ref<ClassificationPolicyRecord[]>([])
const auditEvents = ref<GovernanceAuditEventRecord[]>([])
const policyPage = ref(1)
const auditPage = ref(1)

const pagedPolicies = computed(() => {
  const start = (policyPage.value - 1) * pageSize
  return policies.value.slice(start, start + pageSize)
})

const pagedAudits = computed(() => {
  const start = (auditPage.value - 1) * pageSize
  return auditEvents.value.slice(start, start + pageSize)
})

async function refreshAll(): Promise<void> {
  loading.value = true
  try {
    const [pols, audits] = await Promise.all([
      listClassificationPoliciesApi(),
      listGovernanceAuditEventsApi(),
    ])
    policies.value = pols
    auditEvents.value = audits
    policyPage.value = 1
    auditPage.value = 1
    emit('summary-updated', {
      policiesTotal: pols.length,
      auditEventsTotal: audits.length,
    })
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载数据治理策略与审计流水失败'))
  } finally {
    loading.value = false
  }
}

// Create Classification Policy
const policyDialogVisible = ref(false)
const policyForm = reactive<{
  policy_code: string
  name: string
  field_pattern: string
  sensitivity_level: PIILevel
  pii_tag: string
  default_masking_strategy: MaskStrategy
}>({
  policy_code: '',
  name: '',
  field_pattern: '',
  sensitivity_level: 'RESTRICTED_PII',
  pii_tag: 'PHONE',
  default_masking_strategy: 'PARTIAL_MASK',
})

async function submitPolicy(): Promise<void> {
  if (props.isReadonly || !props.canManage) return
  submitting.value = true
  try {
    await createClassificationPolicyApi({
      policy_code: policyForm.policy_code.trim(),
      name: policyForm.name.trim(),
      field_pattern: policyForm.field_pattern.trim(),
      sensitivity_level: policyForm.sensitivity_level,
      pii_tag: policyForm.pii_tag.trim() || 'NONE',
      default_masking_strategy: policyForm.default_masking_strategy,
    })
    ElMessage.success('分类策略创建成功')
    policyDialogVisible.value = false
    await refreshAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建分类策略失败'))
  } finally {
    submitting.value = false
  }
}

// Create Masking Rule
const maskRuleDialogVisible = ref(false)
const maskRuleForm = reactive<{
  rule_code: string
  name: string
  target_field: string
  strategy: MaskStrategy
  exemptRolesText: string
}>({
  rule_code: '',
  name: '',
  target_field: '',
  strategy: 'PARTIAL_MASK',
  exemptRolesText: '',
})

async function submitMaskRule(): Promise<void> {
  if (props.isReadonly || !props.canManage) return
  submitting.value = true
  try {
    await createMaskingRuleApi({
      rule_code: maskRuleForm.rule_code.trim(),
      name: maskRuleForm.name.trim(),
      target_field: maskRuleForm.target_field.trim(),
      strategy: maskRuleForm.strategy,
      exempt_roles: maskRuleForm.exemptRolesText
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
    })
    ElMessage.success('脱敏规则创建成功')
    maskRuleDialogVisible.value = false
    await refreshAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建脱敏规则失败'))
  } finally {
    submitting.value = false
  }
}

// Create Share Policy
const sharePolicyDialogVisible = ref(false)
const sharePolicyForm = reactive({
  policy_code: '',
  asset_qualified_name: '',
  target_tenant_id: '',
  allowedFieldsText: '',
  require_masking: true,
  purpose: '',
})

async function submitSharePolicy(): Promise<void> {
  if (props.isReadonly || !props.canManage) return
  const fields = sharePolicyForm.allowedFieldsText
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
  if (!fields.length) {
    ElMessage.warning('请填写至少一个允许共享的字段')
    return
  }
  submitting.value = true
  try {
    await createSharePolicyApi({
      policy_code: sharePolicyForm.policy_code.trim(),
      asset_qualified_name: sharePolicyForm.asset_qualified_name.trim(),
      target_tenant_id: sharePolicyForm.target_tenant_id.trim(),
      allowed_fields: fields,
      require_masking: sharePolicyForm.require_masking,
      purpose: sharePolicyForm.purpose.trim(),
    })
    ElMessage.success('跨租户共享策略创建成功')
    sharePolicyDialogVisible.value = false
    await refreshAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建跨租户共享策略失败'))
  } finally {
    submitting.value = false
  }
}

// Masking Preview (Read-only allowed)
const previewingMask = ref(false)
const maskPreviewInput = ref('[{"phone":"13800138000","email":"ops@eaop.internal","amount":"1250.00"}]')
const maskPreviewResult = ref<Record<string, unknown>[] | null>(null)

async function runMaskingPreview(): Promise<void> {
  let records: Record<string, unknown>[]
  try {
    const parsed = JSON.parse(maskPreviewInput.value)
    if (!Array.isArray(parsed) || parsed.length === 0) {
      ElMessage.warning('请输入非空 JSON 记录数组')
      return
    }
    records = parsed as Record<string, unknown>[]
  } catch {
    ElMessage.warning('脱敏预览 JSON 格式不合法')
    return
  }
  previewingMask.value = true
  try {
    const res = await previewMaskingApi({ records })
    maskPreviewResult.value = res.records
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '脱敏预览执行失败'))
  } finally {
    previewingMask.value = false
  }
}

// Share Access Evaluation (Read-only allowed)
const evaluatingShare = ref(false)
const evalForm = reactive({
  asset_qualified_name: '',
  target_tenant_id: '',
  requested_fields_text: '',
})
const shareEvalResult = ref<ShareEvaluateResult | null>(null)

async function runShareEvaluation(): Promise<void> {
  const fields = evalForm.requested_fields_text
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
  if (!evalForm.asset_qualified_name.trim() || !evalForm.target_tenant_id.trim() || !fields.length) {
    ElMessage.warning('请完整填写资产全名、目标租户 UUID 与请求字段')
    return
  }
  evaluatingShare.value = true
  try {
    shareEvalResult.value = await evaluateShareAccessApi({
      asset_qualified_name: evalForm.asset_qualified_name.trim(),
      target_tenant_id: evalForm.target_tenant_id.trim(),
      requested_fields: fields,
    })
    await refreshAll()
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '共享访问评估失败'))
  } finally {
    evaluatingShare.value = false
  }
}

onMounted(() => {
  void refreshAll()
})

defineExpose({ refreshAll })
</script>

<style scoped>
.data-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.panel-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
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

.section-heading {
  margin: 4px 0 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}

.dual-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  gap: 14px;
  margin-top: 6px;
}

.sub-box {
  padding: 12px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.sub-box-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13px;
}

.result-pre {
  margin: 0;
  padding: 8px;
  border-radius: 6px;
  background: rgba(2, 6, 23, 0.7);
  font-size: 11px;
  max-height: 150px;
  overflow: auto;
  color: #38bdf8;
}

.pagination-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 6px;
}
</style>
