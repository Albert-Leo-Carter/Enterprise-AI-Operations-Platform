import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { public: true, title: '集团统一登录' },
  },
  {
    path: '/',
    component: () => import('@/layouts/AdminLayout.vue'),
    redirect: '/dashboard',
    children: [
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/DashboardView.vue'),
        meta: { title: '集团运营总览' },
      },
      {
        path: 'organizations',
        name: 'organizations',
        component: () => import('@/views/OrganizationsView.vue'),
        meta: { title: '组织架构', anyPerms: ['iam:org:read'] },
      },
      {
        path: 'subsidiaries',
        name: 'subsidiaries',
        component: () => import('@/views/SubsidiariesView.vue'),
        meta: {
          title: '子公司管理',
          anyPerms: ['iam:group:switch_subsidiary', 'iam:platform:manage_tenants'],
        },
      },
      {
        path: 'users',
        name: 'users',
        component: () => import('@/views/UsersView.vue'),
        meta: { title: '用户管理', anyPerms: ['iam:user:read'] },
      },
      {
        path: 'roles',
        name: 'roles',
        component: () => import('@/views/RolesView.vue'),
        meta: { title: '角色管理', anyPerms: ['iam:role:read'] },
      },
      {
        path: 'permissions',
        name: 'permissions',
        component: () => import('@/views/PermissionsView.vue'),
        meta: { title: '权限管理', anyPerms: ['iam:role:read'] },
      },
      {
        path: 'personnel-changes',
        name: 'personnel-changes',
        component: () => import('@/views/PersonnelChangesView.vue'),
        meta: { title: '人员变更审批', anyPerms: ['iam:personnel_change:read'] },
      },
      {
        path: 'login-audit',
        name: 'login-audit',
        component: () => import('@/views/LoginAuditView.vue'),
        meta: { title: '登录审计', anyPerms: ['iam:login_log:read'] },
      },
      {
        path: 'security-audit',
        name: 'security-audit',
        component: () => import('@/views/SecurityAuditView.vue'),
        meta: { title: '安全审计', anyPerms: ['iam:audit_log:read'] },
      },
      {
        path: 'settings',
        name: 'settings',
        component: () => import('@/views/SystemSettingsView.vue'),
        meta: { title: '系统配置' },
      },
    ],
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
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
    ElMessage.warning('当前账号无权访问该模块（后端权限与租户隔离同步强制拦截）')
    return '/dashboard'
  }
  return true
})

export default router
