import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true, title: '企业登录', group: '身份认证' },
    },
    {
      path: '/',
      component: () => import('@/views/DashboardView.vue'),
      meta: { title: '业财对账指挥中心', group: '工作台总览' },
    },
    {
      path: '/data-sources',
      component: () => import('@/views/DataSourcesView.vue'),
      meta: { title: '数据源配置', group: '数据接入与标准化', anyPermissions: ['datasource:read'] },
    },
    {
      path: '/mapping-templates',
      component: () => import('@/views/MappingTemplatesView.vue'),
      meta: { title: '字段映射与试跑', group: '数据接入与标准化', anyPermissions: ['datasource:read'] },
    },
    {
      path: '/import-batches',
      component: () => import('@/views/ImportBatchesView.vue'),
      meta: { title: '账单导入与去重', group: '数据接入与标准化', anyPermissions: ['import:read'] },
    },
    {
      path: '/connectors',
      component: () => import('@/views/ConnectorsView.vue'),
      meta: { title: '自动化数据连接器', group: '数据接入与标准化', anyPermissions: ['datasource:read'] },
    },
    {
      path: '/recon-rules',
      component: () => import('@/views/ReconRulesView.vue'),
      meta: { title: '对账规则配置', group: '确定性对账引擎', anyPermissions: ['exception:read'] },
    },
    {
      path: '/recon-jobs',
      component: () => import('@/views/ReconJobsView.vue'),
      meta: { title: '对账任务与匹配', group: '确定性对账引擎', anyPermissions: ['exception:read'] },
    },
    {
      path: '/carryovers',
      component: () => import('@/views/CarryoversView.vue'),
      meta: { title: '跨期挂账台账', group: '确定性对账引擎', anyPermissions: ['exception:read'] },
    },
    {
      path: '/exceptions',
      component: () => import('@/views/ExceptionWorkbenchView.vue'),
      meta: { title: '异常与 AI 归因台', group: '异常闭环与风控', anyPermissions: ['exception:read'] },
    },
    {
      path: '/approvals',
      component: () => import('@/views/ApprovalCenterView.vue'),
      meta: {
        title: '分级审批中心',
        group: '异常闭环与风控',
        anyPermissions: ['approval:approve_l1', 'approval:approve_l2', 'audit_log:read'],
      },
    },
    {
      path: '/audit-logs',
      component: () => import('@/views/AuditLogsView.vue'),
      meta: { title: '审计追溯日志', group: '安全治理与配置', anyPermissions: ['audit_log:read'] },
    },
    {
      path: '/cold-archives',
      component: () => import('@/views/ColdArchiveOpsView.vue'),
      meta: { title: '冷归档与系统观测', group: '安全治理与配置', anyPermissions: ['audit_log:read'] },
    },
    {
      path: '/users',
      component: () => import('@/views/UsersSettingsView.vue'),
      meta: { title: '成员角色与风控策略', group: '安全治理与配置', anyPermissions: ['tenant:manage_users'] },
    },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (auth.isAuthenticated && !auth.profile) {
    await auth.hydrate()
  }
  if (!to.meta.public && !auth.isAuthenticated) {
    return '/login'
  }
  if (to.path === '/login' && auth.isAuthenticated) {
    return '/'
  }
  const requiredAny = to.meta.anyPermissions as string[] | undefined
  if (requiredAny && requiredAny.length > 0 && auth.isAuthenticated) {
    const allowed = requiredAny.some((perm) => auth.hasPermission(perm))
    if (!allowed) {
      return '/'
    }
  }
  return true
})

export default router
