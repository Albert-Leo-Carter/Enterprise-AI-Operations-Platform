import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'
import type { ConsoleNavItem } from '@/types/console'

/**
 * Mandatory 12 primary navigation modules of EAOP Enterprise Intelligence Center.
 */
export const CONSOLE_NAV_ITEMS: readonly ConsoleNavItem[] = [
  {
    path: '/dashboard',
    name: 'dashboard',
    label: '集团运营总览',
    group: 'COMMAND',
    icon: 'Odometer',
    keywords: ['驾驶舱', '总览', 'kpi', 'dashboard', '运营'],
  },
  {
    path: '/applications',
    name: 'applications',
    label: '业务系统中心',
    group: 'COMMAND',
    icon: 'Grid',
    keywords: ['reconcilex', '业务应用', '供应链', '工业', '金融', '资产'],
  },
  {
    path: '/ai-platform',
    name: 'ai-platform',
    label: 'AI 智能平台',
    group: 'AI_HUB',
    icon: 'Cpu',
    keywords: ['模型网关', 'model', 'llm', 'deepseek', 'qwen', 'gemini', 'claude', '路由'],
    badge: 'M3',
  },
  {
    path: '/agents',
    name: 'agents',
    label: 'Agent 工作空间',
    group: 'AI_HUB',
    icon: 'MagicStick',
    keywords: ['agent', '智能体', '工具', '工作空间'],
    badge: 'M4',
  },
  {
    path: '/orchestration',
    name: 'orchestration',
    label: '多 Agent 编排',
    group: 'AI_HUB',
    icon: 'Connection',
    keywords: ['langgraph', '多agent', '编排', '拓扑', '监控', '检查点'],
    badge: 'M5',
  },
  {
    path: '/knowledge',
    name: 'knowledge',
    label: '企业知识库',
    group: 'AI_HUB',
    icon: 'Collection',
    keywords: ['rag', '知识库', 'bm25', 'milvus', 'reranker', '向量', '检索', '记忆', 'memory', '工具目录', 'tool', 'mcp'],
    badge: 'M6',
  },
  {
    path: '/data-assets',
    name: 'data-assets',
    label: '数据资产中心',
    group: 'DATA_OPS',
    icon: 'Coin',
    keywords: ['数据', '连接器', '元数据', '血缘', '数据质量'],
  },
  {
    path: '/workflows',
    name: 'workflows',
    label: '工作流中心',
    group: 'DATA_OPS',
    icon: 'SetUp',
    keywords: ['工作流', '审批', '自动化', '定时任务'],
  },
  {
    path: '/tasks',
    name: 'tasks',
    label: '任务运行中心',
    group: 'DATA_OPS',
    icon: 'Tickets',
    keywords: ['任务', '运行队列', '失败重试', '日志'],
  },
  {
    path: '/analytics',
    name: 'analytics',
    label: '运营分析中心',
    group: 'DATA_OPS',
    icon: 'DataAnalysis',
    keywords: ['成本', 'token', '分析', '延迟', '成功率'],
  },
  {
    path: '/notifications',
    name: 'notifications',
    label: '统一通知中心',
    group: 'GOVERNANCE',
    icon: 'Bell',
    keywords: ['通知', '告警', '待办', '审批'],
  },
  {
    path: '/administration',
    name: 'administration',
    label: '集团管理中心',
    group: 'GOVERNANCE',
    icon: 'OfficeBuilding',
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
    keywords: ['iam', '组织', '用户', '角色', '权限', '审计', '子公司'],
  },
] as const

export const NAV_GROUP_LABELS: Record<ConsoleNavItem['group'], string> = {
  COMMAND: '集团指挥中枢',
  AI_HUB: 'AI 共享技术平台',
  DATA_OPS: '数据与运行中心',
  GOVERNANCE: '协作与集团治理',
}

export function useConsoleNavigation() {
  const auth = useAuthStore()

  const visibleNavItems = computed(() =>
    CONSOLE_NAV_ITEMS.filter((item) => !item.anyPerms || auth.hasAnyPermission(item.anyPerms))
  )

  const groupedNavItems = computed(() => {
    const groups: Array<{ key: ConsoleNavItem['group']; label: string; items: ConsoleNavItem[] }> = []
    const order: ConsoleNavItem['group'][] = ['COMMAND', 'AI_HUB', 'DATA_OPS', 'GOVERNANCE']
    for (const key of order) {
      const items = visibleNavItems.value.filter((i) => i.group === key)
      if (items.length > 0) {
        groups.push({ key, label: NAV_GROUP_LABELS[key], items })
      }
    }
    return groups
  })

  return {
    visibleNavItems,
    groupedNavItems,
  }
}
