import type { SupplierStatus } from '@/types/scx'

export const ALLOWED_SUPPLIER_TRANSITIONS: Record<SupplierStatus, SupplierStatus[]> = {
  PENDING_REVIEW: ['ACTIVE', 'DEACTIVATED'],
  ACTIVE: ['SUSPENDED', 'BLACKLISTED', 'DEACTIVATED'],
  SUSPENDED: ['ACTIVE', 'BLACKLISTED', 'DEACTIVATED'],
  BLACKLISTED: ['DEACTIVATED'],
  DEACTIVATED: [],
}

export const APPROVAL_THRESHOLDS: Record<string, number> = {
  CNY: 50000,
  USD: 10000,
  EUR: 10000,
}

export function getApprovalThreshold(currency: string): number {
  const key = currency.trim().toUpperCase()
  return APPROVAL_THRESHOLDS[key] ?? 50000
}

/**
 * Format exact backend Decimal string without float precision loss.
 * Preserves sign and inserts thousand separators on the integer part.
 */
export function formatDecimal(raw: string | number | null | undefined, maxDecimals = 2, minDecimals = 2): string {
  if (raw === null || raw === undefined || raw === '') return '—'
  const str = String(raw).trim()
  const match = str.match(/^(-?)(\d+)(?:\.(\d+))?$/)
  if (!match) return str
  const sign = match[1]
  const intPart = match[2].replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const fracRaw = match[3] || ''
  if (maxDecimals <= 0) {
    return `${sign}${intPart}`
  }
  const trimmed = fracRaw.replace(/0+$/, '')
  const targetLen = Math.max(minDecimals, Math.min(maxDecimals, trimmed.length))
  const frac = fracRaw.padEnd(targetLen, '0').slice(0, targetLen)
  return frac.length > 0 ? `${sign}${intPart}.${frac}` : `${sign}${intPart}`
}

export function formatCurrencyAmount(currency: string, raw: string | number | null | undefined): string {
  const ccy = (currency || '').trim().toUpperCase()
  const formatted = formatDecimal(raw, 4, 2)
  return ccy ? `${ccy} ${formatted}` : formatted
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('zh-CN', { hour12: false })
}

export function compareDecimalStrings(a: string | number, b: string | number): number {
  const toScaledBigInt = (val: string | number): bigint => {
    const str = String(val).trim()
    const match = str.match(/^(-?)(\d+)(?:\.(\d+))?$/)
    if (!match) return 0n
    const sign = match[1] === '-' ? -1n : 1n
    const intPart = match[2]
    const fracPart = (match[3] || '').padEnd(6, '0').slice(0, 6)
    return sign * BigInt(intPart + fracPart)
  }
  const ba = toScaledBigInt(a)
  const bb = toScaledBigInt(b)
  if (ba > bb) return 1
  if (ba < bb) return -1
  return 0
}

export function subtractDecimalStrings(a: string | number, b: string | number): string {
  const toScaledBigInt = (val: string | number): bigint => {
    const str = String(val).trim()
    const match = str.match(/^(-?)(\d+)(?:\.(\d+))?$/)
    if (!match) return 0n
    const sign = match[1] === '-' ? -1n : 1n
    const intPart = match[2]
    const fracPart = (match[3] || '').padEnd(6, '0').slice(0, 6)
    return sign * BigInt(intPart + fracPart)
  }
  const diff = toScaledBigInt(a) - toScaledBigInt(b)
  const sign = diff < 0n ? '-' : ''
  const abs = diff < 0n ? -diff : diff
  const padded = abs.toString().padStart(7, '0')
  const intPart = padded.slice(0, -6)
  const fracPart = padded.slice(-6)
  return `${sign}${intPart}.${fracPart}`
}

export function createIdempotencyKey(prefix = 'scx'): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}
