<template>
  <span class="contract-badge" :class="`kind-${kind}`">
    <span class="badge-dot" />
    <span>{{ text || defaultLabel }}</span>
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue'

export type DataSourceKind =
  | 'LIVE_IAM'
  | 'LIVE_SYSTEM'
  | 'NOT_CONNECTED'
  | 'PLANNED'
  | 'CONTRACT_READY'
  | 'PREVIEW_SCHEMA'

const props = defineProps<{
  kind: DataSourceKind
  text?: string
}>()

const LABELS: Record<DataSourceKind, string> = {
  LIVE_IAM: '真实数据 · EAOP IAM',
  LIVE_SYSTEM: '真实系统 · LIVE',
  NOT_CONNECTED: '后端未接入 · M3+ 阶段',
  PLANNED: 'PLANNED · 规划中',
  CONTRACT_READY: '接口契约已就绪 · 待后端接入',
  PREVIEW_SCHEMA: '拓扑结构预览 · 非实时运行数据',
}

const defaultLabel = computed(() => LABELS[props.kind])
</script>

<style scoped>
.contract-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 500;
  padding: 3px 9px;
  border-radius: var(--eaop-radius-pill);
  border: 1px solid transparent;
  white-space: nowrap;
}

.badge-dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: currentColor;
}

.kind-LIVE_IAM,
.kind-LIVE_SYSTEM {
  color: #34d399;
  background: var(--eaop-success-soft);
  border-color: rgba(16, 185, 129, 0.3);
}

.kind-CONTRACT_READY {
  color: var(--eaop-primary);
  background: var(--eaop-primary-soft);
  border-color: rgba(56, 189, 248, 0.3);
}

.kind-NOT_CONNECTED {
  color: #fbbf24;
  background: var(--eaop-warning-soft);
  border-color: rgba(245, 158, 11, 0.3);
}

.kind-PREVIEW_SCHEMA {
  color: var(--eaop-ai-violet-bright);
  background: var(--eaop-ai-violet-soft);
  border-color: rgba(139, 92, 246, 0.34);
}

.kind-PLANNED {
  color: var(--eaop-text-secondary);
  background: var(--eaop-planned-soft);
  border-color: rgba(100, 116, 139, 0.32);
}
</style>
