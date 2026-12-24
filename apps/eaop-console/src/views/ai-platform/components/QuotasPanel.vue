<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">租户 / 用户 / 模型限流与预算配额（{{ quotas.length }}）</span>
        <span class="toolbar-desc">Redis 滑动窗口执行 RPM / TPM / 并发控制（前缀 <code>eaop:ai:gateway:</code>）+ 按币种日/月预算硬拦截</span>
      </div>
      <div class="toolbar-actions">
        <el-button size="small" @click="emit('refresh')">刷新</el-button>
        <el-button v-if="canManage" size="small" type="primary" @click="openDialog()">
          + 配置配额
        </el-button>
      </div>
    </div>

    <el-table :data="quotas" border stripe empty-text="尚未配置显式配额，当前执行系统默认限流规则">
      <el-table-column prop="scope_type" label="作用域" width="110">
        <template #default="{ row }">
          <el-tag size="small" effect="plain">{{ row.scope_type }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="scope_id" label="目标标识" min-width="190" show-overflow-tooltip>
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.scope_id }}</code>
        </template>
      </el-table-column>
      <el-table-column label="RPM / TPM" width="170">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.rpm_limit }} / {{ row.tpm_limit.toLocaleString() }}</span>
        </template>
      </el-table-column>
      <el-table-column label="并发 / 请求体上限" width="175">
        <template #default="{ row }">
          <span class="tabular-num">{{ row.max_concurrency }} 并发 · {{ Math.round(row.max_request_bytes / 1024) }} KB</span>
        </template>
      </el-table-column>
      <el-table-column label="日 / 月预算" min-width="180">
        <template #default="{ row }">
          <span class="tabular-num">
            日 {{ row.daily_budget_amount ?? '不限' }} / 月 {{ row.monthly_budget_amount ?? '不限' }} {{ row.budget_currency }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag size="small" :type="row.is_active ? 'success' : 'info'">
            {{ row.is_active ? '生效' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="85">
        <template #default="{ row }">
          <el-button size="small" link type="primary" @click="openDialog(row)">编辑</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" title="配置限流与预算配额" width="560px" destroy-on-close>
      <el-form :model="form" label-width="125px">
        <el-form-item label="配额作用域">
          <el-radio-group v-model="form.scope_type">
            <el-radio-button value="TENANT">TENANT (租户级)</el-radio-button>
            <el-radio-button value="USER">USER (用户级)</el-radio-button>
            <el-radio-button value="MODEL">MODEL (模型级)</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.scope_type !== 'TENANT'" label="作用域 ID" required>
          <el-input v-model="form.scope_id" placeholder="用户 UUID 或模型名称/UUID" />
        </el-form-item>
        <div class="form-row-2">
          <el-form-item label="RPM 上限">
            <el-input-number v-model="form.rpm_limit" :min="1" :max="100000" style="width: 100%" />
          </el-form-item>
          <el-form-item label="TPM 上限">
            <el-input-number v-model="form.tpm_limit" :min="100" :max="100000000" :step="10000" style="width: 100%" />
          </el-form-item>
        </div>
        <div class="form-row-2">
          <el-form-item label="最大并发数">
            <el-input-number v-model="form.max_concurrency" :min="1" :max="1000" style="width: 100%" />
          </el-form-item>
          <el-form-item label="请求体上限(B)">
            <el-input-number v-model="form.max_request_bytes" :min="1024" :max="20971520" :step="65536" style="width: 100%" />
          </el-form-item>
        </div>
        <div class="form-row-3">
          <el-form-item label="预算币种" label-width="95px">
            <el-select v-model="form.budget_currency" style="width: 100%">
              <el-option label="USD" value="USD" />
              <el-option label="CNY" value="CNY" />
              <el-option label="EUR" value="EUR" />
            </el-select>
          </el-form-item>
          <el-form-item label="日预算" label-width="70px">
            <el-input v-model="form.daily_budget_amount" placeholder="留空不限" />
          </el-form-item>
          <el-form-item label="月预算" label-width="70px">
            <el-input v-model="form.monthly_budget_amount" placeholder="留空不限" />
          </el-form-item>
        </div>
        <el-form-item label="是否生效">
          <el-switch v-model="form.is_active" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleSave">保存配额</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { upsertQuotaApi } from '@/api/aiGateway'
import { extractErrorMessage } from '@/api/client'
import type { GatewayQuota } from '@/types/aiGateway'

defineProps<{
  quotas: GatewayQuota[]
  canManage: boolean
}>()

const emit = defineEmits<{
  refresh: []
}>()

const dialogVisible = ref(false)
const submitting = ref(false)
const form = reactive({
  scope_type: 'TENANT' as 'TENANT' | 'USER' | 'MODEL',
  scope_id: '',
  rpm_limit: 600,
  tpm_limit: 1000000,
  max_concurrency: 30,
  max_request_bytes: 1048576,
  daily_budget_amount: '50.000000',
  monthly_budget_amount: '1000.000000',
  budget_currency: 'USD',
  is_active: true,
})

function openDialog(existing?: GatewayQuota): void {
  if (existing) {
    form.scope_type = existing.scope_type
    form.scope_id = existing.scope_id
    form.rpm_limit = existing.rpm_limit
    form.tpm_limit = existing.tpm_limit
    form.max_concurrency = existing.max_concurrency
    form.max_request_bytes = existing.max_request_bytes
    form.daily_budget_amount = existing.daily_budget_amount ?? ''
    form.monthly_budget_amount = existing.monthly_budget_amount ?? ''
    form.budget_currency = existing.budget_currency
    form.is_active = existing.is_active
  } else {
    form.scope_type = 'TENANT'
    form.scope_id = ''
    form.rpm_limit = 600
    form.tpm_limit = 1000000
    form.max_concurrency = 30
    form.max_request_bytes = 1048576
    form.daily_budget_amount = '50.000000'
    form.monthly_budget_amount = '1000.000000'
    form.budget_currency = 'USD'
    form.is_active = true
  }
  dialogVisible.value = true
}

async function handleSave(): Promise<void> {
  if (form.scope_type !== 'TENANT' && !form.scope_id.trim()) {
    ElMessage.warning('请填写用户或模型作用域标识')
    return
  }
  submitting.value = true
  try {
    await upsertQuotaApi({
      scope_type: form.scope_type,
      scope_id: form.scope_type === 'TENANT' ? null : form.scope_id.trim(),
      rpm_limit: form.rpm_limit,
      tpm_limit: form.tpm_limit,
      max_concurrency: form.max_concurrency,
      max_request_bytes: form.max_request_bytes,
      daily_budget_amount: form.daily_budget_amount.trim() || null,
      monthly_budget_amount: form.monthly_budget_amount.trim() || null,
      budget_currency: form.budget_currency,
      is_active: form.is_active,
    })
    ElMessage.success('限流与预算配额已更新')
    dialogVisible.value = false
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '保存配额失败'))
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
.toolbar-desc {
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
.form-row-3 {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 8px;
}
</style>
