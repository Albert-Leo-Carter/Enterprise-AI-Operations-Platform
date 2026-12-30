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

function toScaledBigInt(val: string | number): bigint {
  const str = String(val).trim()
  const match = str.match(/^(-?)(\d+)(?:\.(\d+))?$/)
  if (!match) return 0n
  const sign = match[1] === '-' ? -1n : 1n
  const intPart = match[2]
  const fracPart = (match[3] || '').padEnd(6, '0').slice(0, 6)
  return sign * BigInt(intPart + fracPart)
}

export function compareDecimalStrings(a: string | number, b: string | number): number {
  const ba = toScaledBigInt(a)
  const bb = toScaledBigInt(b)
  if (ba > bb) return 1
  if (ba < bb) return -1
  return 0
}

export function isValidDecimalInput(raw: string): boolean {
  return /^\d+(?:\.\d{1,6})?$/.test(raw.trim()) && compareDecimalStrings(raw, '0') > 0
}

export function isValidSha256Hex(raw: string): boolean {
  return /^[a-fA-F0-9]{64}$/.test(raw.trim())
}

export function isSelfApprovalBlocked(currentUserId: string | null | undefined, submitterId: string | null | undefined): boolean {
  if (!currentUserId || !submitterId) return false
  return currentUserId.trim().toLowerCase() === submitterId.trim().toLowerCase()
}

export function createIdempotencyKey(prefix = 'finx'): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}
