import { defineStore } from 'pinia'
import { ref } from 'vue'
import { checkAiGatewayHealthApi } from '@/api/aiGateway'
import { checkIamHealthApi } from '@/api/iam'
import { checkObsHealthApi } from '@/api/observability'
import type { SystemServiceHealth } from '@/types/console'

const MOTION_STORAGE_KEY = 'eaop_console_motion_mode'

export const useConsoleStore = defineStore('eaop-console-ui', () => {
  const sidebarCollapsed = ref(false)
  const reducedMotion = ref(localStorage.getItem(MOTION_STORAGE_KEY) === 'reduced')
  const searchOpen = ref(false)
  const servicesHealth = ref<SystemServiceHealth[]>([])
  const checkingHealth = ref(false)

  function applyMotionAttribute(): void {
    if (typeof document === 'undefined') return
    if (reducedMotion.value) {
      document.documentElement.setAttribute('data-motion', 'reduced')
    } else {
      document.documentElement.removeAttribute('data-motion')
    }
  }

  function toggleReducedMotion(): void {
    reducedMotion.value = !reducedMotion.value
    localStorage.setItem(MOTION_STORAGE_KEY, reducedMotion.value ? 'reduced' : 'standard')
    applyMotionAttribute()
  }

  function toggleSidebar(): void {
    sidebarCollapsed.value = !sidebarCollapsed.value
  }

  async function refreshHealth(): Promise<void> {
    checkingHealth.value = true
    const checkedAt = new Date().toISOString()
    let iamStatus: SystemServiceHealth['status'] = 'DEGRADED'
    let iamDetail = 'IAM 探活异常'
    try {
      const h = await checkIamHealthApi()
      if (h.status === 'ready') {
        iamStatus = 'HEALTHY'
        iamDetail = `DB: ${h.database ?? 'ok'} · Redis: ${h.redis ?? 'ok'} · JWKS: ${h.signing_key ?? 'ok'}`
      } else {
        iamDetail = `状态: ${h.status}`
      }
    } catch {
      iamStatus = 'DEGRADED'
      iamDetail = '无法连接 /iam-api/health/ready'
    }

    let aiStatus: SystemServiceHealth['status'] = 'NOT_CONNECTED'
    let aiDetail = 'Model Gateway (M3) 服务未启动或未配置 /ai-api 代理'
    try {
      const ah = await checkAiGatewayHealthApi()
      if (ah.status === 'ready') {
        aiStatus = 'HEALTHY'
        aiDetail = `Model Gateway 就绪 · DB: ${ah.database} · Redis: ${ah.redis}`
      } else {
        aiStatus = 'DEGRADED'
        aiDetail = `Model Gateway 降级 · 状态: ${ah.status}`
      }
    } catch {
      aiStatus = 'NOT_CONNECTED'
      aiDetail = 'Model Gateway (M3) 暂未连接（待启动或部署 /ai-api）'
    } finally {
      checkingHealth.value = false
    }

    let obsStatus: SystemServiceHealth['status'] = 'NOT_CONNECTED'
    let obsDetail = 'AI Observability (M7) 服务未启动或未配置 /obs-api 代理'
    try {
      const oh = await checkObsHealthApi()
      if (oh.status === 'ready') {
        obsStatus = 'HEALTHY'
        obsDetail = `Observability 就绪 · DB: ${oh.database ?? 'ok'} · Redis: ${oh.redis ?? 'ok'}`
      } else {
        obsStatus = 'DEGRADED'
        obsDetail = `Observability 降级 · 状态: ${oh.status}`
      }
    } catch {
      obsStatus = 'NOT_CONNECTED'
      obsDetail = 'AI Observability (M7) 暂未连接（待启动或部署 /obs-api）'
    }

    servicesHealth.value = [
      {
        key: 'iam',
        name: 'EAOP IAM 认证与权限中枢',
        layer: 'L2_IAM',
        status: iamStatus,
        detail: iamDetail,
        checked_at: checkedAt,
      },
      {
        key: 'iam_admin',
        name: 'IAM 管理后台 (apps/iam-admin)',
        layer: 'L1_ADMIN',
        status: 'EXTERNAL_LINK',
        detail: '独立容器运行（端口 8091），支持门户治理入口直达',
        checked_at: checkedAt,
      },
      {
        key: 'reconcilex',
        name: 'ReconcileX 跨系统对账应用',
        layer: 'L3_APP',
        status: 'EXTERNAL_LINK',
        detail: '已正式接入 AUTH_MODE=hybrid（端口 8088）',
        checked_at: checkedAt,
      },
      {
        key: 'ai_platform',
        name: 'EAOP 统一大模型网关 (Model Gateway)',
        layer: 'L2_AI',
        status: aiStatus,
        detail: aiDetail,
        checked_at: checkedAt,
      },
      {
        key: 'observability',
        name: 'EAOP 统一 AI Observability 引擎 (M7)',
        layer: 'L2_AI',
        status: obsStatus,
        detail: obsDetail,
        checked_at: checkedAt,
      },
    ]
  }

  applyMotionAttribute()

  return {
    sidebarCollapsed,
    reducedMotion,
    searchOpen,
    servicesHealth,
    checkingHealth,
    toggleReducedMotion,
    toggleSidebar,
    refreshHealth,
  }
})
