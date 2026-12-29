import type { UserRoleBindingSummary } from '@/types/iam'

export type DataScopeCode = 'ALL_TENANT' | 'ORG_AND_CHILDREN' | 'ORG_ONLY' | 'SELF_ONLY'

export interface RoleBindingPayload {
  role_code: string
  org_unit_id: string | null
  data_scope: DataScopeCode
  expires_at: string | null
}

export interface EditableRoleBinding {
  _key: string
  role_code: string
  org_unit_id: string | null
  data_scope: DataScopeCode
  expires_at: Date | string | null
}

export interface RoleBindingChangeEntry {
  key: string
  role_code: string
  before?: RoleBindingPayload
  after?: RoleBindingPayload
  changes: string[]
  isEscalation: boolean
}

export interface RoleBindingDiffSummary {
  added: RoleBindingChangeEntry[]
  removed: RoleBindingChangeEntry[]
  modified: RoleBindingChangeEntry[]
  unchangedCount: number
  escalationWarnings: string[]
  hasChanges: boolean
}

const DATA_SCOPE_RANK: Record<string, number> = {
  SELF_ONLY: 1,
  ORG_ONLY: 2,
  ORG_AND_CHILDREN: 3,
  ALL_TENANT: 4,
}

const VALID_SCOPES = new Set<DataScopeCode>(['ALL_TENANT', 'ORG_AND_CHILDREN', 'ORG_ONLY', 'SELF_ONLY'])

let _rowCounter = 0

export function createEmptyRoleBinding(defaultOrgUnitId: string | null = null): EditableRoleBinding {
  _rowCounter += 1
  return {
    _key: `rb_new_${_rowCounter}`,
    role_code: '',
    org_unit_id: defaultOrgUnitId || null,
    data_scope: defaultOrgUnitId ? 'ORG_ONLY' : 'ALL_TENANT',
    expires_at: null,
  }
}

export function normalizeDataScope(raw: string | null | undefined): DataScopeCode {
  if (raw && VALID_SCOPES.has(raw as DataScopeCode)) {
    return raw as DataScopeCode
  }
  return 'ALL_TENANT'
}

const LOCAL_DATETIME_RE =
  /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?$/

/**
 * Parse a backend UTC ISO string, local datetime string, or Date into a local Date instance
 * suitable for Element Plus `<el-date-picker>` echo without timezone drift.
 */
export function parseExpiryToLocalDate(value: Date | string | null | undefined): Date | null {
  if (value === null || value === undefined || value === '') return null
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : new Date(value.getTime())
  }
  const trimmed = value.trim()
  if (!trimmed) return null
  const localMatch = LOCAL_DATETIME_RE.exec(trimmed)
  if (localMatch) {
    const [, y, mo, d, h, mi, s = '0', ms = '0'] = localMatch
    const parsed = new Date(
      Number(y),
      Number(mo) - 1,
      Number(d),
      Number(h),
      Number(mi),
      Number(s),
      Number(ms.padEnd(3, '0'))
    )
    return Number.isNaN(parsed.getTime()) ? null : parsed
  }
  const parsed = new Date(trimmed)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

/**
 * Convert an editable expiry value (local Date or string) into a single canonical UTC ISO string
 * via `toISOString()` right before API submission.
 */
export function serializeExpiryToUtcIso(value: Date | string | null | undefined): string | null {
  const dt = parseExpiryToLocalDate(value)
  return dt ? dt.toISOString() : null
}

export function toEditableRoleBindings(bindings: UserRoleBindingSummary[]): EditableRoleBinding[] {
  return bindings.map((b, idx) => ({
    _key: `rb_${idx}_${b.role_code}_${b.org_unit_id ?? 'global'}`,
    role_code: b.role_code,
    org_unit_id: b.org_unit_id ?? null,
    data_scope: normalizeDataScope(b.data_scope),
    expires_at: parseExpiryToLocalDate(b.expires_at),
  }))
}

export function bindingIdentityKey(b: Pick<RoleBindingPayload, 'role_code' | 'org_unit_id'>): string {
  return `${b.role_code.trim().toUpperCase()}::${b.org_unit_id || '*'}`
}

export function validateEditableRoleBindings(rows: EditableRoleBinding[]): string | null {
  if (!rows.length) {
    return '请至少保留一条有效角色绑定'
  }
  const seen = new Set<string>()
  for (let i = 0; i < rows.length; i += 1) {
    const r = rows[i]
    const code = (r.role_code || '').trim().toUpperCase()
    if (!code) {
      return `第 ${i + 1} 行尚未选择角色`
    }
    if (!VALID_SCOPES.has(r.data_scope)) {
      return `第 ${i + 1} 行数据范围非法：${r.data_scope}`
    }
    const key = bindingIdentityKey({ role_code: code, org_unit_id: r.org_unit_id || null })
    if (seen.has(key)) {
      return `角色 ${code} 在同一组织范围下存在重复绑定，请去重后再保存`
    }
    seen.add(key)
  }
  return null
}

export function buildRoleBindingsPayload(rows: EditableRoleBinding[]): RoleBindingPayload[] {
  return rows.map((r) => ({
    role_code: r.role_code.trim().toUpperCase(),
    org_unit_id: r.org_unit_id && r.org_unit_id.trim() ? r.org_unit_id.trim() : null,
    data_scope: normalizeDataScope(r.data_scope),
    expires_at: serializeExpiryToUtcIso(r.expires_at),
  }))
}

function normalizeExpiryEpoch(val: Date | string | null | undefined): number | null {
  const dt = parseExpiryToLocalDate(val)
  return dt ? dt.getTime() : null
}

function sameExpiry(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a && !b) return true
  const ea = normalizeExpiryEpoch(a)
  const eb = normalizeExpiryEpoch(b)
  if (ea !== null && eb !== null) {
    return ea === eb
  }
  return (a || null) === (b || null)
}

export function diffRoleBindings(
  beforeList: UserRoleBindingSummary[],
  afterRows: EditableRoleBinding[],
  orgNameLookup?: (orgId: string | null) => string
): RoleBindingDiffSummary {
  const orgLabel = (id: string | null) => {
    if (!id) return '全租户(不限组织)'
    return orgNameLookup ? orgNameLookup(id) : id
  }

  const beforePayloads: RoleBindingPayload[] = beforeList.map((b) => ({
    role_code: b.role_code.trim().toUpperCase(),
    org_unit_id: b.org_unit_id ?? null,
    data_scope: normalizeDataScope(b.data_scope),
    expires_at: b.expires_at ?? null,
  }))
  const afterPayloads = buildRoleBindingsPayload(afterRows.filter((r) => Boolean(r.role_code && r.role_code.trim())))

  const beforeByKey = new Map<string, RoleBindingPayload>()
  for (const b of beforePayloads) {
    beforeByKey.set(bindingIdentityKey(b), b)
  }
  const afterByKey = new Map<string, RoleBindingPayload>()
  for (const a of afterPayloads) {
    afterByKey.set(bindingIdentityKey(a), a)
  }

  const added: RoleBindingChangeEntry[] = []
  const removed: RoleBindingChangeEntry[] = []
  const modified: RoleBindingChangeEntry[] = []
  const escalationWarnings: string[] = []
  let unchangedCount = 0

  for (const [k, after] of afterByKey.entries()) {
    const before = beforeByKey.get(k)
    if (!before) {
      // Check if the same role existed previously with a narrower org_unit_id (org scope cleared -> tenant-wide)
      const prevSameRole = beforePayloads.filter((b) => b.role_code === after.role_code)
      const clearedOrg = prevSameRole.some((b) => b.org_unit_id !== null && after.org_unit_id === null)
      const widenedFromSameRole = prevSameRole.some(
        (b) => (DATA_SCOPE_RANK[after.data_scope] || 0) > (DATA_SCOPE_RANK[b.data_scope] || 0)
      )
      const removedExpiry = prevSameRole.some((b) => b.expires_at !== null && after.expires_at === null)
      const isEscalation = clearedOrg || widenedFromSameRole || removedExpiry
      if (clearedOrg) {
        escalationWarnings.push(`角色 ${after.role_code} 的组织限制已被清除为全租户范围`)
      }
      if (widenedFromSameRole) {
        escalationWarnings.push(`角色 ${after.role_code} 的数据范围已扩大为 ${after.data_scope}`)
      }
      if (removedExpiry) {
        escalationWarnings.push(`角色 ${after.role_code} 的临时过期时间已被移除（变为长期有效）`)
      }
      added.push({
        key: k,
        role_code: after.role_code,
        after,
        changes: [
          `新增：组织=${orgLabel(after.org_unit_id)}，范围=${after.data_scope}，到期=${after.expires_at || '长期有效'}`,
        ],
        isEscalation,
      })
      continue
    }

    const changes: string[] = []
    let isEscalation = false
    if (before.data_scope !== after.data_scope) {
      changes.push(`数据范围：${before.data_scope} → ${after.data_scope}`)
      if ((DATA_SCOPE_RANK[after.data_scope] || 0) > (DATA_SCOPE_RANK[before.data_scope] || 0)) {
        isEscalation = true
        escalationWarnings.push(`角色 ${after.role_code} 数据范围扩大：${before.data_scope} → ${after.data_scope}`)
      }
    }
    if (!sameExpiry(before.expires_at, after.expires_at)) {
      changes.push(`到期时间：${before.expires_at || '长期有效'} → ${after.expires_at || '长期有效'}`)
      const prevEpoch = normalizeExpiryEpoch(before.expires_at)
      const nextEpoch = normalizeExpiryEpoch(after.expires_at)
      if (prevEpoch !== null && (nextEpoch === null || nextEpoch > prevEpoch)) {
        isEscalation = true
        escalationWarnings.push(
          `角色 ${after.role_code} 临时权限期限延长/变为永久（${before.expires_at} → ${after.expires_at || '长期有效'}）`
        )
      }
    }

    if (changes.length > 0) {
      modified.push({ key: k, role_code: after.role_code, before, after, changes, isEscalation })
    } else {
      unchangedCount += 1
    }
  }

  for (const [k, before] of beforeByKey.entries()) {
    if (!afterByKey.has(k)) {
      removed.push({
        key: k,
        role_code: before.role_code,
        before,
        changes: [
          `移除：组织=${orgLabel(before.org_unit_id)}，范围=${before.data_scope}，到期=${before.expires_at || '长期有效'}`,
        ],
        isEscalation: false,
      })
    }
  }

  return {
    added,
    removed,
    modified,
    unchangedCount,
    escalationWarnings: Array.from(new Set(escalationWarnings)),
    hasChanges: added.length > 0 || removed.length > 0 || modified.length > 0,
  }
}
