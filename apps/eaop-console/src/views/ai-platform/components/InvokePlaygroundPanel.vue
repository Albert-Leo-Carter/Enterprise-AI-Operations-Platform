<template>
  <div class="panel-wrap">
    <div class="toolbar">
      <div class="toolbar-info">
        <span class="toolbar-title">在线推理与 SSE 流式调测台</span>
        <span class="toolbar-desc">通过统一网关实机验证同步 JSON 与 5 事件 SSE 流式输出（自动计费并写入 Append-Only 审计日志）</span>
      </div>
    </div>

    <div class="playground-grid">
      <div class="control-box">
        <el-form :model="form" label-position="top" size="small">
          <el-form-item label="路由策略">
            <el-select v-model="form.routing_strategy" style="width: 100%">
              <el-option label="EXPLICIT · 显式指定模型" value="EXPLICIT" />
              <el-option label="LOWEST_COST · 最低成本" value="LOWEST_COST" />
              <el-option label="LOWEST_LATENCY · 最低延迟" value="LOWEST_LATENCY" />
              <el-option label="AVAILABILITY · 最高可用性" value="AVAILABILITY" />
              <el-option label="TENANT_POLICY · 路由策略编码" value="TENANT_POLICY" />
            </el-select>
          </el-form-item>

          <el-form-item v-if="form.routing_strategy === 'EXPLICIT'" label="选择 CHAT 模型">
            <el-select v-model="form.model" placeholder="请选择已注册 CHAT 模型" style="width: 100%">
              <el-option
                v-for="m in chatModels"
                :key="m.id"
                :label="`${m.model_name} (${m.pricing_config?.currency || 'USD'})`"
                :value="m.model_name"
              />
            </el-select>
          </el-form-item>

          <el-form-item v-if="form.routing_strategy === 'TENANT_POLICY'" label="选择路由策略">
            <el-select v-model="form.policy_code" placeholder="请选择已配置路由策略" style="width: 100%">
              <el-option v-for="p in policies" :key="p.id" :label="`${p.name} (${p.policy_code})`" :value="p.policy_code" />
            </el-select>
          </el-form-item>

          <el-form-item label="调用模式">
            <el-radio-group v-model="form.stream">
              <el-radio-button :value="false">标准 JSON</el-radio-button>
              <el-radio-button :value="true">SSE 流式输出</el-radio-button>
            </el-radio-group>
          </el-form-item>

          <el-form-item label="测试提示词 (Prompt)">
            <el-input
              v-model="form.prompt"
              type="textarea"
              :rows="4"
              placeholder="输入业务测试消息，例如：请核对本月跨系统对账摘要..."
            />
          </el-form-item>

          <div class="btn-row">
            <el-button
              type="primary"
              :loading="running"
              :disabled="!canInvoke || chatModels.length === 0"
              @click="handleRun"
            >
              {{ form.stream ? '发起 SSE 流式调用' : '发起标准模型调用' }}
            </el-button>
            <el-button v-if="running && form.stream" type="danger" plain @click="handleCancelStream">
              中止流式连接
            </el-button>
          </div>
        </el-form>
      </div>

      <div class="output-box">
        <div class="output-head">
          <h4>响应输出与精确计费回执</h4>
          <el-tag v-if="metaBadge" size="small" type="success">{{ metaBadge }}</el-tag>
        </div>

        <pre class="output-text">{{ outputContent || '等待发起调用...' }}</pre>

        <div v-if="usageSummary" class="receipt-strip tabular-num">
          <span>Input: {{ usageSummary.input_tokens }}</span>
          <span>Output: {{ usageSummary.output_tokens }}</span>
          <span>Total: {{ usageSummary.total_tokens }}</span>
          <strong>Cost: {{ usageSummary.total_cost }} {{ usageSummary.currency }}</strong>
        </div>

        <div v-if="sseTrace.length > 0" class="sse-trace">
          <span class="trace-label">SSE 统一事件流：</span>
          <el-tag v-for="(ev, idx) in sseTrace" :key="idx" size="small" effect="plain" type="info">
            {{ ev }}
          </el-tag>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { invokeChatCompletionApi, streamChatCompletionSse } from '@/api/aiGateway'
import { extractErrorMessage } from '@/api/client'
import type { GatewayModel, GatewayRoutingPolicy, GatewayRoutingStrategy } from '@/types/aiGateway'

const props = defineProps<{
  models: GatewayModel[]
  policies: GatewayRoutingPolicy[]
  canInvoke: boolean
}>()

const emit = defineEmits<{
  invoked: []
}>()

const chatModels = computed(() => props.models.filter((m) => m.model_type === 'CHAT' && m.status === 'ACTIVE'))

const form = reactive({
  routing_strategy: 'EXPLICIT' as GatewayRoutingStrategy,
  model: '',
  policy_code: '',
  stream: false,
  prompt: '请总结集团 AI 模型网关的多租户计费与限流核心优势。',
})

watch(
  chatModels,
  (list) => {
    if (!form.model && list.length > 0) {
      form.model = list[0].model_name
    }
  },
  { immediate: true }
)

const running = ref(false)
const outputContent = ref('')
const metaBadge = ref('')
const sseTrace = ref<string[]>([])
const usageSummary = ref<{
  input_tokens: number
  output_tokens: number
  total_tokens: number
  total_cost: string
  currency: string
} | null>(null)

let abortCtrl: AbortController | null = null

function handleCancelStream(): void {
  abortCtrl?.abort()
}

async function handleRun(): Promise<void> {
  if (!form.prompt.trim()) {
    ElMessage.warning('请输入测试提示词')
    return
  }
  running.value = true
  outputContent.value = ''
  metaBadge.value = ''
  sseTrace.value = []
  usageSummary.value = null

  const payload = {
    model: form.routing_strategy === 'EXPLICIT' ? form.model || undefined : undefined,
    policy_code: form.routing_strategy === 'TENANT_POLICY' ? form.policy_code || undefined : undefined,
    routing_strategy: form.routing_strategy,
    stream: form.stream,
    temperature: 0.2,
    messages: [{ role: 'user' as const, content: form.prompt.trim() }],
  }

  try {
    if (!form.stream) {
      const res = await invokeChatCompletionApi(payload)
      outputContent.value = res.content
      metaBadge.value = `${res.model_name} · ${res.request_duration_ms}ms${res.fallback_used ? ' · FALLBACK' : ''}`
      usageSummary.value = {
        input_tokens: res.usage.input_tokens,
        output_tokens: res.usage.output_tokens,
        total_tokens: res.usage.total_tokens,
        total_cost: res.cost.total_cost,
        currency: res.cost.currency,
      }
    } else {
      abortCtrl = new AbortController()
      await streamChatCompletionSse(
        payload,
        (evt) => {
          sseTrace.value.push(evt.event)
          if (evt.event === 'message_start') {
            metaBadge.value = `SSE · ${String(evt.data.model ?? '')}`
          } else if (evt.event === 'content_delta') {
            outputContent.value += String(evt.data.delta ?? '')
          } else if (evt.event === 'usage') {
            usageSummary.value = {
              input_tokens: Number(evt.data.input_tokens ?? 0),
              output_tokens: Number(evt.data.output_tokens ?? 0),
              total_tokens: Number(evt.data.total_tokens ?? 0),
              total_cost: String(evt.data.total_cost ?? '0.000000'),
              currency: String(evt.data.currency ?? 'USD'),
            }
          } else if (evt.event === 'error') {
            ElMessage.error(String(evt.data.message ?? 'SSE 流式响应异常'))
          }
        },
        abortCtrl.signal
      )
    }
    emit('invoked')
  } catch (err) {
    if (err instanceof Error && err.name === 'AbortError') {
      ElMessage.info('已主动中止 SSE 流式连接（后端将自动释放并发配额并记账）')
      emit('invoked')
    } else {
      ElMessage.error(extractErrorMessage(err, '模型调用失败'))
    }
  } finally {
    running.value = false
    abortCtrl = null
  }
}
</script>

<style scoped>
.panel-wrap {
  display: flex;
  flex-direction: column;
  gap: 14px;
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
.playground-grid {
  display: grid;
  grid-template-columns: 1fr 1.25fr;
  gap: 16px;
}
.control-box,
.output-box {
  padding: 16px;
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.5);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.btn-row {
  display: flex;
  gap: 10px;
}
.output-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.output-head h4 {
  margin: 0;
  font-size: 13px;
  color: var(--eaop-primary);
}
.output-text {
  margin: 0;
  padding: 12px;
  border-radius: 8px;
  min-height: 140px;
  max-height: 260px;
  overflow: auto;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid var(--eaop-border-subtle);
  color: var(--eaop-text-primary);
  font-family: var(--eaop-font-mono);
  font-size: 12.5px;
  line-height: 1.55;
  white-space: pre-wrap;
}
.receipt-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--eaop-text-secondary);
  padding: 8px 12px;
  border-radius: 8px;
  background: rgba(56, 189, 248, 0.08);
  border: 1px solid rgba(56, 189, 248, 0.22);
}
.sse-trace {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.trace-label {
  font-size: 11px;
  color: var(--eaop-text-muted);
}
@media (max-width: 960px) {
  .playground-grid {
    grid-template-columns: 1fr;
  }
}
</style>
