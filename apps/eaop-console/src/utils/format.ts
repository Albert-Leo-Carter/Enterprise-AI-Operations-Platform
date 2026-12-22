export function formatDateTime(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export function formatShortId(id?: string | null): string {
  if (!id) return '—'
  return id.length > 14 ? `${id.slice(0, 6)}…${id.slice(-6)}` : id
}

export const TENANT_TYPE_META: Record<
  string,
  { label: string; tone: 'danger' | 'primary' | 'success' | 'info' }
> = {
  PLATFORM: { label: '平台控制面', tone: 'danger' },
  GROUP_HQ: { label: '集团总部', tone: 'primary' },
  SUBSIDIARY: { label: '子公司', tone: 'success' },
}

export const CHANGE_TYPE_META: Record<string, string> = {
  PROMOTE_TO_HQ: '子公司升职调入集团',
  DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY: '集团降职/空降至子公司',
  TRANSFER_BETWEEN_SUBSIDIARIES: '跨子公司平调',
  ROLE_CHANGE_REQUEST: '高敏角色变更审批',
}

export const LOGIN_EVENT_META: Record<string, { label: string; tone: 'success' | 'danger' | 'warning' | 'info' }> = {
  LOGIN_SUCCESS: { label: '登录成功', tone: 'success' },
  LOGIN_FAILED: { label: '登录失败', tone: 'danger' },
  TOKEN_REFRESH: { label: '令牌轮换', tone: 'info' },
  TOKEN_REUSE_ALERT: { label: '重放熔断告警', tone: 'danger' },
  LOGOUT: { label: '安全登出', tone: 'info' },
  TENANT_SWITCH: { label: '总部切换子公司', tone: 'warning' },
  SESSION_REVOKED: { label: '会话吊销', tone: 'warning' },
}
