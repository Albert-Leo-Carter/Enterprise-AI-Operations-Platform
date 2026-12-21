<script setup lang="ts">
import type { BadgeTone, LabelMeta } from '@/utils/formatters'

defineProps<{
  meta?: LabelMeta
  label?: string
  tone?: BadgeTone
  dot?: boolean
}>()
</script>

<template>
  <span class="badge" :class="`badge-${meta?.tone ?? tone ?? 'gray'}`">
    <span v-if="dot" class="status-dot" />
    {{ meta?.label ?? label ?? '-' }}
  </span>
</template>

<style scoped>
.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  flex-shrink: 0;
}
</style>
