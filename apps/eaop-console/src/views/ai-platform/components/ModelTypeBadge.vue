<template>
  <span class="model-type-badge" :class="[meta.cssClass, { 'is-compact': compact }]" :data-model-type="meta.type">
    <span class="badge-dot" />
    <span class="badge-text">{{ compact ? meta.shortLabel : meta.badgeLabel }}</span>
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { getModelTypeMeta } from '@/constants/modelTypeGuidance'

const props = withDefaults(
  defineProps<{
    modelType?: string | null
    compact?: boolean
  }>(),
  {
    modelType: 'CHAT',
    compact: false,
  }
)

const meta = computed(() => getModelTypeMeta(props.modelType))
</script>

<style scoped>
.model-type-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
  border: 1px solid transparent;
}
.model-type-badge.is-compact {
  padding: 1px 7px;
  font-size: 11px;
}
.badge-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.eaop-model-type--chat {
  color: #38bdf8;
  background: rgba(56, 189, 248, 0.14);
  border-color: rgba(56, 189, 248, 0.42);
}
.eaop-model-type--chat .badge-dot {
  background: #38bdf8;
  box-shadow: 0 0 6px rgba(56, 189, 248, 0.8);
}
.eaop-model-type--embedding {
  color: #34d399;
  background: rgba(52, 211, 153, 0.14);
  border-color: rgba(52, 211, 153, 0.42);
}
.eaop-model-type--embedding .badge-dot {
  background: #34d399;
  box-shadow: 0 0 6px rgba(52, 211, 153, 0.8);
}
.eaop-model-type--rerank {
  color: #fbbf24;
  background: rgba(251, 191, 36, 0.14);
  border-color: rgba(251, 191, 36, 0.45);
}
.eaop-model-type--rerank .badge-dot {
  background: #fbbf24;
  box-shadow: 0 0 6px rgba(251, 191, 36, 0.8);
}
</style>
