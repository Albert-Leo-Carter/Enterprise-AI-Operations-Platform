<template>
  <div class="graph-canvas-wrap">
    <svg
      class="graph-svg"
      viewBox="0 0 980 310"
      preserveAspectRatio="xMidYMid meet"
      role="img"
      aria-label="LangGraph 多 Agent 执行拓扑监控画布"
    >
      <defs>
        <marker id="eaop-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8" />
        </marker>
        <marker id="eaop-arrow-active" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#f59e0b" />
        </marker>
      </defs>

      <!-- Edges -->
      <g v-for="(edge, idx) in renderedEdges" :key="idx">
        <path
          :d="edge.path"
          fill="none"
          :stroke="edge.active ? '#f59e0b' : 'rgba(56, 189, 248, 0.45)'"
          :stroke-width="edge.active ? 2.4 : 1.6"
          :class="{ 'eaop-edge-animated': edge.active }"
          :marker-end="edge.active ? 'url(#eaop-arrow-active)' : 'url(#eaop-arrow)'"
        />
        <text
          v-if="edge.label"
          :x="edge.midX"
          :y="edge.midY - 6"
          text-anchor="middle"
          class="edge-label"
        >
          {{ edge.label }}
        </text>
      </g>

      <!-- Nodes -->
      <g
        v-for="node in graph.nodes"
        :key="node.id"
        class="graph-node"
        :class="{ 'is-selected': selectedNodeId === node.id }"
        :transform="`translate(${node.x}, ${node.y})`"
        @click="$emit('select-node', node)"
      >
        <rect
          x="0"
          y="-30"
          width="178"
          height="64"
          rx="10"
          :fill="nodeBg(node.node_type)"
          :stroke="selectedNodeId === node.id ? '#38bdf8' : statusStroke(node.status)"
          :stroke-width="selectedNodeId === node.id ? 2.2 : 1.4"
        />
        <!-- Order Badge -->
        <circle cx="16" cy="-14" r="9" :fill="typeAccent(node.node_type)" />
        <text x="16" y="-10" text-anchor="middle" class="node-order">{{ node.order }}</text>

        <!-- Type Tag -->
        <text x="32" y="-10" class="node-type-text">{{ node.node_type }}</text>

        <!-- Status Dot -->
        <circle cx="162" cy="-14" r="4.5" :fill="statusStroke(node.status)" />

        <!-- Node Label -->
        <text x="12" y="10" class="node-title">{{ node.label }}</text>

        <!-- Checkpoint footer -->
        <text x="12" y="25" class="node-sub">
          {{ node.checkpoint_id ? `CHK: ${node.checkpoint_id}` : node.status }}
        </text>
      </g>
    </svg>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type {
  OrchestrationGraphContract,
  OrchestrationNodeSpec,
  OrchestrationNodeStatus,
  OrchestrationNodeType,
} from '@/types/console'

const props = defineProps<{
  graph: OrchestrationGraphContract
  selectedNodeId: string | null
}>()

defineEmits<{
  (e: 'select-node', node: OrchestrationNodeSpec): void
}>()

const nodeIndex = computed(() => {
  const map = new Map<string, OrchestrationNodeSpec>()
  for (const n of props.graph.nodes) map.set(n.id, n)
  return map
})

const renderedEdges = computed(() => {
  return props.graph.edges
    .map((edge) => {
      const src = nodeIndex.value.get(edge.source)
      const dst = nodeIndex.value.get(edge.target)
      if (!src || !dst) return null
      const x1 = src.x + 178
      const y1 = src.y + 2
      const x2 = dst.x
      const y2 = dst.y + 2
      const cpx = (x1 + x2) / 2
      const path = `M ${x1} ${y1} C ${cpx} ${y1}, ${cpx} ${y2}, ${x2} ${y2}`
      return {
        path,
        midX: cpx,
        midY: (y1 + y2) / 2,
        label: edge.label,
        active: Boolean(edge.active),
      }
    })
    .filter((e): e is NonNullable<typeof e> => e !== null)
})

function typeAccent(type: OrchestrationNodeType): string {
  const map: Record<OrchestrationNodeType, string> = {
    AGENT: '#8b5cf6',
    MODEL: '#2563eb',
    TOOL: '#0891b2',
    CONDITION: '#d97706',
    APPROVAL: '#dc2626',
    CHECKPOINT: '#059669',
  }
  return map[type]
}

function nodeBg(type: OrchestrationNodeType): string {
  if (type === 'AGENT') return 'rgba(30, 20, 62, 0.88)'
  if (type === 'APPROVAL') return 'rgba(54, 22, 26, 0.88)'
  return 'rgba(11, 21, 44, 0.92)'
}

function statusStroke(status: OrchestrationNodeStatus): string {
  const map: Record<OrchestrationNodeStatus, string> = {
    COMPLETED: '#10b981',
    RUNNING: '#38bdf8',
    WAITING_APPROVAL: '#f59e0b',
    FAILED: '#ef4444',
    PENDING: '#64748b',
    SKIPPED: '#475569',
  }
  return map[status]
}
</script>

<style scoped>
.graph-canvas-wrap {
  width: 100%;
  overflow-x: auto;
  border-radius: 10px;
  background: rgba(3, 7, 18, 0.65);
  border: 1px solid var(--eaop-border-subtle);
  padding: 12px;
}

.graph-svg {
  width: 100%;
  min-width: 780px;
  height: 295px;
  display: block;
}

.graph-node {
  cursor: pointer;
}

.node-order {
  fill: #ffffff;
  font-size: 10px;
  font-weight: 700;
  font-family: var(--eaop-font-mono);
}

.node-type-text {
  fill: #94a3b8;
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.05em;
  font-family: var(--eaop-font-mono);
}

.node-title {
  fill: #f1f5f9;
  font-size: 12px;
  font-weight: 600;
}

.node-sub {
  fill: #64748b;
  font-size: 10px;
  font-family: var(--eaop-font-mono);
}

.edge-label {
  fill: #94a3b8;
  font-size: 10px;
  font-family: var(--eaop-font-mono);
}
</style>
