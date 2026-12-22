<template>
  <div class="orch-page">
    <div class="eaop-page-header">
      <div>
        <h1 class="eaop-page-title">
          多 Agent 可视化编排监控
          <ContractBadge
            :kind="showSchemaPreview ? 'PREVIEW_SCHEMA' : 'NOT_CONNECTED'"
            :text="showSchemaPreview ? '契约拓扑结构预览（非实时执行）' : 'M5 LangGraph 实时流待接入'"
          />
        </h1>
        <p class="eaop-page-subtitle">
          兼容 LangGraph 真实状态机 · 支持 Agent / Model / Tool / 条件分支 / 人工审批门控节点状态、输入输出快照、失败节点与检查点追踪。
        </p>
      </div>

      <div class="orch-controls">
        <el-switch
          v-model="showSchemaPreview"
          active-text="查看拓扑契约预览"
          inactive-text="仅显示真实执行流"
        />
      </div>
    </div>

    <!-- Legend Strip -->
    <GlassCard class="legend-strip">
      <div class="legend-items">
        <span class="legend-chip"><i class="dot" style="background: #8b5cf6" />Agent 节点</span>
        <span class="legend-chip"><i class="dot" style="background: #2563eb" />模型节点</span>
        <span class="legend-chip"><i class="dot" style="background: #0891b2" />工具 / MCP 节点</span>
        <span class="legend-chip"><i class="dot" style="background: #d97706" />条件分支</span>
        <span class="legend-chip"><i class="dot" style="background: #dc2626" />人工审批门控 (HITL)</span>
        <span class="legend-sep" />
        <StatusPulse tone="live" :pulse="false" label="COMPLETED" />
        <StatusPulse tone="info" :pulse="false" label="RUNNING" />
        <StatusPulse tone="warning" :pulse="false" label="WAITING_APPROVAL" />
        <StatusPulse tone="danger" :pulse="false" label="FAILED" />
      </div>
    </GlassCard>

    <!-- Honest Empty State When Live Mode Active (M5 Not Yet Implemented) -->
    <GlassCard v-if="!showSchemaPreview" variant="ai">
      <el-empty
        description="当前尚未接入 M5 LangGraph 多 Agent 实时运行流（GET /ai-api/api/v1/ai/runs/{run_id}/graph）。本页面严格遵守不将静态流程图冒充真实执行引擎原则。"
        :image-size="84"
      >
        <el-button type="primary" plain @click="showSchemaPreview = true">
          查看可视化监控组件契约结构预览（明确标注非实时数据）
        </el-button>
      </el-empty>
    </GlassCard>

    <!-- Interactive Topology Monitor Preview (Explicitly Labeled Schema Preview Only) -->
    <template v-else>
      <el-alert
        title="当前处于「LangGraph 拓扑结构预览模式」：以下节点与连线仅用于展示监控画布交互、检查点与输入输出契约结构，不含任何虚构业务指标或真实执行数据。"
        type="warning"
        show-icon
        :closable="false"
      />

      <div class="monitor-split">
        <GlassCard variant="ai">
          <div class="canvas-head">
            <div>
              <strong>编排模式：{{ previewGraph.orchestration_mode }}</strong>
              <span class="canvas-sub">点击任意节点查看该节点的输入输出契约、日志与检查点 ID</span>
            </div>
            <ContractBadge kind="PREVIEW_SCHEMA" />
          </div>

          <LangGraphCanvas
            :graph="previewGraph"
            :selected-node-id="selectedNode?.id ?? null"
            @select-node="handleSelectNode"
          />
        </GlassCard>

        <GlassCard class="node-inspector">
          <template v-if="selectedNode">
            <div class="node-detail-head">
              <div>
                <code class="eaop-code-pill">{{ selectedNode.node_type }}</code>
                <h3 class="node-detail-title">{{ selectedNode.label }}</h3>
              </div>
              <el-tag size="small" :type="selectedNode.status === 'WAITING_APPROVAL' ? 'warning' : 'success'">
                {{ selectedNode.status }}
              </el-tag>
            </div>

            <el-descriptions :column="2" border size="small" style="margin-bottom: 12px">
              <el-descriptions-item label="执行顺序">Step #{{ selectedNode.order }}</el-descriptions-item>
              <el-descriptions-item label="检查点 ID">
                <code>{{ selectedNode.checkpoint_id || '—' }}</code>
              </el-descriptions-item>
              <el-descriptions-item label="耗时">{{ selectedNode.latency_ms ?? '—（非实时）' }}</el-descriptions-item>
              <el-descriptions-item label="Tokens">{{ selectedNode.tokens ?? '—（非实时）' }}</el-descriptions-item>
            </el-descriptions>

            <div class="inspect-block">
              <div class="inspect-label">节点输入契约（Input Snapshot）</div>
              <pre class="eaop-code-block">{{ JSON.stringify(selectedNode.input_preview, null, 2) }}</pre>
            </div>
            <div class="inspect-block">
              <div class="inspect-label">节点输出契约（Output Snapshot）</div>
              <pre class="eaop-code-block">{{ JSON.stringify(selectedNode.output_preview, null, 2) }}</pre>
            </div>
            <div class="inspect-block">
              <div class="inspect-label">执行日志结构（Execution Logs）</div>
              <pre class="eaop-code-block">{{ selectedNode.log_lines.join('\n') }}</pre>
            </div>
          </template>
          <el-empty v-else description="点击左侧画布节点查看详情" :image-size="60" />
        </GlassCard>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import GlassCard from '@/components/GlassCard.vue'
import ContractBadge from '@/components/ContractBadge.vue'
import StatusPulse from '@/components/StatusPulse.vue'
import LangGraphCanvas from './LangGraphCanvas.vue'
import { LANGGRAPH_ARCHITECTURE_SCHEMA_PREVIEW } from '@/api/contracts'
import type { OrchestrationNodeSpec } from '@/types/console'

const previewGraph = LANGGRAPH_ARCHITECTURE_SCHEMA_PREVIEW
const showSchemaPreview = ref(false)
const selectedNode = ref<OrchestrationNodeSpec | null>(previewGraph.nodes[0] ?? null)

function handleSelectNode(node: OrchestrationNodeSpec): void {
  selectedNode.value = node
}
</script>

<style scoped>
.orch-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.legend-strip {
  padding: 12px 16px;
}

.legend-items {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.legend-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.dot {
  width: 9px;
  height: 9px;
  border-radius: 3px;
  display: inline-block;
}

.legend-sep {
  width: 1px;
  height: 16px;
  background: var(--eaop-border-subtle);
}

.monitor-split {
  display: grid;
  grid-template-columns: 1.45fr 1fr;
  gap: 16px;
}

.canvas-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.canvas-sub {
  display: block;
  font-size: 12px;
  color: var(--eaop-text-muted);
  margin-top: 2px;
}

.node-detail-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 12px;
}

.node-detail-title {
  margin: 6px 0 0;
  font-size: 15px;
  color: var(--eaop-text-primary);
}

.inspect-block {
  margin-top: 10px;
}

.inspect-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--eaop-text-secondary);
  margin-bottom: 5px;
}

@media (max-width: 1200px) {
  .monitor-split {
    grid-template-columns: 1fr;
  }
}
</style>
