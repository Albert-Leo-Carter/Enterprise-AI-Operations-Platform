import { defineStore } from 'pinia'
import { ref } from 'vue'
import { checkIamHealthApi } from '@/api/iam'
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
    } finally {
      checkingHealth.value = false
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
        name: 'EAOP 共享 AI 平台 (Model/Agent/RAG)',
        layer: 'L2_AI',
        status: 'NOT_CONNECTED',
        detail: '待 M3–M7 后端阶段交付后接入（端口 127.0.0.1:8095）',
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
