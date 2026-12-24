<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">模型注册中心（{{ models.length }}）</span>
        <span class="toolbar-desc">显式声明 7 类模型能力边界、上下文窗口、限流阈值与 Decimal(18,6) 多币种版本化单价</span>
      </div>
      <div class="toolbar-actions">
        <el-button size="small" @click="emit('refresh')">刷新</el-button>
        <el-button v-if="canManage" size="small" type="primary" :disabled="providers.length === 0" @click="openCreateDialog">
          + 注册模型
        </el-button>
      </div>
    </div>

    <el-table :data="models" border stripe empty-text="尚未注册模型；请先注册供应商后再添加模型">
      <el-table-column prop="model_name" label="模型名称" min-width="160">
        <template #default="{ row }">
          <div>
            <code class="eaop-code-pill">{{ row.model_name }}</code>
            <div class="sub-label">{{ row.display_name }} · {{ row.provider_code || row.protocol }}</div>
          </div>
        </template>
      </el-table-column>
      <el-table-column prop="model_type" label="类型" width="105">
        <template #default="{ row }">
          <el-tag size="small" effect="plain">{{ row.model_type }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="能力矩阵" min-width="210">
        <template #default="{ row }">
          <div class="cap-tags">
            <el-tag v-for="cap in enabledCapabilities(row)" :key="cap" size="small" type="info" effect="plain">
              {{ cap }}
            </el-tag>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="单价 (每 1M Token)" min-width="180">
        <template #default="{ row }">
          <div class="tabular-num price-cell">
            <span>{{ row.pricing_config?.currency || 'USD' }} v{{ row.pricing_config?.version || 1 }}</span>
            <span class="sub-label">
              入 {{ row.pricing_config?.input_price_per_1m || '0' }} / 出 {{ row.pricing_config?.output_price_per_1m || '0' }}
            </span>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="上下文 / 限流" width="165">
        <template #default="{ row }">
          <div class="tabular-num sub-label">
            <div>Ctx {{ row.context_window.toLocaleString() }}</div>
            <div>RPM {{ row.rpm_limit }} · 并发 {{ row.max_concurrency }}</div>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="健康 / 延迟" width="125">
        <template #default="{ row }">
          <el-tag
            size="small"
            :type="row.health_status === 'HEALTHY' ? 'success' : row.health_status === 'UNHEALTHY' ? 'danger' : 'info'"
          >
            {{ row.health_status }}
          </el-tag>
          <div class="sub-label tabular-num">{{ row.avg_latency_ms }} ms</div>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button size="small" link type="primary" @click="openPricingDrawer(row)">价格版本</el-button>
          <el-button
            v-if="canManage"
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

    <!-- Register Model Dialog -->
    <el-dialog v-model="dialogVisible" title="注册新模型" width="640px" destroy-on-close>
      <el-form :model="form" label-width="130px">
        <el-form-item label="所属供应商" required>
          <el-select v-model="form.provider_id" style="width: 100%">
            <el-option v-for="p in providers" :key="p.id" :label="`${p.name} (${p.code})`" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="模型标识" required>
          <el-input v-model="form.model_name" placeholder="例如：mock-gpt-4o / qwen-max / deepseek-chat" />
        </el-form-item>
        <el-form-item label="展示名称" required>
          <el-input v-model="form.display_name" placeholder="例如：GPT-4o 集团标准版" />
        </el-form-item>
        <el-form-item label="模型类型" required>
          <el-radio-group v-model="form.model_type">
            <el-radio-button value="CHAT">CHAT</el-radio-button>
            <el-radio-button value="EMBEDDING">EMBEDDING</el-radio-button>
            <el-radio-button value="RERANK">RERANK</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="能力声明">
          <div class="cap-checks">
            <el-checkbox v-model="form.capabilities.chat">Chat</el-checkbox>
            <el-checkbox v-model="form.capabilities.streaming">Streaming</el-checkbox>
            <el-checkbox v-model="form.capabilities.embedding">Embedding</el-checkbox>
            <el-checkbox v-model="form.capabilities.reranking">Reranking</el-checkbox>
            <el-checkbox v-model="form.capabilities.vision">Vision</el-checkbox>
            <el-checkbox v-model="form.capabilities.tool_calling">Tool Calling</el-checkbox>
            <el-checkbox v-model="form.capabilities.structured_output">Structured Output</el-checkbox>
          </div>
        </el-form-item>
        <div class="form-row-2">
          <el-form-item label="计费币种">
            <el-select v-model="form.currency" style="width: 100%">
              <el-option label="USD (美元)" value="USD" />
              <el-option label="CNY (人民币)" value="CNY" />
              <el-option label="EUR (欧元)" value="EUR" />
            </el-select>
          </el-form-item>
          <el-form-item label="上下文窗口">
            <el-input-number v-model="form.context_window" :min="1024" :max="2000000" :step="4096" style="width: 100%" />
          </el-form-item>
        </div>
        <div class="form-row-3">
          <el-form-item label="输入单价/1M" label-width="100px">
            <el-input v-model="form.input_price_per_1m" placeholder="2.500000" />
          </el-form-item>
          <el-form-item label="输出单价/1M" label-width="100px">
            <el-input v-model="form.output_price_per_1m" placeholder="10.000000" />
          </el-form-item>
          <el-form-item label="缓存单价/1M" label-width="100px">
            <el-input v-model="form.cached_input_price_per_1m" placeholder="1.250000" />
          </el-form-item>
        </div>
        <div class="form-row-3">
          <el-form-item label="RPM 上限" label-width="100px">
            <el-input-number v-model="form.rpm_limit" :min="1" :max="100000" style="width: 100%" />
          </el-form-item>
          <el-form-item label="TPM 上限" label-width="100px">
            <el-input-number v-model="form.tpm_limit" :min="1000" :max="50000000" :step="10000" style="width: 100%" />
          </el-form-item>
          <el-form-item label="最大并发" label-width="100px">
            <el-input-number v-model="form.max_concurrency" :min="1" :max="500" style="width: 100%" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleCreate">确认注册</el-button>
      </template>
    </el-dialog>

    <!-- Pricing Versions Drawer -->
    <el-drawer v-model="pricingDrawerVisible" :title="`价格版本管理 · ${selectedModel?.model_name || ''}`" size="520px">
      <div class="drawer-body">
        <el-table :data="pricingVersions" border size="small" empty-text="暂无价格版本记录">
          <el-table-column prop="version" label="版本" width="70">
            <template #default="{ row }">v{{ row.version }}</template>
          </el-table-column>
          <el-table-column prop="currency" label="币种" width="75" />
          <el-table-column prop="input_price_per_1m" label="输入/1M" width="110" />
          <el-table-column prop="output_price_per_1m" label="输出/1M" width="110" />
          <el-table-column label="生效时间" min-width="140">
            <template #default="{ row }">{{ formatDateTime(row.effective_from) }}</template>
          </el-table-column>
        </el-table>

        <div v-if="canManage && selectedModel" class="new-price-box">
          <h4>发布新价格版本（Decimal 银行家舍入）</h4>
          <el-form :model="priceForm" label-width="110px" size="small">
            <el-form-item label="币种">
              <el-select v-model="priceForm.currency" style="width: 100%">
                <el-option label="USD" value="USD" />
                <el-option label="CNY" value="CNY" />
                <el-option label="EUR" value="EUR" />
              </el-select>
            </el-form-item>
            <el-form-item label="输入单价/1M">
              <el-input v-model="priceForm.input_price_per_1m" />
            </el-form-item>
            <el-form-item label="输出单价/1M">
              <el-input v-model="priceForm.output_price_per_1m" />
            </el-form-item>
            <el-form-item label="缓存单价/1M">
              <el-input v-model="priceForm.cached_input_price_per_1m" />
            </el-form-item>
            <el-button type="primary" :loading="priceSubmitting" @click="handleCreatePricingVersion">
              发布新价格版本
            </el-button>
          </el-form>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  createPricingVersionApi,
  listPricingVersionsApi,
  registerModelApi,
  updateModelStatusApi,
} from '@/api/aiGateway'
import { extractErrorMessage } from '@/api/client'
import type { GatewayModel, GatewayProvider, ModelPricingVersion } from '@/types/aiGateway'
import { formatDateTime } from '@/utils/format'

const props = defineProps<{
  models: GatewayModel[]
  providers: GatewayProvider[]
  canManage: boolean
}>()

const emit = defineEmits<{
  refresh: []
}>()

const dialogVisible = ref(false)
const submitting = ref(false)
const pricingDrawerVisible = ref(false)
const priceSubmitting = ref(false)
const selectedModel = ref<GatewayModel | null>(null)
const pricingVersions = ref<ModelPricingVersion[]>([])

const form = reactive({
  provider_id: '',
  model_name: '',
  display_name: '',
  model_type: 'CHAT' as 'CHAT' | 'EMBEDDING' | 'RERANK',
  currency: 'USD',
  context_window: 128000,
  max_output_tokens: 4096,
  input_price_per_1m: '2.500000',
  output_price_per_1m: '10.000000',
  cached_input_price_per_1m: '1.250000',
  rpm_limit: 120,
  tpm_limit: 200000,
  max_concurrency: 20,
  capabilities: {
    chat: true,
    streaming: true,
    embedding: false,
    reranking: false,
    vision: false,
    tool_calling: true,
    structured_output: true,
  },
})

const priceForm = reactive({
  currency: 'USD',
  input_price_per_1m: '2.000000',
  output_price_per_1m: '8.000000',
  cached_input_price_per_1m: '0.500000',
})

function enabledCapabilities(m: GatewayModel): string[] {
  const caps = m.capabilities || {}
  return Object.entries(caps)
    .filter(([, enabled]) => Boolean(enabled))
    .map(([k]) => k)
}

function openCreateDialog(): void {
  form.provider_id = props.providers[0]?.id ?? ''
  form.model_name = ''
  form.display_name = ''
  form.model_type = 'CHAT'
  form.currency = 'USD'
  dialogVisible.value = true
}

async function handleCreate(): Promise<void> {
  if (!form.provider_id || !form.model_name.trim() || !form.display_name.trim()) {
    ElMessage.warning('请选择供应商并填写模型标识与展示名称')
    return
  }
  submitting.value = true
  try {
    await registerModelApi({
      provider_id: form.provider_id,
      model_name: form.model_name.trim(),
      display_name: form.display_name.trim(),
      model_type: form.model_type,
      capabilities: { ...form.capabilities },
      context_window: form.context_window,
      max_output_tokens: form.max_output_tokens,
      currency: form.currency,
      input_price_per_1m: form.input_price_per_1m,
      output_price_per_1m: form.output_price_per_1m,
      cached_input_price_per_1m: form.cached_input_price_per_1m,
      timeout_config: { connect_seconds: 5, read_seconds: 30 },
      rpm_limit: form.rpm_limit,
      tpm_limit: form.tpm_limit,
      max_concurrency: form.max_concurrency,
    })
    ElMessage.success('模型注册成功并已生成 v1 价格版本')
    dialogVisible.value = false
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '注册模型失败'))
  } finally {
    submitting.value = false
  }
}

async function handleToggleStatus(m: GatewayModel): Promise<void> {
  const next = m.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE'
  try {
    await updateModelStatusApi(m.id, next)
    ElMessage.success(`模型已切换为 ${next}`)
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '更新模型状态失败'))
  }
}

async function openPricingDrawer(m: GatewayModel): Promise<void> {
  selectedModel.value = m
  priceForm.currency = m.pricing_config?.currency || 'USD'
  priceForm.input_price_per_1m = m.pricing_config?.input_price_per_1m || '1.000000'
  priceForm.output_price_per_1m = m.pricing_config?.output_price_per_1m || '3.000000'
  priceForm.cached_input_price_per_1m = m.pricing_config?.cached_input_price_per_1m || '0.250000'
  pricingDrawerVisible.value = true
  try {
    pricingVersions.value = await listPricingVersionsApi(m.id)
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '加载价格版本失败'))
  }
}

async function handleCreatePricingVersion(): Promise<void> {
  if (!selectedModel.value) return
  priceSubmitting.value = true
  try {
    await createPricingVersionApi(selectedModel.value.id, { ...priceForm })
    ElMessage.success('新价格版本已生效')
    pricingVersions.value = await listPricingVersionsApi(selectedModel.value.id)
    emit('refresh')
  } catch (err) {
    ElMessage.error(extractErrorMessage(err, '创建价格版本失败'))
  } finally {
    priceSubmitting.value = false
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
.cap-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.price-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.cap-checks {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.form-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.form-row-3 {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.new-price-box {
  padding: 14px;
  border-radius: 10px;
  background: rgba(15, 23, 42, 0.55);
  border: 1px solid var(--eaop-border-subtle);
}
.new-price-box h4 {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--eaop-primary);
}
</style>
