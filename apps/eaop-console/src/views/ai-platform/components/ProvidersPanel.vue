<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">已注册模型供应商（{{ providers.length }}）</span>
        <span class="toolbar-desc">支持 OpenAI / OpenAI Compatible / Qwen / DeepSeek / Gemini / Claude / vLLM / Ollama / Mock</span>
      </div>
      <div class="toolbar-actions">
        <el-button size="small" @click="emit('refresh')">刷新</el-button>
        <el-button v-if="canManage" size="small" type="primary" @click="openCreateDialog">
          + 注册供应商
        </el-button>
      </div>
    </div>

    <el-table :data="providers" border stripe empty-text="当前租户尚未注册模型供应商">
      <el-table-column prop="code" label="供应商编码" width="150">
        <template #default="{ row }">
          <code class="eaop-code-pill">{{ row.code }}</code>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="名称" min-width="150" />
      <el-table-column prop="provider_type" label="协议适配器 / 支持类型" min-width="210">
        <template #default="{ row }">
          <div class="provider-type-cell">
            <el-tag size="small" effect="plain">{{ row.provider_type }}</el-tag>
            <div class="supported-badges">
              <ModelTypeBadge
                v-for="mtype in getProviderModelTypeGuidance(row.provider_type).supportedTypes"
                :key="mtype"
                :model-type="mtype"
                compact
              />
            </div>
          </div>
        </template>
      </el-table-column>
      <el-table-column prop="base_url" label="端点地址" min-width="200" show-overflow-tooltip />
      <el-table-column label="脱敏 API Key" width="170">
        <template #default="{ row }">
          <span v-if="row.active_key_masked" class="tabular-num">
            <code>{{ row.active_key_masked }}</code> (v{{ row.active_key_version }})
          </span>
          <span v-else class="muted-text">未配置 / 本地免密</span>
        </template>
      </el-table-column>
      <el-table-column label="健康状态" width="130">
        <template #default="{ row }">
          <el-tag
            size="small"
            :type="row.health_status === 'HEALTHY' ? 'success' : row.health_status === 'UNHEALTHY' ? 'danger' : 'info'"
          >
            {{ row.health_status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="运行状态" width="100">
        <template #default="{ row }">
          <el-tag size="small" :type="row.status === 'ACTIVE' ? 'success' : 'warning'">
            {{ row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="180" fixed="right">
        <template #default="{ row }">
          <el-button
            size="small"
            link
            type="primary"
            :loading="probingId === row.id"
            @click="handleProbe(row)"
          >
            探活
          </el-button>
          <el-button
            size="small"
            link
            :type="row.status === 'ACTIVE' ? 'warning' : 'success'"
            @click="handleToggleStatus(row)"
          >
            {{ row.status === 'ACTIVE' ? '停用' : '启用' }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" title="注册模型供应商" width="540px" destroy-on-close>
      <el-form :model="form" label-width="110px">
        <el-form-item label="供应商编码" required>
          <el-input v-model="form.code" placeholder="例如：openai-prod / mock-local" />
        </el-form-item>
        <el-form-item label="展示名称" required>
          <el-input v-model="form.name" placeholder="例如：集团 OpenAI 主通道" />
        </el-form-item>
        <el-form-item label="厂商适配器" required>
          <el-select v-model="form.provider_type" style="width: 100%" @change="onProviderTypeChange">
            <el-option v-for="opt in providerTypeOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
          <div class="provider-guidance-box" data-testid="provider-model-types-hint">
            <div class="provider-guidance-badges">
              <span class="guidance-label">支持模型类型：</span>
              <ModelTypeBadge
                v-for="mtype in selectedProviderGuidance.supportedTypes"
                :key="mtype"
                :model-type="mtype"
                compact
              />
            </div>
            <div class="provider-guidance-summary">{{ selectedProviderGuidance.summary }}</div>
          </div>
        </el-form-item>
        <el-form-item label="Base URL" required>
          <el-input v-model="form.base_url" placeholder="https://api.openai.com/v1 或 mock://eaop-local" />
        </el-form-item>
        <el-form-item label="初始 API Key">
          <el-input
            v-model="form.api_key"
            type="password"
            show-password
            placeholder="可选；提交后立即 MultiFernet 加密落盘，绝不明文返回"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleCreate">确认注册</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createProviderApi, healthCheckProviderApi, updateProviderStatusApi } from '@/api/aiGateway'
import { extractErrorMessage } from '@/api/client'
import { getProviderModelTypeGuidance } from '@/constants/modelTypeGuidance'
import type { GatewayProvider, GatewayProviderType } from '@/types/aiGateway'
import ModelTypeBadge from './ModelTypeBadge.vue'

defineProps<{
  providers: GatewayProvider[]
  canManage: boolean
}>()

const emit = defineEmits<{
  refresh: []
}>()

const providerTypeOptions: Array<{ value: GatewayProviderType; label: string; defaultUrl: string }> = [
  { value: 'openai', label: 'OpenAI (Native)', defaultUrl: 'https://api.openai.com/v1' },
  { value: 'openai_compatible', label: 'OpenAI Compatible', defaultUrl: 'https://api.openai.com/v1' },
  { value: 'qwen', label: '通义千问 Qwen (DashScope)', defaultUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1' },
  { value: 'deepseek', label: 'DeepSeek', defaultUrl: 'https://api.deepseek.com/v1' },
  { value: 'gemini', label: 'Google Gemini (Native)', defaultUrl: 'https://generativelanguage.googleapis.com/v1beta' },
  { value: 'claude', label: 'Anthropic Claude (Native)', defaultUrl: 'https://api.anthropic.com' },
  { value: 'vllm', label: '私有化 vLLM', defaultUrl: 'https://vllm.example.com/v1' },
  { value: 'ollama', label: 'Ollama 本地服务', defaultUrl: 'https://ollama.example.com' },
  { value: 'mock', label: '离线 Mock 测试适配器', defaultUrl: 'mock://eaop-local' },
]

const dialogVisible = ref(false)
const submitting = ref(false)
const probingId = ref<string | null>(null)

const form = reactive({
  code: '',
  name: '',
  provider_type: 'mock' as GatewayProviderType,
  base_url: 'mock://eaop-local',
  api_key: '',
})

const selectedProviderGuidance = computed(() => getProviderModelTypeGuidance(form.provider_type))

function openCreateDialog(): void {
  form.code = ''
  form.name = ''
  form.provider_type = 'mock'
  form.base_url = 'mock://eaop-local'
  form.api_key = ''
  dialogVisible.value = true
}

function onProviderTypeChange(val: GatewayProviderType): void {
  const hit = providerTypeOptions.find((x) => x.value === val)
  if (hit) form.base_url = hit.defaultUrl
}

async function handleCreate(): Promise<void> {
  if (!form.code.trim() || !form.name.trim() || !form.base_url.trim()) {
    ElMessage.warning('请填写完整的供应商编码、名称与端点地址')
    return
  }
  submitting.value = true
  try {
    await createProviderApi({
      code: form.code.trim(),
      name: form.name.trim(),
      provider_type: form.provider_type,
      base_url: form.base_url.trim(),
      api_key: form.api_key.trim() || undefined,
    })
    ElMessage.success('模型供应商已注册')
    dialogVisible.value = false
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '注册供应商失败'))
  } finally {
    submitting.value = false
  }
}

async function handleProbe(row: GatewayProvider): Promise<void> {
  probingId.value = row.id
  try {
    const res = await healthCheckProviderApi(row.id)
    if (res.healthy) {
      ElMessage.success(`探活成功 · ${res.status} (${res.latency_ms}ms)`)
    } else {
      ElMessage.warning(`探活异常 · ${res.status}: ${res.message}`)
    }
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '执行健康检查失败'))
  } finally {
    probingId.value = null
  }
}

async function handleToggleStatus(row: GatewayProvider): Promise<void> {
  const nextStatus = row.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE'
  try {
    await updateProviderStatusApi(row.id, nextStatus)
    ElMessage.success(`供应商已切换为 ${nextStatus}`)
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '切换状态失败'))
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
.muted-text {
  color: var(--eaop-text-muted);
  font-size: 12px;
}
.provider-type-cell {
  display: flex;
  flex-direction: column;
  gap: 6px;
  align-items: flex-start;
}
.supported-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.provider-guidance-box {
  margin-top: 8px;
  width: 100%;
  padding: 9px 11px;
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.55);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.provider-guidance-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.guidance-label {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}
.provider-guidance-summary {
  font-size: 12px;
  line-height: 1.45;
  color: var(--eaop-text-muted);
}
</style>
