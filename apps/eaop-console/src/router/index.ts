import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'

export const consoleRoutes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/login/LoginView.vue'),
    meta: { public: true, title: 'EAOP 集团统一登录' },
  },
  {
    path: '/',
    component: () => import('@/layouts/ConsoleLayout.vue'),
    redirect: '/dashboard',
    children: [
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/dashboard/DashboardView.vue'),
        meta: { title: '集团运营总览' },
      },
      {
        path: 'applications',
        name: 'applications',
        component: () => import('@/views/applications/ApplicationsView.vue'),
        meta: { title: '业务系统中心' },
      },
      {
        path: 'ai-platform',
        name: 'ai-platform',
        component: () => import('@/views/ai-platform/AiPlatformView.vue'),
        meta: { title: 'AI 智能平台' },
      },
      {
        path: 'agents',
        name: 'agents',
        component: () => import('@/views/agents/AgentsView.vue'),
        meta: { title: 'Agent 工作空间' },
      },
      {
        path: 'orchestration',
        name: 'orchestration',
        component: () => import('@/views/orchestration/OrchestrationView.vue'),
        meta: { title: '多 Agent 编排' },
      },
      {
        path: 'knowledge',
        name: 'knowledge',
        component: () => import('@/views/knowledge/KnowledgeView.vue'),
        meta: { title: '企业知识库' },
      },
      {
        path: 'data-assets',
        name: 'data-assets',
        component: () => import('@/views/data-assets/DataAssetsView.vue'),
        meta: { title: '数据资产中心' },
      },
      {
        path: 'workflows',
        name: 'workflows',
        component: () => import('@/views/workflows/WorkflowsView.vue'),
        meta: { title: '工作流中心' },
      },
      {
        path: 'tasks',
        name: 'tasks',
        component: () => import('@/views/tasks/TasksView.vue'),
        meta: { title: '任务运行中心' },
      },
      {
        path: 'analytics',
        name: 'analytics',
        component: () => import('@/views/analytics/AnalyticsView.vue'),
        meta: { title: '运营分析中心' },
      },
      {
        path: 'notifications',
        name: 'notifications',
        component: () => import('@/views/notifications/NotificationsView.vue'),
        meta: { title: '统一通知中心' },
      },
      {
        path: 'administration',
        name: 'administration',
        component: () => import('@/views/administration/AdministrationView.vue'),
        meta: {
          title: '集团管理中心',
          anyPerms: [
            'iam:org:read',
            'iam:user:read',
            'iam:role:read',
            'iam:audit_log:read',
            'iam:login_log:read',
            'iam:personnel_change:read',
            'iam:group:switch_subsidiary',
            'iam:platform:manage_tenants',
          ],
        },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/dashboard',
  },
]

export function createConsoleRouter() {
  const router = createRouter({
    history: createWebHistory(),
    routes: consoleRoutes,
  })

  router.beforeEach(async (to) => {
    const auth = useAuthStore()
    if (to.meta.public) {
      if (auth.isAuthenticated) {
        if (!auth.hydrated) await auth.hydrate()
        if (auth.isAuthenticated) return '/dashboard'
      }
      return true
    }

    if (!auth.isAuthenticated) {
      return { path: '/login', query: { redirect: to.fullPath } }
    }
    if (!auth.hydrated || !auth.profile) {
      await auth.hydrate()
      if (!auth.isAuthenticated) {
        return { path: '/login', query: { redirect: to.fullPath } }
      }
    }

    const anyPerms = to.meta.anyPerms as string[] | undefined
    if (anyPerms && anyPerms.length > 0 && !auth.hasAnyPermission(anyPerms)) {
      ElMessage.warning('当前账号无权访问该集团治理模块（后端权限同步强制校验）')
      return '/dashboard'
    }
    return true
  })

  return router
}

const router = createConsoleRouter()
export default router
