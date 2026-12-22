<template>
  <span class="pulse-wrap" :class="`tone-${tone}`">
    <span v-if="pulse" class="eaop-pulse-halo pulse-halo" />
    <span class="pulse-dot" />
    <span v-if="label" class="pulse-label">{{ label }}</span>
  </span>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    tone?: 'live' | 'info' | 'ai' | 'warning' | 'danger' | 'planned'
    pulse?: boolean
    label?: string
  }>(),
  {
    tone: 'live',
    pulse: true,
    label: '',
  }
)
</script>

<style scoped>
.pulse-wrap {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  font-weight: 500;
  position: relative;
}

.pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
  position: relative;
  z-index: 1;
}

.pulse-halo {
  position: absolute;
  left: 0;
  width: 8px;
  height: 8px;
  border-radius: 999px;
  animation: eaop-pulse-ring 2s cubic-bezier(0.22, 1, 0.36, 1) infinite;
}

.tone-live .pulse-dot,
.tone-live .pulse-halo {
  background: var(--eaop-success);
}
.tone-live .pulse-label {
  color: #34d399;
}

.tone-info .pulse-dot,
.tone-info .pulse-halo {
  background: var(--eaop-primary);
}
.tone-info .pulse-label {
  color: var(--eaop-primary);
}

.tone-ai .pulse-dot,
.tone-ai .pulse-halo {
  background: var(--eaop-ai-violet);
}
.tone-ai .pulse-label {
  color: var(--eaop-ai-violet-bright);
}

.tone-warning .pulse-dot,
.tone-warning .pulse-halo {
  background: var(--eaop-warning);
}
.tone-warning .pulse-label {
  color: #fbbf24;
}

.tone-danger .pulse-dot,
.tone-danger .pulse-halo {
  background: var(--eaop-danger);
}
.tone-danger .pulse-label {
  color: #f87171;
}

.tone-planned .pulse-dot {
  background: var(--eaop-planned);
}
.tone-planned .pulse-halo {
  display: none;
}
.tone-planned .pulse-label {
  color: var(--eaop-text-secondary);
}
</style>
