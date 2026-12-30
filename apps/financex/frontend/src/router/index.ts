import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, title: '统一身份登录 — FinanceX' },
  },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    redirect: '/credit-limits',
    children: [
      {
        path: 'credit-limits',
        name: 'credit-limits',
        component: () => import('@/views/CreditLimitsView.vue'),
        meta: { title: '客户授信与多币种额度台账', permission: 'finx:credit:read' },
      },
      {
        path: 'risk-rules',
        name: 'risk-rules',
        component: () => import('@/views/RiskRulesView.vue'),
        meta: { title: '实时交易风控规则与反欺诈试算', permission: 'finx:rule:read' },
      },
      {
        path: 'cases',
        name: 'cases',
        component: () => import('@/views/CasesView.vue'),
        meta: { title: '风险案件处置与集团审批', permission: 'finx:case:read' },
      },
      {
        path: 'ai-assessments',
        name: 'ai-assessments',
        component: () => import('@/views/AIAssessmentsView.vue'),
        meta: { title: 'AI 智能风控研判与合规报告', permission: 'finx:ai:read' },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/credit-limits',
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
      return '/credit-limits'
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
    document.title = (to.meta.title as string) || 'FinanceX — EAOP 金融风控平台'
  }
})

export default router
