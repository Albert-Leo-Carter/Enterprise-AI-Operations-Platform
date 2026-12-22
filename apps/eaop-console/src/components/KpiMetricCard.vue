<template>
  <GlassCard :variant="accent === 'ai' ? 'ai' : 'default'" hoverable class="kpi-box">
    <div class="kpi-top">
      <span class="kpi-label">{{ label }}</span>
      <span v-if="icon" class="kpi-icon" :class="`icon-${accent}`">
        <el-icon><component :is="icon" /></el-icon>
      </span>
    </div>

    <div class="kpi-value-row">
      <span class="kpi-value tabular-num" :class="{ 'is-unlinked': value === null }">
        {{ displayText }}
      </span>
      <span v-if="unit && value !== null" class="kpi-unit">{{ unit }}</span>
    </div>

    <div class="kpi-footer">
      <span class="kpi-sub">{{ subtitle }}</span>
      <ContractBadge :kind="sourceKind" :text="sourceLabel" />
    </div>
  </GlassCard>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import GlassCard from './GlassCard.vue'
import ContractBadge, { type DataSourceKind } from './ContractBadge.vue'

const props = withDefaults(
  defineProps<{
    label: string
    value: number | string | null
    unit?: string
    subtitle: string
    icon?: string
    accent?: 'primary' | 'cyan' | 'ai' | 'success' | 'warning' | 'danger'
    sourceKind: DataSourceKind
    sourceLabel?: string
  }>(),
  {
    unit: '',
    icon: '',
    accent: 'primary',
    sourceLabel: '',
  }
)

const animatedNum = ref<number>(typeof props.value === 'number' ? props.value : 0)

watch(
  () => props.value,
  (next) => {
    if (typeof next !== 'number' || Number.isNaN(next)) return
    const prefersReduced =
      typeof window !== 'undefined' &&
      (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ||
        document.documentElement.getAttribute('data-motion') === 'reduced')
    if (prefersReduced || typeof requestAnimationFrame === 'undefined') {
      animatedNum.value = next
      return
    }
    const start = animatedNum.value
    const diff = next - start
    if (diff === 0) return
    const duration = 380
    const startTime = performance.now()
    const step = (now: number) => {
      const progress = Math.min(1, (now - startTime) / duration)
      const eased = 1 - Math.pow(1 - progress, 3)
      animatedNum.value = Math.round(start + diff * eased)
      if (progress < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  },
  { immediate: true }
)

const displayText = computed(() => {
  if (props.value === null) return '—'
  if (typeof props.value === 'number') return animatedNum.value.toLocaleString('zh-CN')
  return props.value
})
</script>

<style scoped>
.kpi-box {
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 10px;
}

.kpi-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.kpi-label {
  font-size: 12px;
  color: var(--eaop-text-secondary);
  font-weight: 500;
}

.kpi-icon {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 15px;
}

.icon-primary {
  background: var(--eaop-primary-soft);
  color: var(--eaop-primary);
}
.icon-cyan {
  background: var(--eaop-cyan-soft);
  color: var(--eaop-cyan);
}
.icon-ai {
  background: var(--eaop-ai-violet-soft);
  color: var(--eaop-ai-violet-bright);
}
.icon-success {
  background: var(--eaop-success-soft);
  color: var(--eaop-success);
}
.icon-warning {
  background: var(--eaop-warning-soft);
  color: var(--eaop-warning);
}
.icon-danger {
  background: var(--eaop-danger-soft);
  color: var(--eaop-danger);
}

.kpi-value-row {
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.kpi-value {
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--eaop-text-primary);
  line-height: 1.15;
}

.kpi-value.is-unlinked {
  color: var(--eaop-text-muted);
}

.kpi-unit {
  font-size: 12px;
  color: var(--eaop-text-secondary);
}

.kpi-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.kpi-sub {
  font-size: 11px;
  color: var(--eaop-text-muted);
}
</style>
