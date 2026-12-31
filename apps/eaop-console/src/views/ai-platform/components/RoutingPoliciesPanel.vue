<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">智能模型路由策略（{{ policies.length }}）</span>
        <span class="toolbar-desc">支持 8 类策略、能力过滤、故障自动切换与防重复计费退避控制</span>
      </div>
      <div class="toolbar-actions">
        <el-button size="small" @click="emit('refresh')">刷新</el-button>
        <el-button v-if="canManage" size="small" type="primary" @click="openDialog()">
          + 配置路由策略
        </el-button>
      </div>
    </div>

    <el-table :data="policies" border stripe empty-text="当前租户尚未配置自定义路由策略">
      <el-table-column prop="policy_code" label="策略编码" width="160">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.policy_code }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="策略名称" min-width="150" />
      <el-table-column prop="strategy" label="路由策略" width="165">
        <template #default="{ row }">
          <el-tag size="small" type="primary" effect="plain">{{ row.strategy }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="task_type" label="绑定任务类型" width="150">
        <template #default="{ row }">{{ row.task_type || '—' }}</template>
      </el-table-column>
      <el-table-column label="主模型 / 降级链" min-width="280">
        <template #default="{ row }">
          <div class="route-model-line">
            <span>主：{{ resolveModelName(row.primary_model_id) }}</span>
            <ModelTypeBadge
              v-if="resolveModel(row.primary_model_id)"
              :model-type="resolveModel(row.primary_model_id)?.model_type"
              compact
            />
            <el-tag
              v-if="hasPolicyTypeMismatch(row)"
              size="small"
              type="danger"
              effect="plain"
              data-testid="policy-mismatch-tag"
            >
              类型混选告警
            </el-tag>
          </div>
          <div class="sub-label route-fallback-line">
            <span>备：</span>
            <template v-if="(row.fallback_model_ids || []).length > 0">
              <span
                v-for="(fbId, idx) in row.fallback_model_ids"
                :key="fbId"
                class="fallback-chip"
              >
                <span v-if="idx > 0">→</span>
                <span>{{ resolveModelName(fbId) }}</span>
                <ModelTypeBadge
                  v-if="resolveModel(fbId)"
                  :model-type="resolveModel(fbId)?.model_type"
                  compact
                />
              </span>
            </template>
            <span v-else>自动候选</span>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="重试 / 超时" width="130">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.max_retries }} 次 / {{ row.timeout_seconds }}s</span>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag size="small" :type="row.is_active ? 'success' : 'info'">
            {{ row.is_active ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="90">
        <template #default="{ row }">
          <el-button size="small" link type="primary" @click="openDialog(row)">编辑</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" title="配置模型路由策略" width="640px" destroy-on-close>
      <el-form :model="form" label-width="115px">
        <el-form-item label="策略编码" required>
          <el-input v-model="form.policy_code" placeholder="例如：finance_ha_route / rag_rerank_route" />
        </el-form-item>
        <el-form-item label="策略名称" required>
          <el-input v-model="form.name" placeholder="例如：业财高可用主备路由" />
        </el-form-item>
        <el-form-item label="路由算法" required>
          <el-select v-model="form.strategy" style="width: 100%">
            <el-option v-for="s in strategies" :key="s.value" :label="s.label" :value="s.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="绑定任务类型">
          <el-input
            v-model="form.task_type"
            placeholder="可选，如 reconciliation_rca / kb_embedding / rag_rerank"
          />
        </el-form-item>
        <el-form-item label="目标模型类型">
          <el-radio-group v-model="targetModelType" size="small" data-testid="routing-target-type-group">
            <el-radio-button
              v-for="meta in MODEL_TYPE_LIST"
              :key="meta.type"
              :value="meta.type"
            >
              {{ meta.badgeLabel }}
            </el-radio-button>
          </el-radio-group>
          <div class="routing-type-hint" data-testid="routing-type-guidance">
            <ModelTypeBadge :model-type="targetModelType" compact />
            <span>
              仅允许选择同类型候选模型（防止将大语言模型误选进 Embedding / Rerank 路由）；当前可选 {{ matchingModels.length }} 个。
            </span>
          </div>
          <el-alert
            v-if="taskTypeHintMismatch"
            :title="taskTypeHintMismatch"
            type="warning"
            show-icon
            :closable="false"
            class="routing-alert"
          />
        </el-form-item>
        <el-form-item label="主模型">
          <el-select v-model="form.primary_model_id" clearable style="width: 100%" placeholder="选择同类型主模型">
            <el-option
              v-for="m in models"
              :key="m.id"
              :label="`${m.model_name} · ${getModelTypeMeta(m.model_type).badgeLabel}`"
              :value="m.id"
              :disabled="normalizeModelType(m.model_type) !== targetModelType"
            >
              <div class="model-option-row">
                <span>{{ m.model_name }}</span>
                <ModelTypeBadge :model-type="m.model_type" compact />
              </div>
            </el-option>
          </el-select>
        </el-form-item>
        <el-form-item label="故障降级链">
          <el-select v-model="form.fallback_model_ids" multiple style="width: 100%" placeholder="选择按顺序回退的同类型备用模型">
            <el-option
              v-for="m in models"
              :key="m.id"
              :label="`${m.model_name} · ${getModelTypeMeta(m.model_type).badgeLabel}`"
              :value="m.id"
              :disabled="normalizeModelType(m.model_type) !== targetModelType"
            >
              <div class="model-option-row">
                <span>{{ m.model_name }}</span>
                <ModelTypeBadge :model-type="m.model_type" compact />
              </div>
            </el-option>
          </el-select>
          <el-alert
            v-if="selectionMismatchWarning"
            :title="selectionMismatchWarning"
            type="error"
            show-icon
            :closable="false"
            class="routing-alert"
            data-testid="routing-mismatch-warning"
          />
        </el-form-item>
        <div class="form-row-2">
          <el-form-item label="单模型重试次数">
            <el-input-number v-model="form.max_retries" :min="0" :max="3" style="width: 100%" />
          </el-form-item>
          <el-form-item label="超时上限 (秒)">
            <el-input-number v-model="form.timeout_seconds" :min="2" :max="300" style="width: 100%" />
          </el-form-item>
        </div>
        <el-form-item label="是否启用">
          <el-switch v-model="form.is_active" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleSave">保存策略</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { upsertRoutingPolicyApi } from '@/api/aiGateway'
import { extractErrorMessage } from '@/api/client'
import {
  MODEL_TYPE_LIST,
  getModelTypeMeta,
  inferModelTypeFromTaskType,
  normalizeModelType,
} from '@/constants/modelTypeGuidance'
import type { GatewayModel, GatewayModelType, GatewayRoutingPolicy, GatewayRoutingStrategy } from '@/types/aiGateway'
import ModelTypeBadge from './ModelTypeBadge.vue'

const props = defineProps<{
  policies: GatewayRoutingPolicy[]
  models: GatewayModel[]
  canManage: boolean
}>()

const emit = defineEmits<{
  refresh: []
}>()

const strategies: Array<{ value: GatewayRoutingStrategy; label: string }> = [
  { value: 'PRIORITY_FALLBACK', label: 'PRIORITY_FALLBACK · 主备优先级故障切换' },
  { value: 'LOWEST_COST', label: 'LOWEST_COST · 最低成本路由' },
  { value: 'LOWEST_LATENCY', label: 'LOWEST_LATENCY · 最低延迟路由' },
  { value: 'AVAILABILITY', label: 'AVAILABILITY · 最高可用性优先' },
  { value: 'TASK_TYPE', label: 'TASK_TYPE · 按任务类型自动匹配' },
  { value: 'CAPABILITY', label: 'CAPABILITY · 按能力声明匹配' },
  { value: 'TENANT_POLICY', label: 'TENANT_POLICY · 租户策略绑定' },
  { value: 'EXPLICIT', label: 'EXPLICIT · 显式指定模型' },
]

const dialogVisible = ref(false)
const submitting = ref(false)
const targetModelType = ref<GatewayModelType>('CHAT')
const form = reactive({
  policy_code: '',
  name: '',
  strategy: 'PRIORITY_FALLBACK' as GatewayRoutingStrategy,
  task_type: '',
  primary_model_id: '' as string | null,
  fallback_model_ids: [] as string[],
  max_retries: 1,
  timeout_seconds: 30,
  is_active: true,
})

const matchingModels = computed(() =>
  props.models.filter((m) => normalizeModelType(m.model_type) === targetModelType.value)
)

const taskTypeHintMismatch = computed(() => {
  const inferred = inferModelTypeFromTaskType(form.task_type)
  if (!inferred || inferred === targetModelType.value) return ''
  return `任务类型「${form.task_type}」通常对应 ${getModelTypeMeta(inferred).badgeLabel}，建议切换目标模型类型避免混选。`
})

const selectionMismatchWarning = computed(() => {
  const invalidNames: string[] = []
  const primary = resolveModel(form.primary_model_id)
  if (primary && normalizeModelType(primary.model_type) !== targetModelType.value) {
    invalidNames.push(`主模型 ${primary.model_name} (${getModelTypeMeta(primary.model_type).badgeLabel})`)
  }
  for (const fbId of form.fallback_model_ids) {
    const fb = resolveModel(fbId)
    if (fb && normalizeModelType(fb.model_type) !== targetModelType.value) {
      invalidNames.push(`备用模型 ${fb.model_name} (${getModelTypeMeta(fb.model_type).badgeLabel})`)
    }
  }
  if (invalidNames.length === 0) return ''
  return `防混选告警：以下已选模型与目标类型「${getModelTypeMeta(targetModelType.value).badgeLabel}」不一致，请重新选择：${invalidNames.join('、')}`
})

watch(
  () => form.task_type,
  (nextTask) => {
    const inferred = inferModelTypeFromTaskType(nextTask)
    if (inferred && !form.primary_model_id && form.fallback_model_ids.length === 0) {
      targetModelType.value = inferred
    }
  }
)

function resolveModel(modelId: string | null): GatewayModel | null {
  if (!modelId) return null
  return props.models.find((m) => m.id === modelId) ?? null
}

function resolveModelName(modelId: string | null): string {
  if (!modelId) return '自动调度'
  const hit = resolveModel(modelId)
  return hit ? hit.model_name : modelId.slice(0, 8)
}

function hasPolicyTypeMismatch(policy: GatewayRoutingPolicy): boolean {
  const primary = resolveModel(policy.primary_model_id)
  const inferred = inferModelTypeFromTaskType(policy.task_type)
  const expectedType = primary ? normalizeModelType(primary.model_type) : inferred
  if (!expectedType) return false
  if (primary && inferred && normalizeModelType(primary.model_type) !== inferred) return true
  return (policy.fallback_model_ids || []).some((id) => {
    const fb = resolveModel(id)
    return fb ? normalizeModelType(fb.model_type) !== expectedType : false
  })
}

function openDialog(existing?: GatewayRoutingPolicy): void {
  if (existing) {
    const existingPrimary = resolveModel(existing.primary_model_id)
    targetModelType.value = existingPrimary
      ? normalizeModelType(existingPrimary.model_type)
      : inferModelTypeFromTaskType(existing.task_type) ?? 'CHAT'
    form.policy_code = existing.policy_code
    form.name = existing.name
    form.strategy = existing.strategy
    form.task_type = existing.task_type || ''
    form.primary_model_id = existing.primary_model_id
    form.fallback_model_ids = [...(existing.fallback_model_ids || [])]
    form.max_retries = existing.max_retries
    form.timeout_seconds = existing.timeout_seconds
    form.is_active = existing.is_active
  } else {
    targetModelType.value = 'CHAT'
    const firstChat = props.models.find((m) => normalizeModelType(m.model_type) === 'CHAT')
    form.policy_code = ''
    form.name = ''
    form.strategy = 'PRIORITY_FALLBACK'
    form.task_type = ''
    form.primary_model_id = firstChat?.id ?? null
    form.fallback_model_ids = []
    form.max_retries = 1
    form.timeout_seconds = 30
    form.is_active = true
  }
  dialogVisible.value = true
}

async function handleSave(): Promise<void> {
  if (!form.policy_code.trim() || !form.name.trim()) {
    ElMessage.warning('请填写策略编码和策略名称')
    return
  }
  if (selectionMismatchWarning.value) {
    ElMessage.error(selectionMismatchWarning.value)
    return
  }
  submitting.value = true
  try {
    await upsertRoutingPolicyApi({
      policy_code: form.policy_code.trim(),
      name: form.name.trim(),
      strategy: form.strategy,
      task_type: form.task_type.trim() || null,
      required_capabilities: [],
      primary_model_id: form.primary_model_id || null,
      fallback_model_ids: form.fallback_model_ids,
      max_retries: form.max_retries,
      timeout_seconds: form.timeout_seconds,
      is_active: form.is_active,
    })
    ElMessage.success('模型路由策略已保存')
    dialogVisible.value = false
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '保存路由策略失败'))
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.panel-wrap {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.toolbar-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.toolbar-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--eaop-text-primary);
}
.toolbar-desc,
.sub-label {
  font-size: 12px;
  color: var(--eaop-text-muted);
}
.toolbar-actions {
  display: flex;
  gap: 8px;
}
.form-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.route-model-line,
.route-fallback-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.route-fallback-line {
  margin-top: 4px;
}
.fallback-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.routing-type-hint {
  margin-top: 8px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12px;
  color: var(--eaop-text-muted);
}
.routing-alert {
  margin-top: 8px;
  width: 100%;
}
.model-option-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  width: 100%;
}
</style>
