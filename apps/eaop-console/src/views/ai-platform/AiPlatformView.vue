<template>
  <div class="ai-platform-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          AI 智能平台 · 统一大模型网关
          <ContractBadge kind="NOT_CONNECTED" text="M3 后端待交付 · 契约已就绪" />
        </h1>
        <p class="eaop-page-subtitle">
          对接第二层 <code>ai/model-gateway/</code> · 统一管理多厂商模型、MultiFernet 加密密钥、Redis 滑动窗口限流、熔断降级与 Decimal(18,6) 成本计量。
        </p>
      </div>
      <el-button size="small" disabled>注册供应商（M3 开放）</el-button>
    </div>

    <div class="telemetry-strip">
      <KpiMetricCard label="已注册供应商" :value="null" subtitle="OpenAI / Qwen / DeepSeek / Gemini / Claude / vLLM / Ollama" icon="Connection" accent="ai" source-kind="NOT_CONNECTED" source-label="待 M3" />
      <KpiMetricCard label="活跃模型数量" :value="null" subtitle="CHAT / EMBEDDING / RERANK" icon="Cpu" accent="primary" source-kind="NOT_CONNECTED" source-label="待 M3" />
      <KpiMetricCard label="今日模型调用量" :value="null" subtitle="实时计量窗口（24h）" icon="Odometer" accent="cyan" source-kind="NOT_CONNECTED" source-label="待 M3" />
      <KpiMetricCard label="Token 消耗 / 成本" :value="null" subtitle="精确 Decimal(18,6) 核算" icon="Coin" accent="ai" source-kind="NOT_CONNECTED" source-label="待 M3" />
      <KpiMetricCard label="平均响应延迟" :value="null" subtitle="P50 / P95 网关耗时" icon="Timer" accent="success" source-kind="NOT_CONNECTED" source-label="待 M3" />
    </div>

    <GlassCard variant="ai">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="多厂商协议适配器矩阵" name="adapters">
          <div class="adapter-grid">
            <div v-for="item in providerAdapters" :key="item.code" class="adapter-tile">
              <div class="adapter-top">
                <strong class="adapter-name">{{ item.name }}</strong>
                <code class="eaop-code-pill">{{ item.code }}</code>
              </div>
              <div class="adapter-proto">{{ item.protocol }}</div>
              <div class="adapter-foot">
                <span class="adapter-note">{{ item.capabilities }}</span>
                <el-tag size="small" type="info" effect="plain">M3 适配规划</el-tag>
              </div>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane label="模型注册表与健康状态" name="models">
          <el-table :data="models" border empty-text="Model Gateway (M3) 后端尚未接入；严禁注入假模型调用或虚拟成本数据">
            <el-table-column prop="model_code" label="模型编码" min-width="180" />
            <el-table-column prop="model_type" label="类型" width="110" />
            <el-table-column prop="health_status" label="健康状态" width="120" />
            <el-table-column prop="today_calls" label="调用量" width="110" />
            <el-table-column prop="today_tokens" label="Token 消耗" width="120" />
            <el-table-column prop="today_cost_usd" label="调用成本 (USD)" width="140" />
            <el-table-column prop="avg_latency_ms" label="平均延迟 (ms)" width="130" />
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="路由、限流与降级策略" name="routing">
          <div class="routing-spec-grid">
            <div class="spec-panel">
              <h4>智能路由策略支持</h4>
              <ul>
                <li><code>PRIORITY_FALLBACK</code>：主模型连续失败触发熔断后自动切向备用供应商</li>
                <li><code>WEIGHTED</code>：按权重灰度分流多厂商算力</li>
                <li><code>LOWEST_COST</code>：按 <code>input_cost_per_1m</code> 与 <code>output_cost_per_1m</code> 选优</li>
                <li><code>LOWEST_LATENCY</code>：优先调度当前探活延迟最低的可用节点</li>
              </ul>
            </div>
            <div class="spec-panel">
              <h4>强制安全与合规防线</h4>
              <ul>
                <li>API Key 经独立 <code>MultiFernet</code> 加密落盘，接口仅返回掩码尾号</li>
                <li>Redis 7 DB 1 滑动窗口执行租户级 RPM / TPM 限流与日成本熔断</li>
                <li>严禁在日志、错误堆栈或前端控制台中输出明文密钥</li>
                <li>所有推理调用写入 PG16 Append-Only <code>ai_model_call_logs</code></li>
              </ul>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane label="标准接口契约" name="contracts">
          <ApiContractTable
            title="Model Gateway API 契约清单（M3）"
            description="前端 TypeScript Schema 已严格定义于 src/types/console.ts；待 M3 后端交付后直接启用实机联调。"
            :contracts="contracts"
          />
        </el-tab-pane>
      </el-tabs>
    </GlassCard>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import KpiMetricCard from '@/components/KpiMetricCard.vue'
import ApiContractTable from '@/components/ApiContractTable.vue'
import { MODEL_GATEWAY_CONTRACTS } from '@/api/contracts'
import type { RegisteredModelContract } from '@/types/console'

const activeTab = ref('adapters')
const contracts = MODEL_GATEWAY_CONTRACTS
const models = ref<RegisteredModelContract[]>([])

const providerAdapters = [
  { code: 'openai_compatible', name: 'OpenAI 兼容网关', protocol: 'POST /v1/chat/completions', capabilities: 'Chat · Tools · Embeddings' },
  { code: 'qwen', name: '通义千问 Qwen', protocol: 'DashScope OpenAI 兼容协议', capabilities: '中文长文本 · 函数调用' },
  { code: 'deepseek', name: 'DeepSeek', protocol: 'DeepSeek Chat / Reasoner', capabilities: '推理链提取 · 高性价比' },
  { code: 'gemini', name: 'Google Gemini', protocol: 'Native generateContent API', capabilities: '多模态 · 超长上下文' },
  { code: 'claude', name: 'Anthropic Claude', protocol: 'Native /v1/messages', capabilities: '代码与复杂推理 · tool_use' },
  { code: 'vllm', name: '私有化 vLLM 集群', protocol: 'OpenAI 兼容内网白名单', capabilities: '集团专有算力 · 数据不出域' },
  { code: 'ollama', name: 'Ollama 轻量本地服务', protocol: 'POST /api/chat & /embeddings', capabilities: '离线验证与轻量边缘推理' },
] as const
</script>

<style scoped>
.ai-platform-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.telemetry-strip {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 14px;
}

.adapter-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 12px;
}

.adapter-tile {
  padding: 14px;
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.48);
  border: 1px solid var(--eaop-border-subtle);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.adapter-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.adapter-name {
  font-size: 14px;
  color: var(--eaop-text-primary);
}

.adapter-proto {
  font-family: var(--eaop-font-mono);
  font-size: 11px;
  color: var(--eaop-text-secondary);
}

.adapter-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-top: 2px;
}

.adapter-note {
  font-size: 11px;
  color: var(--eaop-text-muted);
}

.routing-spec-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.spec-panel {
  background: rgba(3, 7, 18, 0.45);
  border: 1px solid var(--eaop-border-subtle);
  border-radius: 10px;
  padding: 16px;
}

.spec-panel h4 {
  margin: 0 0 10px;
  font-size: 14px;
  color: var(--eaop-primary);
}

.spec-panel ul {
  margin: 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 13px;
  color: var(--eaop-text-secondary);
  line-height: 1.5;
}

@media (max-width: 900px) {
  .routing-spec-grid {
    grid-template-columns: 1fr;
  }
}
</style>
