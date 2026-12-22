export function formatDateTime(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export function formatShortId(id?: string | null): string {
  if (!id) return '—'
  return id.length > 12 ? `${id.slice(0, 4)}…${id.slice(-8)}` : id
}

export const TENANT_TYPE_LABELS: Record<string, { label: string; tag: 'danger' | 'primary' | 'success' | 'info' }> = {
  PLATFORM: { label: '平台控制面', tag: 'danger' },
  GROUP_HQ: { label: '集团总部', tag: 'primary' },
  SUBSIDIARY: { label: '子公司', tag: 'success' },
}

export const ORG_TYPE_LABELS: Record<string, string> = {
  GROUP: '集团',
  SUBSIDIARY: '子公司',
  LEGAL_ENTITY: '法人主体',
  DEPARTMENT: '部门',
  COST_CENTER: '成本中心',
}

export const CHANGE_TYPE_LABELS: Record<string, { label: string; tag: 'primary' | 'warning' | 'danger' | 'info' }> = {
  PROMOTE_TO_HQ: { label: '子公司升职调入集团', tag: 'primary' },
  DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY: { label: '集团降职/空降至子公司', tag: 'danger' },
  TRANSFER_BETWEEN_SUBSIDIARIES: { label: '跨子公司平调', tag: 'warning' },
  ROLE_CHANGE_REQUEST: { label: '高敏角色变更审批', tag: 'info' },
}

export const LOGIN_EVENT_LABELS: Record<string, { label: string; tag: 'success' | 'danger' | 'warning' | 'info' }> = {
  LOGIN_SUCCESS: { label: '登录成功', tag: 'success' },
  LOGIN_FAILED: { label: '登录失败', tag: 'danger' },
  TOKEN_REFRESH: { label: '令牌轮换', tag: 'info' },
  TOKEN_REUSE_ALERT: { label: '重放盗用熔断', tag: 'danger' },
  LOGOUT: { label: '主动登出', tag: 'info' },
  TENANT_SWITCH: { label: '总部切换子公司', tag: 'warning' },
  SESSION_REVOKED: { label: '会话强制吊销', tag: 'warning' },
}

export const DATA_SCOPE_LABELS: Record<string, string> = {
  ALL_TENANT: '全租户数据',
  ORG_AND_CHILDREN: '本组织及下级',
  ORG_ONLY: '仅本组织',
  SELF_ONLY: '仅本人数据',
}
