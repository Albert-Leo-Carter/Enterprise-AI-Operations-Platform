import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, title: '统一身份登录 — IndustrialX' },
  },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    redirect: '/equipment',
    children: [
      {
        path: 'equipment',
        name: 'equipment',
        component: () => import('@/views/EquipmentView.vue'),
        meta: { title: '产线与设备资产台账', permission: 'indx:equipment:read' },
      },
      {
        path: 'telemetry',
        name: 'telemetry',
        component: () => import('@/views/TelemetryAlertsView.vue'),
        meta: { title: '工业遥测采集与异常预警', permission: 'indx:telemetry:read' },
      },
      {
        path: 'work-orders',
        name: 'work-orders',
        component: () => import('@/views/WorkOrdersView.vue'),
        meta: { title: '预测性维护工单与集团审批', permission: 'indx:workorder:read' },
      },
      {
        path: 'ai-diagnostics',
        name: 'ai-diagnostics',
        component: () => import('@/views/AIDiagnosticsView.vue'),
        meta: { title: 'AI 智能故障根因诊断', permission: 'indx:ai:read' },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/equipment',
  },
]

export const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()

  if (!auth.hydrated) {
    await auth.hydrate()
  }

  if (to.meta.public) {
    if (auth.isAuthenticated) {
      return '/equipment'
    }
    return true
  }

  if (!auth.isAuthenticated) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }

  return true
})

router.afterEach((to) => {
  if (typeof document !== 'undefined') {
    document.title = (to.meta.title as string) || 'IndustrialX — EAOP 工业智能平台'
  }
})

export default router
