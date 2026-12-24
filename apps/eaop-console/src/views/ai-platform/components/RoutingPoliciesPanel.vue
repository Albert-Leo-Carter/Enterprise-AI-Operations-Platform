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
      <el-table-column label="主模型 / 降级链" min-width="200">
        <template #default="{ row }">
          <div>主：{{ resolveModelName(row.primary_model_id) }}</div>
          <div class="sub-label">备：{{ (row.fallback_model_ids || []).map(resolveModelName).join(' → ') || '自动候选' }}</div>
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

    <el-dialog v-model="dialogVisible" title="配置模型路由策略" width="580px" destroy-on-close>
      <el-form :model="form" label-width="115px">
        <el-form-item label="策略编码" required>
          <el-input v-model="form.policy_code" placeholder="例如：finance_ha_route" />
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
          <el-input v-model="form.task_type" placeholder="可选，如 reconciliation_rca" />
        </el-form-item>
        <el-form-item label="主模型">
          <el-select v-model="form.primary_model_id" clearable style="width: 100%">
            <el-option v-for="m in models" :key="m.id" :label="`${m.model_name} (${m.model_type})`" :value="m.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="故障降级链">
          <el-select v-model="form.fallback_model_ids" multiple style="width: 100%" placeholder="选择按顺序回退的备用模型">
            <el-option v-for="m in models" :key="m.id" :label="`${m.model_name} (${m.model_type})`" :value="m.id" />
          </el-select>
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
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { upsertRoutingPolicyApi } from '@/api/aiGateway'
import { extractErrorMessage } from '@/api/client'
import type { GatewayModel, GatewayRoutingPolicy, GatewayRoutingStrategy } from '@/types/aiGateway'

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

function resolveModelName(modelId: string | null): string {
  if (!modelId) return '自动调度'
  const hit = props.models.find((m) => m.id === modelId)
  return hit ? hit.model_name : modelId.slice(0, 8)
}

function openDialog(existing?: GatewayRoutingPolicy): void {
  if (existing) {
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
    form.policy_code = ''
    form.name = ''
    form.strategy = 'PRIORITY_FALLBACK'
    form.task_type = ''
    form.primary_model_id = props.models[0]?.id ?? null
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
</style>
