import * as echarts from 'echarts'

export const EAOP_CHART_PALETTE = [
  '#38bdf8', // Electric Blue
  '#22d3ee', // Tech Cyan
  '#8b5cf6', // AI Violet
  '#10b981', // Telemetry Emerald
  '#f59e0b', // Amber Alert
  '#f43f5e', // Crimson Risk
] as const

export const EAOP_ECHARTS_THEME_NAME = 'eaop-command-dark'

let registered = false

export function registerEaopChartTheme(): void {
  if (registered) return
  echarts.registerTheme(EAOP_ECHARTS_THEME_NAME, {
    color: [...EAOP_CHART_PALETTE],
    backgroundColor: 'transparent',
    textStyle: {
      color: '#cbd5e1',
      fontFamily: "'Inter', 'PingFang SC', 'Microsoft YaHei', sans-serif",
    },
    title: {
      textStyle: {
        color: '#f1f5f9',
        fontSize: 14,
        fontWeight: 600,
      },
      subtextStyle: {
        color: '#94a3b8',
        fontSize: 12,
      },
    },
    legend: {
      textStyle: {
        color: '#94a3b8',
        fontSize: 12,
      },
    },
    tooltip: {
      backgroundColor: 'rgba(6, 13, 31, 0.94)',
      borderColor: 'rgba(56, 189, 248, 0.35)',
      borderWidth: 1,
      textStyle: {
        color: '#f1f5f9',
        fontSize: 12,
      },
    },
    categoryAxis: {
      axisLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.22)' } },
      axisTick: { show: false },
      axisLabel: { color: '#94a3b8', fontSize: 11 },
      splitLine: { show: false },
    },
    valueAxis: {
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#94a3b8', fontSize: 11 },
      splitLine: {
        lineStyle: {
          color: 'rgba(148, 163, 184, 0.12)',
          type: 'dashed',
        },
      },
    },
  })
  registered = true
}
