<template>
  <div class="echart-shell" :style="{ height }">
    <div v-if="empty" class="echart-empty">
      <div class="echart-empty-title">{{ emptyTitle }}</div>
      <div class="echart-empty-desc">{{ emptyDescription }}</div>
    </div>
    <div v-else ref="containerRef" class="echart-canvas" />
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import type { ECharts, EChartsOption } from 'echarts'
import { EAOP_ECHARTS_THEME_NAME, registerEaopChartTheme } from '@/styles/echartsTheme'

const props = withDefaults(
  defineProps<{
    option: EChartsOption | null
    height?: string
    empty?: boolean
    emptyTitle?: string
    emptyDescription?: string
  }>(),
  {
    height: '240px',
    empty: false,
    emptyTitle: '后端时序接口待接入',
    emptyDescription: '当前模块不展示虚构统计数据；对应服务上线后自动渲染真实曲线。',
  }
)

const containerRef = ref<HTMLDivElement | null>(null)
let chartInstance: ECharts | null = null
let observer: ResizeObserver | null = null
let observedEl: HTMLDivElement | null = null
let rafId: number | null = null
let pendingSetOption = false
let lastWidth = 0
let lastHeight = 0
let isUnmounted = false

function cancelPendingFrame(): void {
  if (rafId !== null && typeof cancelAnimationFrame === 'function') {
    cancelAnimationFrame(rafId)
  }
  rafId = null
}

function detachObserver(): void {
  if (observer) {
    observer.disconnect()
    observer = null
  }
  observedEl = null
}

function disposeChart(): void {
  cancelPendingFrame()
  pendingSetOption = false
  if (chartInstance) {
    chartInstance.dispose()
    chartInstance = null
  }
  lastWidth = 0
  lastHeight = 0
}

function syncChart(forceSetOption: boolean): void {
  if (isUnmounted || props.empty || !props.option) return
  if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
  const el = containerRef.value
  if (!el || !el.isConnected) return

  const width = Math.floor(el.clientWidth)
  const height = Math.floor(el.clientHeight)
  // Guard against hidden Tabs / collapsed containers reporting 0x0 dimensions
  if (width <= 0 || height <= 0) return

  registerEaopChartTheme()
  if (!chartInstance || chartInstance.getDom() !== el) {
    if (chartInstance) {
      chartInstance.dispose()
    }
    chartInstance = echarts.init(el, EAOP_ECHARTS_THEME_NAME, { width, height })
    lastWidth = width
    lastHeight = height
    chartInstance.setOption(props.option, true)
    return
  }

  if (forceSetOption) {
    chartInstance.setOption(props.option, true)
  }

  // Deduplicate identical dimensions to prevent ResizeObserver feedback loops
  if (width !== lastWidth || height !== lastHeight) {
    lastWidth = width
    lastHeight = height
    chartInstance.resize({ width, height })
  }
}

function scheduleSync(forceSetOption: boolean): void {
  if (isUnmounted || props.empty || !props.option) return
  pendingSetOption = pendingSetOption || forceSetOption
  cancelPendingFrame()
  const flush = (): void => {
    const shouldSetOption = pendingSetOption
    pendingSetOption = false
    syncChart(shouldSetOption)
  }
  if (typeof requestAnimationFrame === 'function') {
    rafId = requestAnimationFrame(() => {
      rafId = null
      flush()
    })
  } else {
    flush()
  }
}

function attachObserver(el: HTMLDivElement | null): void {
  if (!el || props.empty) {
    detachObserver()
    return
  }
  if (observedEl === el && observer) return
  detachObserver()
  if (typeof ResizeObserver === 'undefined') return

  observer = new ResizeObserver((entries) => {
    if (isUnmounted || props.empty) return
    const entry = entries[entries.length - 1]
    const width = Math.floor(entry ? entry.contentRect.width : el.clientWidth)
    const height = Math.floor(entry ? entry.contentRect.height : el.clientHeight)
    if (width <= 0 || height <= 0) return
    if (chartInstance && width === lastWidth && height === lastHeight) return
    scheduleSync(false)
  })
  observer.observe(el)
  observedEl = el
}

function handleVisibilityChange(): void {
  if (isUnmounted) return
  if (document.visibilityState === 'visible') {
    scheduleSync(false)
  }
}

watch(
  containerRef,
  (el) => {
    if (!el) {
      detachObserver()
      disposeChart()
      return
    }
    attachObserver(el)
    scheduleSync(true)
  },
  { flush: 'post' }
)

watch(
  () => [props.option, props.empty] as const,
  async ([option, isEmpty]) => {
    if (isEmpty) {
      detachObserver()
      disposeChart()
      return
    }
    if (!option) {
      disposeChart()
      return
    }
    await nextTick()
    if (isUnmounted || props.empty || !props.option) return
    attachObserver(containerRef.value)
    scheduleSync(true)
  },
  { deep: true }
)

onMounted(() => {
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', handleVisibilityChange)
  }
  if (!props.empty && containerRef.value) {
    attachObserver(containerRef.value)
    scheduleSync(true)
  }
})

onBeforeUnmount(() => {
  isUnmounted = true
  if (typeof document !== 'undefined') {
    document.removeEventListener('visibilitychange', handleVisibilityChange)
  }
  detachObserver()
  disposeChart()
})
</script>

<style scoped>
.echart-shell {
  width: 100%;
  position: relative;
}

.echart-canvas {
  width: 100%;
  height: 100%;
}

.echart-empty {
  height: 100%;
  border: 1px dashed rgba(148, 163, 184, 0.22);
  border-radius: var(--eaop-radius-sm);
  background: rgba(3, 7, 18, 0.35);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 20px;
  gap: 6px;
}

.echart-empty-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--eaop-text-secondary);
}

.echart-empty-desc {
  font-size: 12px;
  color: var(--eaop-text-muted);
  max-width: 360px;
  line-height: 1.5;
}
</style>
