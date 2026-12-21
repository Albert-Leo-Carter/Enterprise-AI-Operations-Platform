<script setup lang="ts">
import { computed } from 'vue'
import type { MoneyString } from '@/types/api'

/**
 * Pure string-based exact monetary formatter.
 * NEVER converts to JS Number (IEEE-754 float) to preserve full 4-decimal precision.
 */
const props = withDefaults(
  defineProps<{
    amount: MoneyString
    currency?: string
    showSign?: boolean
    tone?: 'auto' | 'danger' | 'neutral'
  }>(),
  {
    currency: '¥',
    showSign: false,
    tone: 'auto',
  }
)

const parsed = computed(() => {
  const raw = (props.amount ?? '0.0000').trim()
  const isNegative = raw.startsWith('-')
  const unsigned = isNegative ? raw.slice(1) : raw.replace(/^\+/, '')
  const [intPart = '0', decPart = '0000'] = unsigned.split('.')
  const groupedInt = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const paddedDec = (decPart + '0000').slice(0, 4)
  const isZero = /^0+$/.test(intPart) && /^0+$/.test(paddedDec)
  const signPrefix = isNegative ? '-' : props.showSign && !isZero ? '+' : ''
  return {
    formatted: `${signPrefix}${props.currency}${groupedInt}.${paddedDec}`,
    isNegative,
    isZero,
  }
})

const colorClass = computed(() => {
  if (parsed.value.isZero) return 'money-zero'
  if (props.tone === 'danger') return 'money-neg'
  if (props.tone === 'neutral') return 'money-neutral'
  return parsed.value.isNegative ? 'money-neg' : 'money-pos'
})
</script>

<template>
  <span class="money-text" :class="colorClass">
    {{ parsed.formatted }}
  </span>
</template>

<style scoped>
.money-text {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}
.money-neg {
  color: #dc2626;
}
.money-pos {
  color: #0f766e;
}
.money-neutral {
  color: #0f172a;
}
.money-zero {
  color: #64748b;
}
</style>
