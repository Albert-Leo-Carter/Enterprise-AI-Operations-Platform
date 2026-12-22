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
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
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

function renderChart() {
  if (props.empty || !props.option || !containerRef.value) return
  registerEaopChartTheme()
  if (!chartInstance) {
    chartInstance = echarts.init(containerRef.value, EAOP_ECHARTS_THEME_NAME)
  }
  chartInstance.setOption(props.option, true)
}

onMounted(() => {
  renderChart()
  if (typeof ResizeObserver !== 'undefined' && containerRef.value) {
    observer = new ResizeObserver(() => {
      requestAnimationFrame(() => {
        chartInstance?.resize()
      })
    })
    observer.observe(containerRef.value)
  }
})

watch(
  () => [props.option, props.empty],
  () => {
    if (props.empty) {
      chartInstance?.dispose()
      chartInstance = null
    } else {
      setTimeout(renderChart, 0)
    }
  },
  { deep: true }
)

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
  chartInstance?.dispose()
  chartInstance = null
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
