import type { MoneyString } from '@/types/api'

export type BadgeTone = 'blue' | 'green' | 'amber' | 'red' | 'gray' | 'purple'

export interface LabelMeta {
  label: string
  tone: BadgeTone
}

const SYSTEM_TYPE_MAP: Record<string, LabelMeta> = {
  ORDER: { label: '电商订单系统', tone: 'blue' },
  PAYMENT: { label: '支付渠道系统', tone: 'purple' },
  ERP: { label: 'ERP 业财系统', tone: 'amber' },
}

const INGEST_MODE_MAP: Record<string, LabelMeta> = {
  FILE: { label: '文件账单', tone: 'gray' },
  API: { label: 'API 直连', tone: 'blue' },
  SFTP: { label: 'SFTP 定时拉取', tone: 'purple' },
}

const RECON_SCOPE_MAP: Record<string, LabelMeta> = {
  ORDER_PAYMENT: { label: '订单 vs 支付', tone: 'blue' },
  ORDER_ERP: { label: '订单 vs ERP', tone: 'purple' },
  PAYMENT_ERP: { label: '支付 vs ERP', tone: 'amber' },
  THREE_WAY: { label: '三方联合核对', tone: 'green' },
}

const JOB_STATUS_MAP: Record<string, LabelMeta> = {
  PENDING: { label: '排队等待', tone: 'gray' },
  RUNNING: { label: '对账执行中', tone: 'blue' },
  COMPLETED: { label: '对账完成', tone: 'green' },
  PARTIAL_FAILED: { label: '部分异常', tone: 'amber' },
  FAILED: { label: '执行失败', tone: 'red' },
}

const BATCH_STATUS_MAP: Record<string, LabelMeta> = {
  UPLOADED: { label: '已上传排队', tone: 'gray' },
  PARSING: { label: '标准化解析中', tone: 'blue' },
  PROCESSING: { label: '标准化中', tone: 'blue' },
  COMPLETED: { label: '已完成', tone: 'green' },
  FAILED: { label: '导入失败', tone: 'red' },
  SUPERSEDED: { label: '已被覆盖重导', tone: 'gray' },
}

const EXCEPTION_TYPE_MAP: Record<string, LabelMeta> = {
  MISSING_LEFT: { label: '基准侧缺失', tone: 'red' },
  MISSING_RIGHT: { label: '核对侧缺失', tone: 'red' },
  MISSING_THIRD: { label: 'ERP 侧缺失', tone: 'red' },
  AMOUNT_DIFF: { label: '金额差异', tone: 'amber' },
  STATUS_DIFF: { label: '状态冲突', tone: 'purple' },
  DUPLICATE_DATA: { label: '重复数据冲突', tone: 'red' },
  DUPLICATE: { label: '重复数据冲突', tone: 'red' },
  CROSS_PERIOD: { label: '跨期在途', tone: 'blue' },
  THREE_WAY_MISMATCH: { label: '三方高危冲突', tone: 'red' },
  AMBIGUOUS_MATCH: { label: '疑似待确认匹配', tone: 'amber' },
}

const SEVERITY_MAP: Record<string, LabelMeta> = {
  CRITICAL: { label: '紧急', tone: 'red' },
  HIGH: { label: '高危', tone: 'red' },
  MEDIUM: { label: '中危', tone: 'amber' },
  LOW: { label: '低危', tone: 'gray' },
}

const EXCEPTION_STATUS_MAP: Record<string, LabelMeta> = {
  OPEN: { label: '待排查', tone: 'red' },
  AI_ANALYZED: { label: 'AI 已归因', tone: 'purple' },
  PROPOSED: { label: '已提处置', tone: 'blue' },
  PENDING_APPROVAL: { label: '审批中', tone: 'amber' },
  PENDING_REVERIFY: { label: '已批待复核', tone: 'blue' },
  APPROVED: { label: '已批待复核', tone: 'blue' },
  CARRIED_OVER: { label: '已转跨期挂账', tone: 'blue' },
  CLOSED_VERIFIED: { label: '复核平账', tone: 'green' },
  REJECTED: { label: '审批驳回', tone: 'red' },
}

const ACTION_TYPE_MAP: Record<string, LabelMeta> = {
  WRITE_OFF_FEE: { label: '手续费差异核销', tone: 'blue' },
  MANUAL_ADJUSTMENT: { label: '手工财务调账', tone: 'amber' },
  MARK_CROSS_PERIOD: { label: '确认跨期挂账', tone: 'blue' },
  IGNORE_DUPLICATE: { label: '确认重复忽略', tone: 'gray' },
  REQUEST_REIMPORT: { label: '要求重导账单', tone: 'purple' },
  TRIGGER_ERP_SYNC: { label: '授权补推 ERP（高危）', tone: 'red' },
  ESCALATE_MANUAL_INVESTIGATION: { label: '升级人工深度排查', tone: 'red' },
}

const RISK_LEVEL_MAP: Record<string, LabelMeta> = {
  LOW: { label: '低风险 (L1)', tone: 'green' },
  MEDIUM: { label: '中风险 (L1+凭证)', tone: 'amber' },
  HIGH: { label: '高风险 (L1+L2 双复核)', tone: 'red' },
}

const RESOLUTION_STATUS_MAP: Record<string, LabelMeta> = {
  PENDING_L1: { label: '待 L1 初审', tone: 'amber' },
  PENDING_L2: { label: '待 L2 终审', tone: 'red' },
  PENDING_APPROVAL: { label: '待审批', tone: 'amber' },
  APPROVED: { label: '已批准待复核', tone: 'blue' },
  VERIFIED: { label: '已复核闭环', tone: 'green' },
  EXECUTED: { label: '已执行闭环', tone: 'green' },
  PARTIALLY_APPLIED: { label: '部分调账待续', tone: 'amber' },
  VERIFY_FAILED: { label: '复核未通过', tone: 'red' },
  VOIDED: { label: '已作废', tone: 'gray' },
  REJECTED: { label: '已驳回', tone: 'red' },
}

const CARRYOVER_STATUS_MAP: Record<string, LabelMeta> = {
  OPEN_CARRYOVER: { label: '在途待核销', tone: 'amber' },
  SETTLED: { label: '已自动跨期冲销', tone: 'green' },
  EXPIRED_UNSETTLED: { label: '超期未达预警', tone: 'red' },
  CANCELLED: { label: '已退回人工排查', tone: 'gray' },
}

const MATCH_RELATION_MAP: Record<string, LabelMeta> = {
  ONE_TO_ONE: { label: '1:1 精确匹配', tone: 'green' },
  ONE_TO_MANY: { label: '1:N 拆单匹配', tone: 'blue' },
  MANY_TO_ONE: { label: 'N:1 合并匹配', tone: 'purple' },
  SUBSET_CANDIDATE: { label: '子集和候选', tone: 'amber' },
  '1_TO_1': { label: '1:1 精确匹配', tone: 'green' },
  '1_TO_N': { label: '1:N 拆单匹配', tone: 'blue' },
  'N_TO_1': { label: 'N:1 合并匹配', tone: 'purple' },
  THREE_WAY: { label: '三方联合匹配', tone: 'green' },
  CARRYOVER: { label: '跨期冲销匹配', tone: 'amber' },
}

const MATCH_STATUS_MAP: Record<string, LabelMeta> = {
  EXACT_MATCH: { label: '精确一致', tone: 'green' },
  TOLERANCE_MATCH: { label: '容差平账', tone: 'blue' },
  AMOUNT_DIFF: { label: '金额差异', tone: 'red' },
  STATUS_DIFF: { label: '状态冲突', tone: 'purple' },
  CANDIDATE_PENDING: { label: '待人工确认', tone: 'amber' },
  MATCHED: { label: '完全一致', tone: 'green' },
  MATCHED_WITH_TOLERANCE: { label: '容差平账', tone: 'blue' },
  DIFF: { label: '存在差异', tone: 'red' },
  STATUS_CONFLICT: { label: '状态冲突', tone: 'purple' },
}

const DUPLICATE_FLAG_MAP: Record<string, LabelMeta> = {
  NONE: { label: '唯一有效', tone: 'green' },
  UNIQUE: { label: '唯一有效', tone: 'green' },
  EXACT_DUP: { label: '完全重复隔离', tone: 'amber' },
  KEY_CONFLICT: { label: '业务键冲突', tone: 'red' },
}

const ROLE_MAP: Record<string, LabelMeta> = {
  TENANT_ADMIN: { label: '租户管理员', tone: 'purple' },
  RECON_OPERATOR: { label: '对账专员', tone: 'blue' },
  FINANCE_APPROVER: { label: 'L1 财务初审', tone: 'amber' },
  SENIOR_APPROVER: { label: 'L2 财务终审', tone: 'red' },
  OPS_VIEWER: { label: '业务观察员', tone: 'gray' },
  AUDITOR: { label: '合规审计员', tone: 'gray' },
  SYSTEM_AI_AGENT: { label: 'AI 归因代理', tone: 'blue' },
}

const ACTOR_TYPE_MAP: Record<string, LabelMeta> = {
  USER: { label: '用户操作', tone: 'blue' },
  SYSTEM: { label: '系统引擎', tone: 'gray' },
  AI_AGENT: { label: 'AI 代理', tone: 'purple' },
}

const RESOURCE_TYPE_MAP: Record<string, string> = {
  user: '成员账号',
  tenant: '租户配置',
  data_source: '数据源',
  field_mapping_template: '字段映射模板',
  import_batch: '账单导入批次',
  reconciliation_rule: '对账规则',
  reconciliation_job: '对账任务',
  reconciliation_exception: '对账异常',
  exception_cluster: '异常聚类',
  exception_resolution: '单笔处置单',
  batch_resolution: '批量处置单',
  cross_period_carryover: '跨期挂账单',
  data_connector: '自动化连接器',
  connector_run: '连接器拉取任务',
  cold_archive_record: '冷归档台账',
  endpoint: 'API 鉴权网关',
}

const AUDIT_ACTION_MAP: Record<string, LabelMeta> = {
  USER_LOGIN: { label: '用户登录', tone: 'blue' },
  USER_LOGOUT: { label: '退出登录', tone: 'gray' },
  USER_CREATED: { label: '创建租户成员', tone: 'green' },
  USER_UPDATED: { label: '更新成员权限/状态', tone: 'amber' },
  TENANT_BOOTSTRAPPED: { label: '初始化租户', tone: 'purple' },
  TENANT_REGISTERED: { label: '注册新租户', tone: 'purple' },
  TENANT_APPROVAL_POLICY_UPDATED: { label: '调整分级审批阈值', tone: 'amber' },
  DATA_SOURCE_CREATED: { label: '新增数据源', tone: 'green' },
  DATA_SOURCE_UPDATED: { label: '更新/启停数据源', tone: 'amber' },
  MAPPING_TEMPLATE_CREATED: { label: '创建字段映射模板', tone: 'green' },
  MAPPING_TEMPLATE_UPDATED: { label: '更新/启停映射模板', tone: 'amber' },
  IMPORT_BATCH_UPLOADED: { label: '上传账单文件', tone: 'blue' },
  IMPORT_BATCH_COMPLETED: { label: '账单标准化完成', tone: 'green' },
  IMPORT_BATCH_FAILED: { label: '账单导入失败', tone: 'red' },
  RECON_RULE_CREATED: { label: '创建对账规则', tone: 'green' },
  RECON_RULE_UPDATED: { label: '更新/启停对账规则', tone: 'amber' },
  RECON_JOB_CREATED: { label: '发起对账任务', tone: 'blue' },
  RECON_JOB_COMPLETED: { label: '对账任务完成', tone: 'green' },
  RECON_JOB_FAILED: { label: '对账任务失败', tone: 'red' },
  AI_EXCEPTION_ANALYZED: { label: '单笔 AI 归因完成', tone: 'purple' },
  EXCEPTION_AI_ANALYZED: { label: '单笔 AI 归因完成', tone: 'purple' },
  EXCEPTION_CLUSTERS_COMPUTED: { label: '生成异常聚类', tone: 'blue' },
  AI_CLUSTER_ANALYZED: { label: '聚类 AI 归因完成', tone: 'purple' },
  RESOLUTION_PROPOSED: { label: '提交单笔处置单', tone: 'blue' },
  RESOLUTION_APPROVED_L1: { label: 'L1 初审通过', tone: 'green' },
  RESOLUTION_APPROVED_L2: { label: 'L2 终审通过', tone: 'green' },
  RESOLUTION_REJECTED: { label: '单笔处置驳回', tone: 'red' },
  RESOLUTION_VOIDED: { label: '作废单笔处置单', tone: 'amber' },
  RESOLUTION_REVERIFIED: { label: '单笔复核闭环', tone: 'green' },
  BATCH_RESOLUTION_PROPOSED: { label: '提交批量处置单', tone: 'blue' },
  BATCH_RESOLUTION_APPROVED_L1: { label: '批量 L1 初审通过', tone: 'green' },
  BATCH_RESOLUTION_APPROVED_L2: { label: '批量 L2 终审通过', tone: 'green' },
  BATCH_RESOLUTION_REJECTED: { label: '批量处置驳回', tone: 'red' },
  BATCH_RESOLUTION_REVERIFIED: { label: '批量复核闭环', tone: 'green' },
  CARRYOVER_OPENED: { label: '入池跨期挂账', tone: 'blue' },
  CARRYOVER_AUTO_SETTLED: { label: '跨期自动冲销', tone: 'green' },
  CARRYOVER_EXPIRED: { label: '跨期超期预警', tone: 'red' },
  CARRYOVER_REOPENED_TO_EXCEPTION: { label: '退回挂账至异常台', tone: 'amber' },
  CONNECTOR_CREATED: { label: '创建自动化连接器', tone: 'green' },
  CONNECTOR_UPDATED: { label: '更新连接器/轮换密钥', tone: 'amber' },
  CONNECTOR_RUN_TRIGGERED: { label: '触发连接器拉取', tone: 'blue' },
  CONNECTOR_RUN_COMPLETED: { label: '连接器拉取完成', tone: 'green' },
  CONNECTOR_RUN_FAILED: { label: '连接器拉取异常', tone: 'red' },
  WEBHOOK_INGESTED: { label: '签名 Webhook 入库', tone: 'purple' },
  BATCH_COLD_ARCHIVED: { label: '批次 ZSTD 冷归档', tone: 'green' },
  COLD_ARCHIVE_HOT_PRUNED: { label: '冷归档后清理热文件', tone: 'gray' },
  COLD_ARCHIVE_FAILED: { label: '冷归档执行失败', tone: 'red' },
  COLD_ARCHIVE_VERIFIED: { label: 'DuckDB 冷归档复核通过', tone: 'green' },
  COLD_ARCHIVE_VERIFY_FAILED: { label: '冷归档完整性告警', tone: 'red' },
  PERMISSION_DENIED: { label: '越权拦截告警', tone: 'red' },
}

const CONNECTOR_TYPE_MAP: Record<string, LabelMeta> = {
  SFTP: { label: 'SFTP 定时拉取', tone: 'purple' },
  HTTP_API: { label: 'HTTP API 拉取', tone: 'blue' },
  WEBHOOK: { label: 'HMAC Webhook', tone: 'green' },
}

const CONNECTOR_RUN_STATUS_MAP: Record<string, LabelMeta> = {
  PENDING: { label: '排队等待', tone: 'gray' },
  RUNNING: { label: '拉取中', tone: 'blue' },
  COMPLETED: { label: '拉取完成', tone: 'green' },
  PARTIAL_FAILED: { label: '部分失败（可续拉）', tone: 'amber' },
  FAILED: { label: '执行失败', tone: 'red' },
}

const TRIGGER_MODE_MAP: Record<string, LabelMeta> = {
  SCHEDULED: { label: 'Cron 定时', tone: 'blue' },
  MANUAL: { label: '手动触发', tone: 'gray' },
  WEBHOOK: { label: '实时推送', tone: 'green' },
  RETRY: { label: '断点续拉', tone: 'amber' },
}

const ARCHIVE_STATUS_MAP: Record<string, LabelMeta> = {
  VERIFIED: { label: '已校验归档', tone: 'green' },
  ARCHIVING: { label: '归档中', tone: 'blue' },
  FAILED: { label: '校验失败', tone: 'red' },
}

const RISK_PATTERN_MAP: Record<string, LabelMeta> = {
  PAID_BUT_ERP_FULFILLMENT_MISSING: { label: '已收款漏推 ERP', tone: 'red' },
  NO_PAYMENT_RECORD_BUT_ERP_SHIPPED: { label: '未收款已发货', tone: 'red' },
  PAYMENT_REFUNDED_BUT_ERP_SHIPPED: { label: '已退款仍发货', tone: 'red' },
  ORDER_CANCELLED_OR_REFUNDED_BUT_ERP_SHIPPED: { label: '已取消仍发货', tone: 'red' },
  UNPAID_BUT_ERP_SHIPPED: { label: '未收款已发货', tone: 'red' },
  REFUNDED_BUT_ERP_NOT_RETURNED: { label: '已退款未退库', tone: 'red' },
  CANCELLED_BUT_PAID: { label: '已取消仍扣款', tone: 'red' },
  THREE_WAY_AMOUNT_MISMATCH: { label: '三方金额不一致', tone: 'amber' },
  THREE_WAY_STATUS_CONFLICT: { label: '三方状态冲突', tone: 'purple' },
}

const STANDARD_STATUS_MAP: Record<string, LabelMeta> = {
  PAID: { label: '已支付', tone: 'green' },
  REFUNDED: { label: '已退款', tone: 'amber' },
  CANCELLED: { label: '已取消', tone: 'gray' },
  PENDING: { label: '处理中', tone: 'blue' },
  SHIPPED: { label: '已发货', tone: 'blue' },
  COMPLETED: { label: '已完成', tone: 'green' },
}

function lookup(map: Record<string, LabelMeta>, key: string | null | undefined): LabelMeta {
  if (!key) return { label: '-', tone: 'gray' }
  return map[key] ?? { label: key, tone: 'gray' }
}

export const getSystemTypeMeta = (v?: string | null) => lookup(SYSTEM_TYPE_MAP, v)
export const getIngestModeMeta = (v?: string | null) => lookup(INGEST_MODE_MAP, v)
export const getReconScopeMeta = (v?: string | null) => lookup(RECON_SCOPE_MAP, v)
export const getJobStatusMeta = (v?: string | null) => lookup(JOB_STATUS_MAP, v)
export const getBatchStatusMeta = (v?: string | null) => lookup(BATCH_STATUS_MAP, v)
export const getExceptionTypeMeta = (v?: string | null) => lookup(EXCEPTION_TYPE_MAP, v)
export const getSeverityMeta = (v?: string | null) => lookup(SEVERITY_MAP, v)
export const getExceptionStatusMeta = (v?: string | null) => lookup(EXCEPTION_STATUS_MAP, v)
export const getActionTypeMeta = (v?: string | null) => lookup(ACTION_TYPE_MAP, v)
export const getRiskLevelMeta = (v?: string | null) => lookup(RISK_LEVEL_MAP, v)
export const getResolutionStatusMeta = (v?: string | null) => lookup(RESOLUTION_STATUS_MAP, v)
export const getCarryoverStatusMeta = (v?: string | null) => lookup(CARRYOVER_STATUS_MAP, v)
export const getMatchRelationMeta = (v?: string | null) => lookup(MATCH_RELATION_MAP, v)
export const getMatchStatusMeta = (v?: string | null) => lookup(MATCH_STATUS_MAP, v)
export const getRoleMeta = (v?: string | null) => lookup(ROLE_MAP, v)
export const getActorTypeMeta = (v?: string | null) => lookup(ACTOR_TYPE_MAP, v)
export const getAuditActionMeta = (v?: string | null) => lookup(AUDIT_ACTION_MAP, v)
export const getStandardStatusMeta = (v?: string | null) => lookup(STANDARD_STATUS_MAP, v)
export const getDuplicateFlagMeta = (v?: string | null) => lookup(DUPLICATE_FLAG_MAP, v)
export const getConnectorTypeMeta = (v?: string | null) => lookup(CONNECTOR_TYPE_MAP, v)
export const getConnectorRunStatusMeta = (v?: string | null) => lookup(CONNECTOR_RUN_STATUS_MAP, v)
export const getTriggerModeMeta = (v?: string | null) => lookup(TRIGGER_MODE_MAP, v)
export const getArchiveStatusMeta = (v?: string | null) => lookup(ARCHIVE_STATUS_MAP, v)
export const getRiskPatternMeta = (v?: string | null) => lookup(RISK_PATTERN_MAP, v)

export function formatBytes(bytes?: number | null): string {
  const n = Number(bytes ?? 0)
  if (!Number.isFinite(n) || n <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let val = n
  let idx = 0
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024
    idx++
  }
  return `${val >= 100 || idx === 0 ? val.toFixed(0) : val.toFixed(2)} ${units[idx]}`
}

export function getResourceTypeLabel(v?: string | null): string {
  if (!v) return '-'
  return RESOURCE_TYPE_MAP[v] ?? v
}

export function formatDateTime(iso?: string | null): string {
  if (!iso) return '-'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export function formatShortDate(iso?: string | null): string {
  if (!iso) return '-'
  return iso.slice(0, 10)
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * Distinguishable short ID formatter.
 * Because backend IDs use time-ordered UUIDv7, the first 8 hex chars share the same timestamp
 * prefix within ~17 minutes; showing the random tail (e.g. `01a2…9f3c`) guarantees uniqueness.
 */
export function formatShortId(id?: string | null, len = 10): string {
  if (!id) return '-'
  const trimmed = id.trim()
  if (UUID_RE.test(trimmed)) {
    return `${trimmed.slice(0, 4)}…${trimmed.slice(-6)}`
  }
  return trimmed.length > len ? `${trimmed.slice(0, len)}…` : trimmed
}

/**
 * Pure string-based exact money formatter (no float conversion).
 */
export function formatMoney(amount?: MoneyString | null, currency = '¥', decimals = 2): string {
  const raw = (amount ?? '0').trim()
  const isNeg = raw.startsWith('-')
  const unsigned = isNeg ? raw.slice(1) : raw.replace(/^\+/, '')
  const [intPart = '0', decPart = ''] = unsigned.split('.')
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const dec = (decPart + '0000').slice(0, decimals)
  return `${isNeg ? '-' : ''}${currency}${grouped}${decimals > 0 ? '.' + dec : ''}`
}

/**
 * Pure string-based exact integer-scaled Decimal comparison for threshold preview (returns -1, 0, 1).
 */
export function compareMoneyStrings(a: string, b: string): number {
  const toScaledBigInt = (val: string): bigint => {
    const clean = (val || '0').trim()
    const neg = clean.startsWith('-')
    const body = neg ? clean.slice(1) : clean.replace(/^\+/, '')
    const [i = '0', d = ''] = body.split('.')
    const digits = (i.replace(/[^0-9]/g, '') || '0') + (d.replace(/[^0-9]/g, '') + '0000').slice(0, 4)
    const big = BigInt(digits)
    return neg ? -big : big
  }
  const ba = toScaledBigInt(a)
  const bb = toScaledBigInt(b)
  return ba < bb ? -1 : ba > bb ? 1 : 0
}

export function absMoneyString(a: string): string {
  const s = (a || '0').trim()
  return s.startsWith('-') ? s.slice(1) : s
}

/**
 * Exact non-float sum of 4-decimal money strings for KPI display.
 */
export function sumMoneyStrings(values: Array<MoneyString | null | undefined>): MoneyString {
  let total = 0n
  for (const val of values) {
    if (!val) continue
    const clean = val.trim()
    const neg = clean.startsWith('-')
    const body = neg ? clean.slice(1) : clean.replace(/^\+/, '')
    const [i = '0', d = ''] = body.split('.')
    const digits = (i.replace(/[^0-9]/g, '') || '0') + (d.replace(/[^0-9]/g, '') + '0000').slice(0, 4)
    const big = BigInt(digits)
    total += neg ? -big : big
  }
  const neg = total < 0n
  const absStr = (neg ? -total : total).toString().padStart(5, '0')
  const intPart = absStr.slice(0, -4)
  const decPart = absStr.slice(-4)
  return `${neg ? '-' : ''}${intPart}.${decPart}`
}

export function calcDaysDiff(fromDate: string, toDate: string): number {
  const a = new Date(`${fromDate.slice(0, 10)}T00:00:00Z`).getTime()
  const b = new Date(`${toDate.slice(0, 10)}T00:00:00Z`).getTime()
  if (Number.isNaN(a) || Number.isNaN(b)) return 0
  return Math.round((b - a) / 86400000)
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}

export function extractApiError(err: unknown, fallback = '操作失败，请稍后重试'): string {
  const e = err as { response?: { data?: { message?: string; detail?: string } }; message?: string }
  return e?.response?.data?.message || e?.response?.data?.detail || e?.message || fallback
}
