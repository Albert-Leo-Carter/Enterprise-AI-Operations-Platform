import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, title: '统一身份登录 — AssetX' },
  },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    redirect: '/assets',
    children: [
      {
        path: 'assets',
        name: 'assets',
        component: () => import('@/views/AssetsView.vue'),
        meta: { title: '固定与无形资产全生命周期台账', permission: 'assetx:asset:read' },
      },
      {
        path: 'depreciation',
        name: 'depreciation',
        component: () => import('@/views/DepreciationView.vue'),
        meta: { title: '确定性折旧引擎与多币种台账', permission: 'assetx:depreciation:read' },
      },
      {
        path: 'transfers-disposals',
        name: 'transfers-disposals',
        component: () => import('@/views/TransfersDisposalsView.vue'),
        meta: { title: '资产调拨、处置与集团审批', permission: 'assetx:transfer:read' },
      },
      {
        path: 'inventory-ai',
        name: 'inventory-ai',
        component: () => import('@/views/InventoryAiView.vue'),
        meta: { title: '盘点与 AI 利用率/残值研判', permission: 'assetx:inventory:read' },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/assets',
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
      return '/assets'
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
    document.title = (to.meta.title as string) || 'AssetX — EAOP 企业资产管理平台'
  }
})

export default router
