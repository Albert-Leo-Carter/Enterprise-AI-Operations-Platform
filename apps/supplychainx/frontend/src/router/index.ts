import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, title: '统一身份登录 — SupplyChainX' },
  },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    redirect: '/suppliers',
    children: [
      {
        path: 'suppliers',
        name: 'suppliers',
        component: () => import('@/views/SuppliersView.vue'),
        meta: { title: '供应商主数据治理', permission: 'scx:supplier:read' },
      },
      {
        path: 'procurement',
        name: 'procurement',
        component: () => import('@/views/ProcurementView.vue'),
        meta: { title: '多币种采购订单与三单匹配', permission: 'scx:po:read' },
      },
      {
        path: 'inventory',
        name: 'inventory',
        component: () => import('@/views/InventoryView.vue'),
        meta: { title: '多仓库存台账与预警', permission: 'scx:inventory:read' },
      },
      {
        path: 'risk',
        name: 'risk',
        component: () => import('@/views/RiskView.vue'),
        meta: { title: '供应链风险与 AI 智能研判', permission: 'scx:risk:read' },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/suppliers',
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
      return '/suppliers'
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
    document.title = (to.meta.title as string) || 'SupplyChainX — EAOP 供应链智能平台'
  }
})

export default router
